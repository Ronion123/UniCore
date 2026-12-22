"""UniCore 平台使用手册（SOP）文档：列表 / 新建 / 编辑 / 删除。

控制台「使用手册」页的数据源；正文为 JSON blocks：
- ``p`` 段落、``h`` 小标题、``note`` 提示、``steps`` 步骤（items）
- ``image`` 截图（src / alt）+ 标注 marks（百分比坐标：x, y, w, h + text）
"""

from __future__ import annotations

import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..db import get_db
from ..models import GuideDoc
from ..schemas import GuideDocCreateIn, GuideDocListOut, GuideDocOut, GuideDocUpdateIn

router = APIRouter(
    prefix="/runtime/guide-docs",
    tags=["guide-docs"],
    dependencies=[Depends(require_admin)],
)

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,79}$")
ALLOWED_BLOCKS = ("p", "h", "steps", "note", "code", "image")
MAX_BLOCKS = 80
MAX_MARKS = 30


def validate_slug(slug: str) -> str:
    value = (slug or "").strip().lower()
    if not SLUG_RE.match(value):
        raise HTTPException(422, "slug 只允许小写字母 / 数字 / 连字符，2~80 位")
    return value


def _num(value: object, default: float = 0.0) -> float:
    try:
        n = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    if n != n:  # NaN
        return default
    return max(0.0, min(100.0, n))


def normalize_blocks(content: object) -> list[dict]:
    """校验并规范化手册 blocks；未知类型 / 缺必填字段返回 422。"""
    if not isinstance(content, list):
        raise HTTPException(422, "content 必须是数组")
    if len(content) > MAX_BLOCKS:
        raise HTTPException(422, f"content 最多 {MAX_BLOCKS} 个块")
    out: list[dict] = []
    for i, raw in enumerate(content):
        if not isinstance(raw, dict):
            raise HTTPException(422, f"content[{i}] 必须是对象")
        typ = str(raw.get("type") or "").strip()
        if typ not in ALLOWED_BLOCKS:
            raise HTTPException(422, f"content[{i}].type 不支持：{typ or '(空)'}")
        if typ in ("p", "h", "note"):
            text = str(raw.get("text") or "").strip()
            if not text:
                raise HTTPException(422, f"content[{i}] 缺少 text")
            out.append({"type": typ, "text": text[:4000]})
        elif typ == "code":
            text = str(raw.get("text") or "").strip("\n")
            if not text.strip():
                raise HTTPException(422, f"content[{i}] 缺少 text")
            out.append({"type": "code", "text": text[:8000]})
        elif typ == "steps":
            items = raw.get("items") or []
            if not isinstance(items, list):
                raise HTTPException(422, f"content[{i}].items 必须是数组")
            cleaned = [str(x).strip()[:600] for x in items if str(x).strip()]
            if not cleaned:
                raise HTTPException(422, f"content[{i}] 步骤不能为空")
            out.append({"type": "steps", "items": cleaned[:40]})
        else:  # image
            src = str(raw.get("src") or "").strip()
            if not src:
                raise HTTPException(422, f"content[{i}] 缺少图片 src")
            marks: list[dict] = []
            raw_marks = raw.get("marks") or []
            if isinstance(raw_marks, list):
                for m in raw_marks[:MAX_MARKS]:
                    if not isinstance(m, dict):
                        continue
                    text = str(m.get("text") or "").strip()
                    if not text:
                        continue
                    marks.append(
                        {
                            "x": round(_num(m.get("x")), 2),
                            "y": round(_num(m.get("y")), 2),
                            "w": round(max(1.0, min(100.0, _num(m.get("w"), 10.0))), 2),
                            "h": round(max(1.0, min(100.0, _num(m.get("h"), 6.0))), 2),
                            "text": text[:300],
                        }
                    )
            out.append(
                {
                    "type": "image",
                    "src": src[:500],
                    "alt": str(raw.get("alt") or "").strip()[:200],
                    "marks": marks,
                }
            )
    return out


def _out(row: GuideDoc) -> GuideDocOut:
    return GuideDocOut(
        id=row.id,
        slug=row.slug,
        title=row.title,
        module=row.module or "",
        summary=row.summary,
        sort_order=row.sort_order,
        status=row.status,
        content=list(row.content or []),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _get(db: Session, doc_id: uuid.UUID) -> GuideDoc:
    row = db.get(GuideDoc, doc_id)
    if row is None:
        raise HTTPException(404, "文档不存在")
    return row


def _ensure_slug_unique(db: Session, slug: str, exclude_id: uuid.UUID | None = None) -> None:
    row = db.scalar(select(GuideDoc).where(GuideDoc.slug == slug))
    if row is not None and row.id != exclude_id:
        raise HTTPException(409, f"slug 已存在：{slug}")


@router.get("", response_model=GuideDocListOut)
def list_guide_docs(db: Session = Depends(get_db)) -> GuideDocListOut:
    rows = list(
        db.scalars(
            select(GuideDoc).order_by(GuideDoc.sort_order.asc(), GuideDoc.created_at.asc())
        ).all()
    )
    return GuideDocListOut(items=[_out(r) for r in rows], total=len(rows))


@router.get("/{doc_id}", response_model=GuideDocOut)
def get_guide_doc(doc_id: uuid.UUID, db: Session = Depends(get_db)) -> GuideDocOut:
    return _out(_get(db, doc_id))


@router.post("", response_model=GuideDocOut, status_code=201)
def create_guide_doc(body: GuideDocCreateIn, db: Session = Depends(get_db)) -> GuideDocOut:
    slug = validate_slug(body.slug)
    _ensure_slug_unique(db, slug)
    row = GuideDoc(
        id=uuid.uuid4(),
        slug=slug,
        title=body.title.strip(),
        module=(body.module or "").strip()[:60],
        summary=(body.summary or "").strip() or None,
        sort_order=body.sort_order,
        status=body.status,
        content=normalize_blocks(body.content),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _out(row)


@router.patch("/{doc_id}", response_model=GuideDocOut)
def update_guide_doc(
    doc_id: uuid.UUID, body: GuideDocUpdateIn, db: Session = Depends(get_db)
) -> GuideDocOut:
    row = _get(db, doc_id)
    changes = body.model_dump(exclude_unset=True)
    if "slug" in changes and changes["slug"]:
        slug = validate_slug(changes["slug"])
        _ensure_slug_unique(db, slug, exclude_id=row.id)
        row.slug = slug
    if "title" in changes and changes["title"]:
        row.title = str(changes["title"]).strip()[:160]
    if "module" in changes:
        row.module = str(changes["module"] or "").strip()[:60]
    if "summary" in changes:
        row.summary = str(changes["summary"] or "").strip()[:500] or None
    if "sort_order" in changes and changes["sort_order"] is not None:
        row.sort_order = int(changes["sort_order"])
    if "status" in changes and changes["status"]:
        row.status = changes["status"]
    if "content" in changes and changes["content"] is not None:
        row.content = normalize_blocks(changes["content"])
    db.add(row)
    db.commit()
    db.refresh(row)
    return _out(row)


@router.delete("/{doc_id}", status_code=204)
def delete_guide_doc(doc_id: uuid.UUID, db: Session = Depends(get_db)) -> Response:
    row = _get(db, doc_id)
    db.delete(row)
    db.commit()
    return Response(status_code=204)
