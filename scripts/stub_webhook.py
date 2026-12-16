"""批 3 端到端冒烟用的桩回调接收端：记录收到的 webhook（含签名头），供 e2e 校验。

启动：uvicorn stub_webhook:app --app-dir scripts --port 18120
"""

from __future__ import annotations

from fastapi import FastAPI, Header, Request

app = FastAPI(title="stub-webhook")
EVENTS: list[dict] = []


@app.post("/hook")
async def hook(
    request: Request,
    x_unicore_signature: str | None = Header(default=None, alias="X-UniCore-Signature"),
    x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
):
    body = await request.body()
    EVENTS.append(
        {
            "signature": x_unicore_signature or "",
            "request_id": x_request_id or "",
            "body": body.decode("utf-8", errors="replace"),
        }
    )
    return {"ok": True}


@app.get("/events")
def events() -> dict:
    return {"items": EVENTS}


@app.delete("/events", status_code=204)
def clear() -> None:
    EVENTS.clear()
