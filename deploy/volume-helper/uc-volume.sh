#!/bin/sh
# UniCore 工作区卷 helper（在宿主机挂载命名空间里运行；一次性 privileged 容器）。
#
# 用法（参数必须是宿主路径，容器内把 /data/unicore 与 /data/docker 以 rshared 挂进来）：
#   uc-volume.sh ensure     <host_root> <subdir> <quota_mb>
#   uc-volume.sh release    <host_root> <subdir>
#   uc-volume.sh destroy    <host_root> <subdir>
#   uc-volume.sh repair-all <host_root>
#
# 目录约定：
#   <host_root>/<subdir>/volume.img   每实例 ext4 镜像（sparse，quota_mb；mkfs -m 0）
#   <host_root>/<subdir>/workspace    镜像挂载点（容器 /workspace 绑定它）
#
# 输出：最后一行是一行 JSON（成功 status=ok；占用/失败 status=busy|error）。
# 退出码：0 成功；3 忙（仍有进程占用挂载点）；2 参数/环境错误。
set -eu

die() { echo "uc-volume: $*" >&2; echo "{\"status\":\"error\",\"message\":\"$*\"}"; exit 2; }

cmd="${1:-}"; shift || true

is_mounted() { mountpoint -q "$1" 2>/dev/null; }
is_ext4_image() { [ "$(dd if="$1" bs=1 skip=1080 count=2 2>/dev/null | od -An -tx1 | tr -d ' \n' || true)" = "53ef" ]; }
find_loop_for_image() {
  img="$1"
  for d in /dev/loop*; do
    [ -b "$d" ] || continue
    b=$(losetup -n -O BACK-FILE "$d" 2>/dev/null | head -n 1 || true)
    [ -n "$b" ] && [ "$b" = "$img" ] && { echo "$d"; return 0; }
  done
  return 0
}

ensure_cmd() {
  root="$1"; sub="$2"; quota_mb="$3"
  case "$quota_mb" in ''|*[!0-9]*) die "bad quota_mb: $quota_mb" ;; esac
  [ "$quota_mb" -ge 64 ] || die "quota_mb too small: $quota_mb"
  img="$root/$sub/volume.img"
  mnt="$root/$sub/workspace"
  mkdir -p "$root/$sub" "$mnt"
  if is_mounted "$mnt"; then
    dev=$(findmnt -no SOURCE "$mnt" 2>/dev/null || true)
    echo "{\"status\":\"ok\",\"already\":true,\"image\":\"$img\",\"mount\":\"$mnt\",\"device\":\"$dev\",\"quota_mb\":$quota_mb}"
    return 0
  fi
  for d in $(find_loop_for_image "$img"); do losetup -d "$d" 2>/dev/null || true; done
  if [ ! -f "$img" ]; then
    truncate -s "${quota_mb}M" "$img"
    mkfs.ext4 -q -F -m 0 -L unicore-ws "$img" >/dev/null 2>&1 || die "mkfs.ext4 failed: $img"
  elif ! is_ext4_image "$img"; then
    die "not an ext4 image: $img"
  fi
  dev=$(losetup -f --show "$img" 2>/dev/null) || die "no free loop device for $img"
  # 旧数据迁移：bind 时代 <workspace> 里可能已有普通文件 → 复制进新卷
  old=""
  [ -d "$mnt" ] && old=$(ls -A "$mnt" 2>/dev/null | head -n 1 || true)
  if [ -n "$old" ]; then
    tmp="$root/$sub/.uc-old.$$"
    mv "$mnt" "$tmp"
    mkdir -p "$mnt"
    if ! mount "$dev" "$mnt" 2>/dev/null; then losetup -d "$dev" 2>/dev/null || true; mv "$tmp" "$mnt" 2>/dev/null || true; die "mount failed: $dev -> $mnt"; fi
    cp -a "$tmp"/. "$mnt"/ 2>/dev/null || true
    rm -rf "$tmp"
  else
    if ! mount "$dev" "$mnt" 2>/dev/null; then losetup -d "$dev" 2>/dev/null || true; die "mount failed: $dev -> $mnt"; fi
  fi
  chown 1000:1000 "$mnt" 2>/dev/null || true
  chmod 0777 "$mnt" 2>/dev/null || true
  chown -R 1000:1000 "$mnt" 2>/dev/null || true
  echo "{\"status\":\"ok\",\"already\":false,\"image\":\"$img\",\"mount\":\"$mnt\",\"device\":\"$dev\",\"quota_mb\":$quota_mb}"
}

unmount_volume() {
  img="$1"; mnt="$2"
  if is_mounted "$mnt"; then
    if ! umount "$mnt" 2>/dev/null; then
      echo "{\"status\":\"busy\",\"image\":\"$img\",\"mount\":\"$mnt\"}"
      return 3
    fi
  fi
  for d in $(find_loop_for_image "$img"); do losetup -d "$d" 2>/dev/null || true; done
  return 0
}

release_cmd() {
  root="$1"; sub="$2"; img="$root/$sub/volume.img"; mnt="$root/$sub/workspace"
  unmount_volume "$img" "$mnt" || exit 3
  echo "{\"status\":\"ok\",\"released\":true,\"image\":\"$img\",\"mount\":\"$mnt\"}"
}

destroy_cmd() {
  root="$1"; sub="$2"; img="$root/$sub/volume.img"; mnt="$root/$sub/workspace"
  unmount_volume "$img" "$mnt" || exit 3
  rm -rf "$root/$sub"
  echo "{\"status\":\"ok\",\"destroyed\":true,\"dir\":\"$root/$sub\"}"
}

repair_all_cmd() {
  root="$1"; fixed=0
  for ws in "$root"/*/workspace; do
    [ -d "$ws" ] || continue
    is_mounted "$ws" && continue
    sub=$(basename "$(dirname "$ws")")
    img="$root/$sub/volume.img"
    [ -f "$img" ] || continue
    is_ext4_image "$img" || continue
    dev=$(losetup -f --show "$img" 2>/dev/null) || continue
    if mount "$dev" "$ws" 2>/dev/null; then
      chown 1000:1000 "$ws" 2>/dev/null || true
      chmod 0777 "$ws" 2>/dev/null || true
      fixed=$((fixed + 1))
    else
      losetup -d "$dev" 2>/dev/null || true
    fi
  done
  echo "{\"status\":\"ok\",\"repaired\":$fixed}"
}

case "$cmd" in
  ensure)     ensure_cmd "$1" "$2" "${3:-20480}" | tail -n 1 ;;
  release)    release_cmd "$1" "$2" ;;
  destroy)    destroy_cmd "$1" "$2" ;;
  repair-all) repair_all_cmd "$1" ;;
  *) die "unknown command: ${cmd:-}" ;;
esac
