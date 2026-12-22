/** 展示格式化与状态文案（唯一入口，对齐 teachos 单一入口约定）。 */
import dayjs from 'dayjs';

export type Tone = 'ok' | 'warn' | 'bad' | 'info' | '';

export function fmtTime(iso?: string | null): string {
  if (!iso) return '—';
  const d = dayjs(iso);
  return d.isValid() ? d.format('YYYY-MM-DD HH:mm:ss') : iso;
}

export function fmtTimeShort(iso?: string | null): string {
  if (!iso) return '—';
  const d = dayjs(iso);
  return d.isValid() ? d.format('MM-DD HH:mm') : iso;
}

export function fmtClock(iso?: string | null): string {
  if (!iso) return '—';
  const d = dayjs(iso);
  return d.isValid() ? d.format('HH:mm') : iso;
}

export function fmtSize(bytes?: number | null): string {
  if (!bytes || bytes <= 0) return '—';
  if (bytes >= 1e9) return `${Math.round((bytes / 1e9) * 10) / 10} GB`;
  if (bytes >= 1e6) return `${Math.round(bytes / 1e6)} MB`;
  if (bytes >= 1e3) return `${Math.round(bytes / 1e3)} KB`;
  return `${bytes} B`;
}

export function fmtMem(memoryMb: number): string {
  if (memoryMb >= 1024) {
    const gb = Math.round((memoryMb / 1024) * 10) / 10;
    return `${gb} GB`;
  }
  return `${memoryMb} MB`;
}

export function fmtSpec(cpu: number, memoryMb: number): string {
  return `${cpu}C · ${fmtMem(memoryMb)}`;
}

export const INST_STATUS: Record<string, [string, Tone]> = {
  preparing_image: ['准备镜像', 'warn'],
  queued: ['创建中', 'warn'],
  scheduling: ['创建中', 'warn'],
  creating: ['创建中', 'warn'],
  starting: ['创建中', 'warn'],
  running: ['运行中', 'ok'],
  stopping: ['停止中', 'warn'],
  stopped: ['已停止', ''],
  failed: ['异常', 'bad'],
  expired: ['已过期', ''],
  deleted: ['已删除', ''],
};

export const SESSION_STATUS: Record<string, [string, Tone]> = {
  pending: ['待就绪', 'warn'],
  active: ['进行中', 'ok'],
  closed: ['已关闭', ''],
  expired: ['已过期', ''],
  failed: ['异常', 'bad'],
};

export const RELEASE_STATUS: Record<string, [string, Tone]> = {
  draft: ['草稿', ''],
  published: ['已发布', 'ok'],
  disabled: ['已停用', ''],
};

export const RUNTIME_CLASS: Record<string, string> = {
  interactive_desktop: '交互桌面',
  headless: '无头',
  batch: '批处理',
};

export const ACCESS_LABEL: Record<string, string> = {
  vnc: 'VNC 桌面',
  http: '网页',
  none: '无入口',
};

export const EVENT_LABEL: Record<string, string> = {
  create: '创建会话',
  schedule: '调度到节点',
  prepare_image: '准备镜像',
  image_ready: '镜像就绪',
  start: '启动容器',
  stop: '停止容器',
  restart: '重启容器',
  expire: '到期回收',
  error: '失败',
  reconcile: '对账',
  recover: '超时恢复',
  delete: '释放会话',
  node_lost: '节点失联',
};

export const ACTIVE_INSTANCE_STATUSES = [
  'queued',
  'scheduling',
  'preparing_image',
  'creating',
  'starting',
  'running',
  'stopping',
];

export function instStatusText(status: string): string {
  return (INST_STATUS[status] || [status])[0];
}

export function instStatusTone(status: string): Tone {
  return (INST_STATUS[status] || [status, ''])[1] as Tone;
}

export function shortDigest(digest?: string | null, keep = 12): string {
  if (!digest) return '—';
  return digest.length > keep + 7 ? `${digest.slice(0, keep + 7)}…` : digest;
}

export function shortRef(ref?: string | null, keep = 46): string {
  if (!ref) return '—';
  return ref.length > keep ? `${ref.slice(0, keep)}…` : ref;
}
