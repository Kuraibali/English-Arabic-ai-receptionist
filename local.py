"""Call the receptionist from a browser tab instead of a phone.

    python local.py             # then open http://localhost:7860

Same prompt, tools and voices as a phone call; the audio travels over WebRTC
instead of a phone line. The page shows the conversation as it happens, with
English translations and a card for each booking. Add ?replay=<scenario> to the
address to play back a rehearsal call without any speech keys.
"""

from __future__ import annotations

import os
from pathlib import Path

import uvicorn
from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI
from fastapi.staticfiles import StaticFiles

load_dotenv()

from pipecat.transports.base_transport import TransportParams  # noqa: E402
from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection  # noqa: E402
from pipecat.transports.smallwebrtc.request_handler import (  # noqa: E402
    SmallWebRTCPatchRequest,
    SmallWebRTCRequest,
    SmallWebRTCRequestHandler,
)
from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport  # noqa: E402

from agent.bot import run_call  # noqa: E402

WEB_DIR = Path(__file__).parent / "web"


async def browser_call(connection: SmallWebRTCConnection) -> None:
    transport = SmallWebRTCTransport(
        webrtc_connection=connection,
        params=TransportParams(audio_in_enabled=True, audio_out_enabled=True),
    )
    await run_call(transport, caller="browser", captions=True)


def create_app() -> FastAPI:
    app = FastAPI(title="AI receptionist browser demo")
    signalling = SmallWebRTCRequestHandler()

    @app.post("/api/offer")
    async def offer(request: SmallWebRTCRequest, background: BackgroundTasks):
        async def connected(connection: SmallWebRTCConnection):
            background.add_task(browser_call, connection)

        return await signalling.handle_web_request(request, connected)

    @app.patch("/api/offer")
    async def more_candidates(request: SmallWebRTCPatchRequest):
        await signalling.handle_patch_request(request)
        return {"status": "ok"}

    # Last, so the API routes above take priority over static files.
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app


app = create_app()

if __name__ == "__main__":
    port = int(os.getenv("LOCAL_PORT", "7860"))
    print(f"\n  Call page: http://localhost:{port}\n  Replay without keys: http://localhost:{port}/?replay=ar01\n")
    uvicorn.run(app, host="localhost", port=port)
