"""Phone server for Telnyx.

    python server.py            # listens on PORT, default 8765

When a call arrives, Telnyx asks POST /texml what to do. The answer tells it to
open a media stream to /ws, and from then on the receptionist is on the line.
"""

from __future__ import annotations

import os

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import Response

load_dotenv()

from pipecat.runner.utils import parse_telephony_websocket  # noqa: E402

from agent.bot import answer_phone  # noqa: E402  (reads keys from .env)

HOLD_SECONDS = int(os.getenv("CALL_HOLD_SECONDS", "40"))


def stream_instructions(host: str) -> str:
    """TeXML that connects the call audio to our WebSocket and keeps the line open meanwhile."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f'<Connect><Stream url="wss://{host}/ws" bidirectionalMode="rtp"/></Connect>'
        f'<Pause length="{HOLD_SECONDS}"/>'
        "</Response>"
    )


def create_app() -> FastAPI:
    app = FastAPI(title="AI receptionist phone server")

    @app.post("/texml")
    async def incoming_call(request: Request) -> Response:
        host = os.getenv("PUBLIC_HOST") or request.headers["host"]
        return Response(stream_instructions(host), media_type="application/xml")

    @app.websocket("/ws")
    async def media_stream(websocket: WebSocket):
        await websocket.accept()
        provider, call_data = await parse_telephony_websocket(websocket)
        if provider == "telnyx":
            await answer_phone(websocket, call_data)
        else:
            await websocket.close()

    @app.get("/health")
    async def health():
        return {"ok": True}

    return app


app = create_app()

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8765")))
