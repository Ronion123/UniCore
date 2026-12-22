"""Publish the lab catalogue through the admin API. Never replace existing releases."""
import json
import ssl
import urllib.request
from pathlib import Path

ROOT = Path("/data/uc-private")
DESKTOP = dict(runtime_class="interactive_desktop", access_mode="vnc", access_port=6901,
               cpu=4, memory_mb=4096, mount_path="/workspace")
ROS = dict(LP_NUM_THREADS="2", OMP_NUM_THREADS="1", ROS_LOCALHOST_ONLY="1")
CATALOGUE = [
    ("alpine-cli", "Alpine 无头实验", "sha256:0f49f331d9212aff11b932863be4eb01cdf962969aa86dab7d1ee21ac6f5f52b",
     dict(runtime_class="headless", access_mode="none", cpu=1, memory_mb=1024, mount_path="/workspace")),
    ("code-server", "code-server Web IDE", "sha256:59680fe0ff95f2c3d5206346503be0cf9b8708021dc667756671c48abbd5f0f8",
     dict(runtime_class="headless", access_mode="http", access_port=8080, cpu=2, memory_mb=2048,
          command=["--auth", "none", "--disable-telemetry", "--disable-update-check"],
          mount_path="/home/coder/project", probe_path="/healthz")),
    ("ubuntu-2204-vnc", "Ubuntu 22.04 桌面", "sha256:70de4658cf46b048fd772220558ebf2082e86a52466876b28e67688941f35659",
     dict(DESKTOP, cpu=2, memory_mb=2048)),
    ("ros2-humble-classic-vnc", "ROS 2 Humble · Gazebo Classic", "sha256:4292810df0c83403d6e713facaac9f272c1f55e22bcfdff10afa86c3c198aa0c",
     dict(DESKTOP, env=ROS)),
    ("ros2-humble-harmonic-vnc", "ROS 2 Humble · Gazebo Harmonic", "sha256:5b2510ec139d6e95d44a470337fd13488e33fd8a1af9ea17258a0ca732a4b336",
     dict(DESKTOP, env=ROS)),
    ("ros2-humble-mujoco-vnc", "Ubuntu ROS 2 MuJoCo 仿真实训 · VNC 桌面",
     "sha256:730e602fcb51fd1af195588785b9325bc02de85be9ed9b873e7dd174846bc18e",
     dict(DESKTOP, env=dict(ROS, MUJOCO_AUTOSTART="1"))),
]


def api(path, body=None):
    # 管理网关（18443）免登录：不再携带 Basic 口令。
    req = urllib.request.Request(
        "https://192.168.22.244:18443/api/admin/v1/runtime/" + path,
        None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, context=ssl.create_default_context(cafile=str(ROOT / "ca.crt")),
                                timeout=30) as response:
        return json.load(response)


def publish():
    versions = {v["digest"]: v for im in api("images")["items"] if im["status"] == "published"
                for v in im["versions"] if v["status"] == "published"
                and v["image_ref"].startswith("192.168.22.244/base-images/")
                and v["image_ref"].endswith("@" + v["digest"])}
    templates = {t["code"]: t for t in api("templates")["items"]}
    for code, name, digest, spec in CATALOGUE:
        version = versions[digest]
        template = templates.get(code) or api("templates", dict(code=code, name=name))
        path = "templates/" + template["id"] + "/releases"
        releases = api(path)
        expected = dict(spec, image_version_id=version["id"], version="1.0.0")
        if releases:
            if len(releases) != 1 or any(releases[0].get(k) != v for k, v in expected.items()):
                raise RuntimeError(f"Review existing releases for {code} before changing them")
            release = releases[0]
            if release["status"] != "published":
                raise RuntimeError(f"Review existing {code} release before publishing")
        else:
            release = api(path, expected)
            if release["image_digest"] != digest:
                raise RuntimeError("Release digest mismatch")
            release = api("releases/" + release["id"] + "/publish", {})
        print(code, release["status"], digest[:19])


if __name__ == "__main__":
    publish()
