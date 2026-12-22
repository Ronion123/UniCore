"""平台使用手册（SOP）文档：slug / blocks 校验的纯函数测试（不需要数据库）。"""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.routers.guide_docs import normalize_blocks, validate_slug


def test_validate_slug_normalizes_and_rejects() -> None:
    assert validate_slug("  Overview-01 ") == "overview-01"
    assert validate_slug("UPPER") == "upper"
    for bad in ["", "a", "has space", "中文", "-lead", "a_b"]:
        with pytest.raises(HTTPException) as exc:
            validate_slug(bad)
        assert exc.value.status_code == 422


def test_normalize_blocks_text_steps_note() -> None:
    out = normalize_blocks(
        [
            {"type": "h", "text": "  新建模板  "},
            {"type": "p", "text": "说明文字"},
            {"type": "steps", "items": ["第一步", "  ", "第二步"]},
            {"type": "note", "text": "提示"},
        ]
    )
    assert out == [
        {"type": "h", "text": "新建模板"},
        {"type": "p", "text": "说明文字"},
        {"type": "steps", "items": ["第一步", "第二步"]},
        {"type": "note", "text": "提示"},
    ]


def test_normalize_blocks_image_marks_clamped_and_cleaned() -> None:
    out = normalize_blocks(
        [
            {
                "type": "image",
                "src": "guide/x.png",
                "alt": "截图",
                "marks": [
                    {"x": 12.345, "y": -3, "w": 200, "h": 0, "text": "点这里"},
                    {"x": 10, "y": 10, "w": 5, "h": 5, "text": "   "},
                    "bad",
                ],
            }
        ]
    )
    assert len(out) == 1
    img = out[0]
    assert img["type"] == "image" and img["src"] == "guide/x.png" and img["alt"] == "截图"
    assert len(img["marks"]) == 1
    m = img["marks"][0]
    assert m["text"] == "点这里"
    assert m["x"] == 12.35 and m["y"] == 0.0
    assert m["w"] == 100.0 and m["h"] == 1.0


def test_normalize_blocks_rejects_invalid() -> None:
    for bad in [
        "not-a-list",
        [{"type": "video", "text": "x"}],
        [{"type": "p", "text": "   "}],
        [{"type": "steps", "items": []}],
        [{"type": "image", "src": ""}],
        ["not-an-object"],
    ]:
        with pytest.raises(HTTPException) as exc:
            normalize_blocks(bad)
        assert exc.value.status_code == 422


def test_normalize_blocks_code() -> None:
    out = normalize_blocks([{"type": "code", "text": "  GET /api/v1/templates\n\n"}])
    assert out == [{"type": "code", "text": "  GET /api/v1/templates"}]
    with pytest.raises(HTTPException):
        normalize_blocks([{"type": "code", "text": "   "}])
