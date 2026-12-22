"""Publish one local Linux/amd64 image into the lab using the publisher Robot."""
import json
import re
import ssl
import sys
from pathlib import Path

import docker
import httpx
from docker.errors import ImageNotFound

HOST = "192.168.22.244"
PROJECT = "base-images"


def main(source, name, tag):
    if not re.fullmatch(r"[a-z0-9]+(?:[._/-][a-z0-9]+)*", name) or not re.fullmatch(r"[\w][\w.-]{0,127}", tag, re.ASCII):
        raise SystemExit("请使用有效的项目内路径和版本标签")
    path = f"{PROJECT}/{name}"
    repo = f"{HOST}/{path}"
    ref = f"{repo}:{tag}"
    client = docker.from_env(timeout=1800)
    image = client.images.get(source)
    if image.attrs.get("Os") != "linux" or image.attrs.get("Architecture") != "amd64":
        raise SystemExit("仅接受 linux/amd64 镜像")
    try:
        if client.images.get(ref).id != image.id:
            raise SystemExit("本机目标标签已有其他镜像，请使用新标签")
    except ImageNotFound:
        pass

    credentials = json.loads(Path("/publisher.json").read_text())
    ctx = ssl.create_default_context(cafile="/ca.crt")
    with httpx.Client(base_url=f"https://{HOST}", verify=ctx, trust_env=False, timeout=30) as http:
        response = http.get("/service/token", auth=(credentials["username"], credentials["password"]),
                            params={"service": "harbor-registry", "scope": f"repository:{path}:push,pull"})
        response.raise_for_status()
        token = response.json()["token"]
        manifest = f"/v2/{path}/manifests/{tag}"
        headers = {"Authorization": "Bearer " + token,
                   "Accept": ", ".join(["application/vnd.oci.image.manifest.v1+json",
                                        "application/vnd.oci.image.index.v1+json",
                                        "application/vnd.docker.distribution.manifest.v2+json",
                                        "application/vnd.docker.distribution.manifest.list.v2+json"])}
        if http.head(manifest, headers=headers).status_code != 404:
            raise SystemExit("目标标签已存在或无法确认状态，停止推送")
        if not image.tag(repo, tag=tag):
            raise SystemExit("本地打标签失败")
        auth = {"registrytoken": token, "serveraddress": HOST}
        pushed = None
        for event in client.api.push(repo, tag=tag, stream=True, decode=True, auth_config=auth):
            if event.get("error"):
                raise SystemExit("推送失败，请检查权限、网络及项目配额")
            if "aux" in event:
                pushed = event["aux"].get("Digest")
        result = http.head(manifest, headers=headers)
        result.raise_for_status()
        digest = result.headers["docker-content-digest"]
        if pushed and pushed != digest:
            raise SystemExit("推送后远端摘要不匹配")
        print(ref, digest)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("publish.py SOURCE REPOSITORY TAG")
    try:
        main(*sys.argv[1:])
    except (docker.errors.DockerException, httpx.HTTPError, OSError, KeyError, ValueError) as exc:
        raise SystemExit(f"发布失败，请检查本地镜像、CA 和凭证配置 ({type(exc).__name__})") from None
