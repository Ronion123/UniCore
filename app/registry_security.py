"""Private registry trust, encrypted control-plane credentials and node grants."""
import base64
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .config import settings

DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
NAME = re.compile(r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*")


class PolicyError(ValueError):
    status_code = 403


def host(endpoint):
    try:
        url = urlsplit(endpoint)
        port = url.port
    except ValueError:
        raise PolicyError("仓库地址或端口不合法") from None
    if (url.scheme not in ("https", "http") or not url.hostname or url.username is not None
            or url.path.strip("/") or url.query or url.fragment or "\\" in endpoint):
        raise PolicyError("仓库地址必须是独立的 HTTP(S) 主机地址")
    if port == 443 and url.scheme == "https":
        raise PolicyError("HTTPS 默认端口请省略 :443")
    return url.netloc.lower()


def repository(name, project=None):
    parts = name.split("/")
    if (not all(NAME.fullmatch(p) for p in parts)
            or project and (parts[0] != project or len(parts) < 2)):
        raise PolicyError("仓库路径不在允许项目内")
    return name


def read_secret(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise PolicyError("凭证文件不存在或格式错误") from None


def associated(row):
    return json.dumps([str(row.id), row.endpoint, row.project, row.username, row.type]).encode()


def encrypt(row, secret):
    keys = read_secret(settings.registry_key_file)
    nonce = os.urandom(12)
    kid = keys["active"]
    key = base64.b64decode(keys["keys"][kid], validate=True)
    blob = AESGCM(key).encrypt(nonce, secret.encode(), associated(row))
    return kid + "." + base64.b64encode(nonce + blob).decode()


def decrypt(row):
    if row.password:
        raise PolicyError("请先执行旧凭证迁移")
    if not row.credential:
        return None
    try:
        kid, payload = row.credential.split(".", 1)
        keys = read_secret(settings.registry_key_file)
        key = base64.b64decode(keys["keys"][kid], validate=True)
        raw = base64.b64decode(payload, validate=True)
        return AESGCM(key).decrypt(raw[:12], raw[12:], associated(row)).decode()
    except (InvalidTag, KeyError, ValueError):
        raise PolicyError("无法解密仓库凭证，请检查密钥版本") from None


def pull_auth(ref):
    if "/" not in ref:
        raise PolicyError("仓库引用无效")
    origin, name = ref.split("/", 1)
    repo, _, digest = name.partition("@")
    repository(repo)
    if not DIGEST.fullmatch(digest):
        raise PolicyError("仅允许完整 digest")
    binding = origin + "/" + repo.split("/")[0]
    entry = read_secret(settings.registry_pull_file).get(binding)
    if not entry or not entry.get("username") or not entry.get("password"):
        raise PolicyError("节点未配置此项目拉取凭证")
    return {"username": entry["username"], "password": entry["password"], "serveraddress": origin}


def grant(action, ref, subject, node="local"):
    try:
        key = Ed25519PrivateKey.from_private_bytes(Path(settings.registry_signing_file).read_bytes())
    except (ValueError, OSError):
        raise PolicyError("签发密钥不可用") from None
    data = json.dumps([action, ref, str(subject), node, int(time.time()) + 120]).encode()
    return base64.urlsafe_b64encode(key.sign(data) + data).decode()


def verify(ticket, action, ref, subject):
    try:
        key = Ed25519PublicKey.from_public_bytes(Path(settings.registry_verify_file).read_bytes())
        raw = base64.urlsafe_b64decode(ticket or "")
        key.verify(raw[:64], raw[64:])
        *args, expiry = json.loads(raw[64:])
        if expiry > time.time() and args == [action, ref, str(subject), settings.runtime_node_name or "local"]:
            return
    except (ValueError, OSError, InvalidSignature, TypeError):
        pass
    raise PolicyError("镜像操作未授权或已过期")


if __name__ == "__main__":
    # Run with writes paused. Also rewrap existing secrets under the active key.
    from sqlalchemy import select

    from .db import SessionLocal
    from .models import Registry

    with SessionLocal.begin() as db:
        for row in db.scalars(select(Registry).with_for_update()):
            secret = row.password or decrypt(row)
            if secret:
                row.credential = encrypt(row, secret)
                row.password = None
                if decrypt(row) != secret:
                    raise PolicyError("密钥轮换回读失败")

