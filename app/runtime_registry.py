"""Registry v2 and project-scoped Harbor clients."""

from __future__ import annotations

import base64
import hashlib
import ssl
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlsplit
from urllib.request import parse_http_list, parse_keqv_list

import httpx

from .config import settings
from .registry_security import DIGEST, repository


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
            verify=(ssl.create_default_context(cafile=settings.registry_ca_file)
                    if settings.registry_ca_file and not insecure else not self.insecure),
            timeout=float(settings.registry_timeout_seconds),
            follow_redirects=False, trust_env=False,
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
            if response.status_code == 401 and getattr(self, "project", None) and path.startswith("/v2/"):
                challenge = response.headers.get("www-authenticate", "")
                kind, _, raw = challenge.partition(" ")
                if kind.lower() != "bearer":
                    return response
                fields = parse_keqv_list(parse_http_list(raw))
                realm = urlsplit(fields.get("realm", ""))
                if (realm.scheme != "https" or realm.netloc != urlsplit(self.endpoint).netloc
                        or realm.path != "/service/token" or realm.query or realm.fragment):
                    raise RegistryError("未受信任的 Harbor token 地址", status_code=403)
                params = {"service": fields.get("service", "harbor-registry")}
                name = path[4:].split("/manifests/")[0].split("/blobs/")[0].split("/tags/")[0]
                if name:
                    params["scope"] = f"repository:{repository(name, self.project)}:pull"
                auth = self._client.get(realm.geturl(), params=params, headers=self._headers())
                if auth.status_code != 200:
                    raise RegistryError(f"Harbor token 认证失败 HTTP {auth.status_code}", status_code=403)
                token = auth.json().get("token") or auth.json().get("access_token")
                if not token:
                    raise RegistryError("Harbor 未返回 token")
                headers = self._headers(accept=accept)
                headers["Authorization"] = f"Bearer {token}"
                response = self._client.request(method, self.endpoint + path, headers=headers, **kwargs)
        except httpx.HTTPError:
            raise RegistryError("仓库连接或 TLS 失败", status_code=502) from None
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
            raise RegistryError(f"列出仓库失败：HTTP {response.status_code}", status_code=502)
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


