#!/usr/bin/env python3
"""把 scripts/guide_docs_seed.json 同步到控制面的 guide-docs API（按 slug upsert）。

用法：
    python scripts/seed_guide_docs.py                      # 默认旧栈 18000
    python scripts/seed_guide_docs.py --base https://192.168.22.244:18443/api/admin/v1/runtime
    python scripts/seed_guide_docs.py --file path/to/seed.json
"""

from __future__ import annotations

import argparse
import json
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SEED = ROOT / "scripts" / "guide_docs_seed.json"
DEFAULT_BASE = "http://192.168.22.244:18000/api/admin/v1/runtime"


def call(base: str, method: str, path: str, body: dict | None = None, ctx=None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        base.rstrip("/") + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data else {},
    )
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=60) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise SystemExit(f"{method} {path} -> HTTP {exc.code}: {detail}")


def ctx_for(base: str):
    if base.startswith("https://"):
        return ssl._create_unverified_context()  # 内网自签证书
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--file", default=str(DEFAULT_SEED))
    ap.add_argument("--prune", action="store_true", help="删除 seed 中已不存在的文档")
    args = ap.parse_args()
    docs = json.loads(Path(args.file).read_text(encoding="utf-8"))
    ctx = ctx_for(args.base)

    _, listing = call(args.base, "GET", "/guide-docs", ctx=ctx)
    existing = {d["slug"]: d["id"] for d in listing.get("items", [])}

    created = updated = 0
    for d in docs:
        payload = {k: d[k] for k in ("slug", "title", "module", "summary", "sort_order", "status", "content")}
        if payload["slug"] in existing:
            call(args.base, "PATCH", f"/guide-docs/{existing[payload['slug']]}", payload, ctx=ctx)
            updated += 1
        else:
            call(args.base, "POST", "/guide-docs", payload, ctx=ctx)
            created += 1

    removed = 0
    if args.prune:
        keep = {d["slug"] for d in docs}
        for slug, doc_id in existing.items():
            if slug not in keep:
                call(args.base, "DELETE", f"/guide-docs/{doc_id}", ctx=ctx)
                removed += 1
        if removed:
            print(f"pruned {removed} docs not in seed")

    _, after = call(args.base, "GET", "/guide-docs", ctx=ctx)
    print(f"seed {len(docs)} docs -> created {created}, updated {updated}, pruned {removed}; total now {after.get('total')}")
    for d in after.get("items", []):
        print(f"  [{d['sort_order']:>3}] {d['slug']:<18} {d['title']}  ({len(d['content'])} blocks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
