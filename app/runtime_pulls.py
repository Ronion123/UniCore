"""PostgreSQL-backed shared pulls. Do not hold a DB transaction over Docker I/O."""
import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text

from .config import settings
from .db import SessionLocal
from .image_policy import admit
from .models import ImagePullTask, ImageVersion, RuntimeNode
from .registry_security import PolicyError, grant
from .runtime_agent_client import RuntimeAgentError, pull_image

logger = logging.getLogger(__name__)


def enqueue(db, version, node_key):
    if not admit(db, version):
        raise PolicyError("仅支持已发布的 Harbor 版本")
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
               {"key": f"pull:{node_key}:{version.image_ref}"})
    task = db.scalar(select(ImagePullTask).where(
        ImagePullTask.node_key == node_key, ImagePullTask.image_ref == version.image_ref,
        ImagePullTask.status.in_(("queued", "pulling"))))
    if not task:
        task = ImagePullTask(id=uuid.uuid4(), version_id=version.id, node_key=node_key,
                             image_ref=version.image_ref, status="queued")
        db.add(task)
        db.flush()
    return task


def target(db, key):
    if key == "local" and not settings.runtime_multi_node:
        return settings.runtime_agent_url
    node = db.scalar(select(RuntimeNode).where(RuntimeNode.name == key, RuntimeNode.status == "online"))
    if not settings.runtime_multi_node or not node:
        raise PolicyError("目标节点不可用")
    return node.endpoint


def process_one():
    with SessionLocal.begin() as db:
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=settings.registry_pull_timeout_seconds + 30)
        task = db.scalar(select(ImagePullTask).where(
            (ImagePullTask.status == "queued") |
            ((ImagePullTask.status == "pulling") & (ImagePullTask.updated_at < cutoff))
        ).order_by(ImagePullTask.created_at).with_for_update(skip_locked=True).limit(1))
        if task is None:
            return False
        if task.attempts >= 3:
            task.status, task.message = "failed", "拉取超时"
            return True
        task.attempts += 1
        task.status = "pulling"
        task.updated_at = datetime.now(timezone.utc)
        try:
            admit(db, db.get(ImageVersion, task.version_id))
            endpoint = target(db, task.node_key)
        except PolicyError as exc:
            task.status, task.message = "failed", str(exc)
            return True
    try:
        ticket = grant("pull", task.image_ref, task.id, task.node_key)
        result = pull_image(task.image_ref, ticket=ticket, task_id=task.id, endpoint=endpoint)
        if result.get("ref") != task.image_ref or not result.get("exists"):
            raise PolicyError("镜像准备结果不匹配")
        status, message = "succeeded", "pulled" if result.get("pulled") else "cached"
    except RuntimeAgentError as exc:
        status = "queued" if exc.status_code >= 500 and task.attempts < 3 else "failed"
        message = f"节点拉取失败 HTTP {exc.status_code}"
    except (PolicyError, OSError, ValueError):
        status, message = "failed", "节点策略或签发密钥异常"
    with SessionLocal.begin() as db:
        current = db.get(ImagePullTask, task.id, with_for_update=True)
        if current.attempts == task.attempts and current.status == "pulling":
            current.status, current.message = status, message
    return True


async def pull_loop():
    while True:
        try:
            await asyncio.to_thread(process_one)
        except Exception:
            logger.error("镜像任务执行异常")
        await asyncio.sleep(1)