class HarborAdapter(RegistryAdapter):
    def __init__(self, endpoint, *, project, **kwargs):
        super().__init__(endpoint, **kwargs)
        self.project = project

    def _read(self, path, **kwargs):
        r = self._request("GET", path, **kwargs)
        if r.status_code != 200:
            code = r.status_code
            raise RegistryError(f"Harbor 读取失败 HTTP {code}", status_code=code if code in (401,403,404) else 502)
        return r

    def _list(self, suffix, limit):
        result = []
        for page in range(1, (limit + 99) // 100 + 1):
            items = self._read(f"/api/v2.0/projects/{self.project}/repositories{suffix}",
                               params={"page": page, "page_size": 100}).json()
            result.extend(items)
            if len(items) < 100:
                break
        return result[:limit]

    def pull_token(self, name):
        params = {"service": "harbor-registry", "scope": f"repository:{repository(name, self.project)}:pull"}
        result = self._read("/service/token", params=params).json()
        token = result.get("token") or result.get("access_token")
        if not token:
            raise RegistryError("节点凭证无效", status_code=403)
        return token

    def list_repositories(self, limit=500):
        return [repository(r["name"], self.project) for r in self._list("", limit)]

    def artifacts(self, name):
        relative = repository(name, self.project).split("/", 1)[1]
        encoded = quote(quote(relative, safe=""), safe="")
        return [{"digest": row["digest"], "tags": [t["name"] for t in row.get("tags") or []],
                 "size_bytes": row.get("size"), "pushed_at": row.get("push_time")}
                for row in self._list(f"/{encoded}/artifacts", 500) if row.get("type") == "IMAGE"]

    def delete_artifact(self, name, digest, expected_tags):
        if not DIGEST.fullmatch(digest):
            raise RegistryError("摘要格式不正确", status_code=422)
        relative = repository(name, self.project).split("/", 1)[1]
        encoded = quote(quote(relative, safe=""), safe="")
        path = f"/api/v2.0/projects/{self.project}/repositories/{encoded}/artifacts/{digest}"
        try:
            artifact = self._read(path).json()
        except RegistryError as exc:
            if exc.status_code in (401, 403):
                raise RegistryError("Harbor 账号密码错误或没有访问权限", status_code=exc.status_code) from None
            raise
        tags = sorted(t["name"] for t in artifact.get("tags") or [])
        if artifact.get("digest") != digest or tags != sorted(expected_tags):
            raise RegistryError("制品或标签已变化，请刷新列表后重新确认", status_code=409)
        # Harbor may set browser session cookies on GET. Send the destructive
        # API call with the supplied Basic credentials, not a CSRF-bound session.
        self._client.cookies.clear()
        result = self._request("DELETE", path)
        if result.status_code in (401, 403):
            raise RegistryError("Harbor 账号密码错误或没有删除权限", status_code=result.status_code)
        if result.status_code == 404:
            raise RegistryError("制品已不存在，请刷新列表", status_code=404)
        if result.status_code not in (200, 202, 204):
            raise RegistryError(f"Harbor 删除失败 HTTP {result.status_code}", status_code=502)

    def list_tags(self, name):
        return [t for a in self.artifacts(name) for t in a["tags"]]

    def delete_empty_repository(self, name):
        relative = repository(name, self.project).split("/", 1)[1]
        encoded = quote(quote(relative, safe=""), safe="")
        path = f"/api/v2.0/projects/{self.project}/repositories/{encoded}"
        response = self._read(path + "/artifacts", params={"page": 1, "page_size": 1})
        if response.json():
            raise RegistryError("仓库不为空，请刷新列表", status_code=409)
        self._client.cookies.clear()
        result = self._request("DELETE", path)
        if result.status_code in (401, 403):
            raise RegistryError("Harbor 账号密码错误或没有删除权限", status_code=result.status_code)
        if result.status_code == 404:
            raise RegistryError("仓库已不存在，请刷新列表", status_code=404)
        if result.status_code not in (200, 202, 204):
            raise RegistryError(f"Harbor 删除失败 HTTP {result.status_code}", status_code=502)

    def resolve(self, name, ref, expected=None):
        name = repository(name, self.project)
        base = f"/v2/{name}/"
        accept = ", ".join(["application/vnd.oci.image.index.v1+json", "application/vnd.oci.image.manifest.v1+json",
                            "application/vnd.docker.distribution.manifest.v2+json",
                            "application/vnd.docker.distribution.manifest.list.v2+json"])

        def fetch(reference):
            r = self._read(base + "manifests/" + reference, accept=accept)
            digest = "sha256:" + hashlib.sha256(r.content).hexdigest()
            if digest != r.headers.get("docker-content-digest") or (":" in reference and digest != reference):
                raise RegistryError("manifest 摘要校验失败", status_code=409)
            return digest, r.json()

        digest, doc = fetch(ref)
        if expected and expected != digest:
            raise RegistryError("标签已更新，请重新选择制品", status_code=409)
        index = None
        if "manifests" in doc:
            index = digest
            match = next((m for m in doc["manifests"] if m.get("platform", {}).get("architecture") == "amd64"
                          and m.get("platform", {}).get("os") == "linux"), None)
            if not match or not DIGEST.fullmatch(match["digest"]):
                raise RegistryError("没有 linux/amd64 镜像", status_code=422)
            digest, doc = fetch(match["digest"])
        cfg = doc.get("config", {}).get("digest", "")
        if not DIGEST.fullmatch(cfg):
            raise RegistryError("无效镜像配置", status_code=422)
        blob = self._read(base + "blobs/" + cfg)
        if "sha256:" + hashlib.sha256(blob.content).hexdigest() != cfg:
            raise RegistryError("镜像配置摘要不匹配", status_code=409)
        meta = blob.json()
        if meta.get("architecture") != "amd64" or meta.get("os") != "linux":
            raise RegistryError("仅支持 linux/amd64", status_code=422)
        return RegistryManifest(digest, sum(layer["size"] for layer in doc["layers"]), doc.get("mediaType")), index
