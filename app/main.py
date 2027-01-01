"""FastAPI backend serving Bambu Lab P2S live telemetry & camera (go2rtc / RTSPS / mock)."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.camera import CameraManager
from app.mqtt_client import TelemetryManager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
manager = TelemetryManager()
camera = CameraManager(mock_mode=manager.mock_mode)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    loop = asyncio.get_running_loop()
    manager.start(loop)
    try:
        yield
    finally:
        camera.stop()
        manager.stop()


app = FastAPI(
    title="Bambu Lab P2S LAN Telemetry Dashboard",
    version="1.4.0",
    lifespan=lifespan,
)


@app.get("/api/health")
async def health() -> JSONResponse:
    snap = manager.get_snapshot()
    cam = camera.get_status()
    return JSONResponse(
        {
            "ok": True,
            "mode": snap["mode"],
            "connected": snap["connected"],
            "last_update": snap["last_update"],
            "last_error": snap["last_error"],
            "camera_mode": cam["mode"],
            "camera_status": cam["status"],
        },
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/status")
async def status() -> JSONResponse:
    snap = manager.get_snapshot()
    snap["camera"] = camera.get_status()
    return JSONResponse(
        snap,
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/camera/status")
async def camera_status() -> JSONResponse:
    return JSONResponse(
        camera.get_status(),
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/camera/snapshot")
async def camera_snapshot() -> Response:
    if not camera.snapshot_available:
        cam = camera.get_status()
        raise HTTPException(
            status_code=503,
            detail=cam.get("last_error")
            or "Camera snapshot unavailable. Configure CAMERA_EMBED_URL (go2rtc) or BAMBU_RTSP_URL.",
        )
    frame = await asyncio.get_running_loop().run_in_executor(None, camera.get_snapshot_jpeg, 6.0)
    if not frame:
        cam = camera.get_status()
        raise HTTPException(
            status_code=503,
            detail=cam.get("last_error") or "Timed out waiting for camera frame.",
        )
    return Response(
        content=frame,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "no-store, no-cache",
            "Content-Disposition": 'inline; filename="bambu-p2s-snapshot.jpg"',
        },
    )


@app.get("/api/camera/stream")
async def camera_stream() -> StreamingResponse:
    if not camera.mjpeg_available:
        cam = camera.get_status()
        if cam["mode"] == "go2rtc":
            raise HTTPException(
                status_code=400,
                detail="MJPEG stream endpoint is unused in go2rtc embed mode; use embed_url from /api/camera/status.",
            )
        raise HTTPException(
            status_code=503,
            detail=cam.get("last_error") or "Camera is disabled. Set CAMERA_ENABLED=true in .env.",
        )
    return StreamingResponse(
        camera.mjpeg_stream(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/raw")
async def raw_state() -> JSONResponse:
    return JSONResponse(
        manager.get_raw_state(),
        headers={"Cache-Control": "no-store"},
    )


@app.post("/api/pushall")
async def trigger_pushall() -> JSONResponse:
    sent = manager.request_pushall()
    return JSONResponse(
        {
            "sent": sent,
            "note": (
                "pushall request published"
                if sent
                else "Skipped (demo mode, disconnected, or within 15s cooldown)"
            ),
        },
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/stream")
async def stream() -> StreamingResponse:
    queue = manager.subscribe()

    async def event_generator() -> AsyncGenerator[str, None]:
        try:
            initial = manager.get_snapshot()
            initial["camera"] = camera.get_status()
            yield f"data: {json.dumps(initial)}\n\n"
            while True:
                try:
                    snapshot = await asyncio.wait_for(queue.get(), timeout=15.0)
                    snapshot["camera"] = camera.get_status()
                    yield f"data: {json.dumps(snapshot)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            manager.unsubscribe(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-store",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
