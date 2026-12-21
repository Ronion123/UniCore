"""镜像仓库适配器（Docker Registry v2 / Harbor 兼容）。

Docker Registry v2 HTTP API 子集：
- ``GET /v2/``                     ping（200 表示在 v2 协议上）
- ``GET /v2/_catalog``             仓库列表（支持分页 Link 头；Harbor 亦实现）
- ``GET /v2/{name}/tags/list``     标签列表
- ``HEAD /v2/{name}/manifests/{ref}``  取 manifest digest 与大小

Harbor 是 Docker Registry v2 的超集（同名端点 + 项目/制品管理），
本适配器只依赖 v2 基础端点，因此同时适用于标准 registry:2 与 Harbor。
扫描/项目/robot 账户等 Harbor 专属能力后续再单独扩展。
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any

import httpx

from .config import settings


class RegistryError(RuntimeError):
    def __init__(self, message: str, *, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


@dataclass
class RegistryManifest:
    digest: str
    size: int
    media_type: str | None


def _basic_auth(username: str | None, password: str | None) -> str | None:
    if username:
        token = base64.b64encode(f"{username}:{password or ''}".encode()).decode()
        return f"Basic {token}"
    return None


class RegistryAdapter:
    """面向单个 registry 的只读适配器（列表/查询 manifest）。"""

    def __init__(self, endpoint: str, *, username: str | None = None, password: str | None = None, insecure: bool = False):
        self.endpoint = (endpoint or "").strip().rstrip("/")
        if not self.endpoint:
            raise RegistryError("registry endpoint 不能为空", status_code=422)
        self.username = username
        self.password = password
        self.insecure = bool(insecure)
        self._client = httpx.Client(
            verify=not self.insecure,
            timeout=float(settings.registry_timeout_seconds),
            follow_redirects=True,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "RegistryAdapter":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # -- 低层 ----------------------------------------------------------------

    def _headers(self, *, accept: str | None = None) -> dict[str, str]:
        headers: dict[str, str] = {}
        auth = _basic_auth(self.username, self.password)
        if auth:
            headers["Authorization"] = auth
        if accept:
            headers["Accept"] = accept
        return headers

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        accept = kwargs.pop("accept", None)
        try:
            response = self._client.request(
                method,
                f"{self.endpoint}{path}",
                headers=self._headers(accept=accept),
                **kwargs,
            )
        except httpx.HTTPError as exc:
            raise RegistryError(f"registry 不可达：{exc}", status_code=502) from exc
        return response

    # -- v2 端点 -------------------------------------------------------------

    def ping(self) -> bool:
        response = self._request("GET", "/v2/")
        # registry 返回 200；Harbor 未开启项目时可能 401（仍说明在 v2 上）
        return response.status_code in (200, 401)

    def list_repositories(self, limit: int = 500) -> list[str]:
        response = self._request("GET", "/v2/_catalog", params={"n": limit})
        if response.status_code == 401:
            raise RegistryError("registry 需要认证（401）", status_code=401)
        if response.status_code != 200:
            raise RegistryError(f"列出仓库失败：HTTP {response.status_code} {response.text[:200]}", status_code=502)
        try:
            payload = response.json()
            repos = payload.get("repositories") or []
        except ValueError as exc:
            raise RegistryError("registry 返回非 JSON", status_code=502) from exc
        return [str(r) for r in repos]

    def list_tags(self, repository: str) -> list[str]:
        name = repository.strip("/")
        response = self._request("GET", f"/v2/{name}/tags/list")
        if response.status_code == 404:
            return []
        if response.status_code != 200:
            raise RegistryError(f"列出标签失败：HTTP {response.status_code}", status_code=502)
        try:
            payload = response.json()
            tags = payload.get("tags") or []
        except ValueError as exc:
            raise RegistryError("registry 返回非 JSON", status_code=502) from exc
        return [str(t) for t in tags]

    def get_manifest(self, repository: str, reference: str) -> RegistryManifest:
        """按 tag 或 digest 取 manifest，返回 digest + 大小。"""
        name = repository.strip("/")
        ref = reference.strip()
        if not ref:
            raise RegistryError("reference 不能为空", status_code=422)
        accept = ", ".join([
            "application/vnd.docker.distribution.manifest.v2+json",
            "application/vnd.docker.distribution.manifest.list.v2+json",
            "application/vnd.oci.image.manifest.v1+json",
            "application/vnd.oci.image.index.v1+json",
        ])
        response = self._request("HEAD", f"/v2/{name}/manifests/{ref}", accept=accept)
        if response.status_code == 404:
            raise RegistryError(f"镜像不存在：{name}:{ref}", status_code=404)
        if response.status_code not in (200, 201):
            raise RegistryError(f"查询 manifest 失败：HTTP {response.status_code}", status_code=502)
        digest = response.headers.get("docker-content-digest") or response.headers.get("Digest") or ""
        if not digest:
            raise RegistryError("registry 未返回 digest", status_code=502)
        size = 0
        try:
            size = int(response.headers.get("content-length") or 0)
        except ValueError:
            size = 0
        return RegistryManifest(digest=digest, size=size, media_type=response.headers.get("content-type"))
