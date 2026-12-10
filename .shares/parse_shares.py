# -*- coding: utf-8 -*-
"""Parse ChatGPT share JSON payloads into readable markdown transcripts."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def load(name):
    with open(os.path.join(HERE, name), "r", encoding="utf-8-sig") as f:
        return json.load(f)


def walk_messages(data):
    """Return list of (role, text) in conversation order."""
    out = []

    def text_of(msg):
        if not isinstance(msg, dict):
            return ""
        content = msg.get("content") or {}
        ctype = content.get("content_type")
        parts = content.get("parts")
        chunks = []
        if isinstance(parts, list):
            for p in parts:
                if isinstance(p, str):
                    chunks.append(p)
                elif isinstance(p, dict):
                    if "text" in p and isinstance(p["text"], str):
                        chunks.append(p["text"])
                    elif p.get("content_type") == "text":
                        chunks.append(str(p.get("text", "")))
        if not chunks and content.get("text"):
            chunks.append(str(content["text"]))
        return "\n\n".join(x for x in chunks if x)

    # Case A: linear_conversation list
    conv = data.get("linear_conversation") or data.get("conversation")
    if isinstance(conv, list) and conv:
        for item in conv:
            if isinstance(item, dict) and "message" in item:
                m = item["message"]
                if not isinstance(m, dict):
                    continue
                role = (m.get("author") or {}).get("role", "?")
                t = text_of(m)
                if t.strip():
                    out.append((role, t))
        if out:
            return out

    # Case B: mapping dict
    mapping = data.get("mapping")
    if isinstance(mapping, dict):
        nodes = []
        for nid, node in mapping.items():
            if not isinstance(node, dict):
                continue
            m = node.get("message")
            if not isinstance(m, dict):
                continue
            role = (m.get("author") or {}).get("role", "?")
            t = text_of(m)
            ct = (m.get("create_time") or 0)
            parent = node.get("parent")
            if t.strip():
                nodes.append((ct, role, t, nid, parent))
        nodes.sort(key=lambda x: (x[0] or 0))
        return [(r, t) for _, r, t, _, _ in nodes]

    return out


def main():
    files = sys.argv[1:] or ["share1.json", "share2.json", "share3.json"]
    for fn in files:
        path = os.path.join(HERE, fn)
        if not os.path.exists(path):
            continue
        data = load(fn)
        print("=" * 80)
        print("FILE:", fn)
        print("top-level keys:", list(data.keys())[:40])
        print("title:", data.get("title"))
        msgs = walk_messages(data)
        print("messages:", len(msgs))
        for i, (role, t) in enumerate(msgs[:3]):
            print(f"  [{i}] {role}: {t[:200]!r}")
        print()

    # dump full transcripts
    for fn in files:
        path = os.path.join(HERE, fn)
        if not os.path.exists(path):
            continue
        data = load(fn)
        msgs = walk_messages(data)
        base = fn.replace(".json", "")
        with open(os.path.join(HERE, base + ".md"), "w", encoding="utf-8") as f:
            f.write(f"# {data.get('title') or base}\n\n")
            for role, t in msgs:
                label = {"user": "## 用户", "assistant": "## 助手", "system": "## 系统"}.get(role, f"## {role}")
                f.write(label + "\n\n" + t.strip() + "\n\n---\n\n")
        print(f"wrote {base}.md ({len(msgs)} messages, {sum(len(t) for _, t in msgs)} chars)")


if __name__ == "__main__":
    main()
