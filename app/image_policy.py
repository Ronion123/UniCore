"""One admission decision for catalog, sessions, dispatch and recovery."""
from .config import settings
from .models import Image, ImageVersion, Registry, RuntimeNode, Session, Template, TemplateRelease
from .registry_security import DIGEST, PolicyError, grant, host, repository


def admit(db, version, *, release=None, instance=None, publishing=False):
    if version is None or (not publishing and version.status != "published"):
        raise PolicyError("镜像版本不可用")
    image = db.get(Image, version.image_id)
    if not image or image.deleted_at or (not publishing and image.status != "published"):
        raise PolicyError("镜像不可用")
    if release:
        template = db.get(Template, release.template_id)
        if not template or template.deleted_at or template.status == "disabled":
            raise PolicyError("模板已停用")
        if release.image_ref != version.image_ref or release.image_digest != version.digest:
            raise PolicyError("模板与镜像版本不一致")
    if instance and instance.image_ref != version.image_ref:
        raise PolicyError("实例与镜像版本不一致")
    registry = db.get(Registry, version.registry_id) if version.registry_id else None
    if registry and registry.status != "active":
        raise PolicyError("仓库已停用")
    if version.registry_id and not registry:
        raise PolicyError("仓库不存在")
    if not registry or registry.type != "harbor":
        if settings.registry_strict or "@" in version.image_ref:
            raise PolicyError("请导入已授权 Harbor 镜像")
        return False
    if not registry.project or not registry.endpoint.startswith("https://") or registry.insecure:
        raise PolicyError("仓库未启用安全项目")
    repo = repository(version.repository or "", registry.project)
    expected = f"{host(registry.endpoint)}/{repo}@{version.digest}"
    if (version.source != "registry" or version.arch != "amd64" or not DIGEST.fullmatch(version.digest or "")
            or version.image_ref != expected or instance and instance.image_digest != version.digest):
        raise PolicyError("镜像来源、架构或摘要无效")
    return True


def for_instance(db, instance):
    release = None
    if instance.image_digest:
        session = db.get(Session, instance.session_id)
        if not session or session.status in ("closed", "expired"):
            raise PolicyError("会话不可用")
        if session.template_release_id:
            release = db.get(TemplateRelease, session.template_release_id)
            if not release or release.status != "published" or release.image_version_id != instance.image_version_id:
                raise PolicyError("模板发布版本不可用")
    return admit(db, db.get(ImageVersion, instance.image_version_id), release=release, instance=instance)


def instance_grant(db, instance, action):
    if not for_instance(db, instance):
        return None
    node = db.get(RuntimeNode, instance.node_id).name if instance.node_id else "local"
    return grant(action, instance.image_ref, instance.id, node)

