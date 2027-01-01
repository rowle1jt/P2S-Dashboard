"""Managed camera backend supporting go2rtc embed/proxy, RTSPS ffmpeg, and mock mode."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncGenerator
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

logger = logging.getLogger("bambu_dashboard.camera")

_URL_CREDS_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://)([^:/@\s]+):([^@\s]+)@")
_JPEG_SOI = b"\xff\xd8"
_JPEG_EOI = b"\xff\xd9"

MOCK_FRAMES_DIR = Path(__file__).resolve().parent / "mock_frames"


def mask_url_credentials(text: str | None) -> str | None:
    """Redact user:password credentials from URLs and error text."""
    if not text:
        return text
    return _URL_CREDS_RE.sub(r"\1***:***@", text)


def normalize_rtsp_url(raw_url: str | None) -> str:
    """Normalize Bambu rtspx:// URLs to rtsps:// so ffmpeg can open them."""
    url = (raw_url or "").strip()
    if not url:
        return ""
    if url.lower().startswith("rtspx://"):
        return "rtsps://" + url[len("rtspx://") :]
    return url


def derive_go2rtc_snapshot_url(embed_url: str | None) -> str:
    """Derive go2rtc /api/frame.jpeg?src=<name> snapshot URL from a stream.html URL."""
    raw = (embed_url or "").strip()
    if not raw:
        return ""
    parts = urlsplit(raw)
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
        return ""
    qs = parse_qs(parts.query)
    src_values = qs.get("src") or []
    src = src_values[0].strip() if src_values else ""
    if not src:
        return ""

    path = parts.path or ""
    if path.endswith("/stream.html"):
        base_path = path[: -len("/stream.html")]
    elif path.endswith("stream.html"):
        base_path = path[: -len("stream.html")].rstrip("/")
    else:
        base_path = path.rstrip("/")

    snapshot_path = f"{base_path}/api/frame.jpeg"
    snapshot_query = urlencode({"src": src})
    return urlunsplit((parts.scheme, parts.netloc, snapshot_path, snapshot_query, ""))


def _is_truthy(val: str | None) -> bool:
    return (val or "").strip().lower() in {"1", "true", "yes", "on"}


def _clamp_int(val: str | None, default: int, lo: int, hi: int) -> int:
    try:
        num = int((val or "").strip())
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, num))


class CameraManager:
    """Unified camera manager for go2rtc embed mode, RTSPS ffmpeg, and demo frames."""

    def __init__(self, *, mock_mode: bool = False) -> None:
        self.mock_mode = mock_mode
        self.enabled_flag = _is_truthy(os.getenv("CAMERA_ENABLED", "false"))
        self.fps = _clamp_int(os.getenv("CAMERA_FPS"), 10, 1, 30)
        self.width = _clamp_int(os.getenv("CAMERA_WIDTH"), 1280, 320, 1920)
        self.idle_seconds = _clamp_int(os.getenv("CAMERA_IDLE_SECONDS"), 15, 5, 300)

        self._access_code = os.getenv("BAMBU_ACCESS_CODE", "").strip()
        self._embed_url = self._resolve_embed_url()
        self._go2rtc_snapshot_url = self._resolve_go2rtc_snapshot_url()
        self._rtsp_url = self._resolve_rtsp_url()
        self._ffmpeg_path = shutil.which("ffmpeg")
        self.mode = self._resolve_mode()

        self._lock = threading.Lock()
        self._frame_cond = threading.Condition(self._lock)
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen[bytes] | None = None

        self._latest_frame: bytes | None = None
        self._frame_seq: int = 0
        self._last_frame_at: str | None = None
        self._viewer_count: int = 0
        self._last_activity_mono: float = 0.0
        self._status: str = self._initial_status()
        self._last_error: str | None = self._initial_error()
        self._mock_frames: list[bytes] = self._load_mock_frames() if self.mock_mode else []

    def _resolve_embed_url(self) -> str:
        raw = os.getenv("CAMERA_EMBED_URL", "").strip()
        if raw and raw.lower().startswith(("http://", "https://")):
            return raw
        # Convenience alias if someone sets CAMERA_STREAM_URL to an http(s) go2rtc page
        alt = os.getenv("CAMERA_STREAM_URL", "").strip()
        if alt and alt.lower().startswith(("http://", "https://")):
            return alt
        return ""

    def _resolve_go2rtc_snapshot_url(self) -> str:
        override = os.getenv("CAMERA_SNAPSHOT_URL", "").strip()
        if override and override.lower().startswith(("http://", "https://")):
            return override
        return derive_go2rtc_snapshot_url(self._embed_url)

    def _resolve_rtsp_url(self) -> str:
        override = os.getenv("BAMBU_RTSP_URL", "").strip()
        if override:
            return normalize_rtsp_url(override)
        alt = os.getenv("CAMERA_STREAM_URL", "").strip()
        if alt and alt.lower().startswith(("rtspx://", "rtsps://")):
            return normalize_rtsp_url(alt)
        if not self.enabled_flag:
            return ""
        host = os.getenv("BAMBU_IP", "").strip()
        if host and self._access_code:
            return f"rtsps://bblp:{self._access_code}@{host}:322/streaming/live/1"
        return ""

    def _resolve_mode(self) -> str:
        if self.mock_mode:
            return "mock"
        if not self.enabled_flag:
            return "disabled"
        explicit = os.getenv("CAMERA_MODE", "").strip().lower()
        if explicit in {"go2rtc", "rtsp"}:
            return explicit
        if self._embed_url:
            return "go2rtc"
        if self._rtsp_url:
            return "rtsp"
        return "disabled"

    def _initial_status(self) -> str:
        if self.mode == "mock":
            return "mock"
        if self.mode == "disabled":
            return "disabled"
        if self.mode == "go2rtc":
            return "live" if self._embed_url else "error"
        # rtsp mode
        if not self._rtsp_url or not self._ffmpeg_path:
            return "error"
        return "idle"

    def _initial_error(self) -> str | None:
        if self.mode in {"mock", "disabled"}:
            return None
        if self.mode == "go2rtc":
            if not self._embed_url:
                return (
                    "CAMERA_MODE=go2rtc but CAMERA_EMBED_URL is missing or not an http(s):// URL."
                )
            return None
        # rtsp mode
        if not self._rtsp_url:
            return (
                "CAMERA_MODE=rtsp but no stream URL could be resolved. "
                "Set BAMBU_RTSP_URL or both BAMBU_IP and BAMBU_ACCESS_CODE."
            )
        if not self._ffmpeg_path:
            return "ffmpeg binary not found in container PATH."
        return None

    def _load_mock_frames(self) -> list[bytes]:
        frames: list[bytes] = []
        if MOCK_FRAMES_DIR.is_dir():
            for path in sorted(MOCK_FRAMES_DIR.glob("frame_*.jpg")):
                try:
                    frames.append(path.read_bytes())
                except Exception:
                    pass
        return frames

    def _sanitize_error(self, text: str | None) -> str | None:
        if not text:
            return text
        cleaned = mask_url_credentials(text) or ""
        if self._access_code:
            cleaned = cleaned.replace(self._access_code, "***")
        return cleaned.strip()[:400]

    @property
    def is_available(self) -> bool:
        if self.mode == "mock":
            return len(self._mock_frames) > 0
        if self.mode == "go2rtc":
            return bool(self._embed_url)
        if self.mode == "rtsp":
            return bool(self._rtsp_url and self._ffmpeg_path)
        return False

    @property
    def mjpeg_available(self) -> bool:
        if self.mode == "mock":
            return len(self._mock_frames) > 0
        if self.mode == "rtsp":
            return bool(self._rtsp_url and self._ffmpeg_path)
        return False

    @property
    def snapshot_available(self) -> bool:
        if self.mode == "mock":
            return len(self._mock_frames) > 0
        if self.mode == "go2rtc":
            return bool(self._go2rtc_snapshot_url)
        if self.mode == "rtsp":
            return bool(self._rtsp_url and self._ffmpeg_path)
        return False

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            if self.mode == "go2rtc":
                source = mask_url_credentials(self._embed_url)
            elif self.mode == "rtsp":
                source = mask_url_credentials(self._rtsp_url)
            elif self.mode == "mock":
                source = "mock://demo-frames"
            else:
                source = None

            return {
                "enabled": self.mode != "disabled",
                "mode": self.mode,
                "status": self._status,
                "last_error": self._last_error,
                "configured": self.is_available,
                "embed_url": mask_url_credentials(self._embed_url) if self.mode == "go2rtc" else None,
                "snapshot_available": self.snapshot_available,
                "mjpeg_available": self.mjpeg_available,
                "viewer_count": self._viewer_count,
                "frame_count": self._frame_seq,
                "last_frame_at": self._last_frame_at,
                "ffmpeg_available": bool(self._ffmpeg_path),
                "source_masked": source,
                "fps": self.fps if self.mode == "rtsp" else (1 if self.mode == "mock" else None),
                "width": self.width if self.mode == "rtsp" else (960 if self.mode == "mock" else None),
            }

    def _ensure_worker_started(self) -> None:
        if not self.mjpeg_available:
            return
        with self._lock:
            self._last_activity_mono = time.monotonic()
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            target = self._run_mock_loop if self.mode == "mock" else self._run_ffmpeg_loop
            self._thread = threading.Thread(target=target, daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        with self._lock:
            proc = self._proc
            self._proc = None
            self._frame_cond.notify_all()
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        with self._lock:
            if self.mode == "rtsp" and self.is_available:
                self._status = "idle"

    def _build_ffmpeg_command(self) -> list[str]:
        return [
            self._ffmpeg_path or "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "warning",
            "-rtsp_transport",
            "tcp",
            "-fflags",
            "nobuffer",
            "-flags",
            "low_delay",
            "-i",
            self._rtsp_url,
            "-an",
            "-vf",
            f"scale={self.width}:-2,fps={self.fps}",
            "-q:v",
            "5",
            "-f",
            "mjpeg",
            "pipe:1",
        ]

    def _run_mock_loop(self) -> None:
        idx = 0
        while not self._stop_event.is_set():
            if self._mock_frames:
                frame = self._mock_frames[idx % len(self._mock_frames)]
                idx += 1
                with self._frame_cond:
                    self._latest_frame = frame
                    self._frame_seq += 1
                    self._last_frame_at = datetime.now(timezone.utc).isoformat()
                    self._status = "mock"
                    self._last_error = None
                    self._frame_cond.notify_all()
            with self._lock:
                idle_too_long = (
                    self._viewer_count == 0
                    and (time.monotonic() - self._last_activity_mono) > self.idle_seconds
                )
            if idle_too_long:
                break
            self._stop_event.wait(0.9)

    def _run_ffmpeg_loop(self) -> None:
        cmd = self._build_ffmpeg_command()
        logger.info("Starting camera ffmpeg worker for %s", mask_url_credentials(self._rtsp_url))

        while not self._stop_event.is_set():
            with self._lock:
                idle_too_long = (
                    self._viewer_count == 0
                    and (time.monotonic() - self._last_activity_mono) > self.idle_seconds
                )
                if idle_too_long:
                    self._status = "idle"
                    break
                self._status = "connecting"

            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    bufsize=0,
                )
            except Exception as exc:
                err = self._sanitize_error(f"Failed to start ffmpeg: {exc}")
                logger.warning(err)
                with self._lock:
                    self._status = "error"
                    self._last_error = err
                self._stop_event.wait(5.0)
                continue

            with self._lock:
                self._proc = proc

            buf = bytearray()
            stderr_chunks: list[bytes] = []

            def _drain_stderr(pipe: Any) -> None:
                try:
                    for line in iter(pipe.readline, b""):
                        if len(stderr_chunks) < 12:
                            stderr_chunks.append(line)
                except Exception:
                    pass

            stderr_thread = threading.Thread(
                target=_drain_stderr, args=(proc.stderr,), daemon=True
            )
            stderr_thread.start()

            try:
                assert proc.stdout is not None
                while not self._stop_event.is_set():
                    with self._lock:
                        if (
                            self._viewer_count == 0
                            and (time.monotonic() - self._last_activity_mono) > self.idle_seconds
                        ):
                            logger.info("Camera idle timeout reached; stopping ffmpeg worker")
                            break

                    chunk = proc.stdout.read(16384)
                    if not chunk:
                        break
                    buf.extend(chunk)

                    while True:
                        soi = buf.find(_JPEG_SOI)
                        if soi < 0:
                            if len(buf) > 2:
                                del buf[:-2]
                            break
                        if soi > 0:
                            del buf[:soi]
                        eoi = buf.find(_JPEG_EOI, 2)
                        if eoi < 0:
                            break
                        frame = bytes(buf[: eoi + 2])
                        del buf[: eoi + 2]
                        with self._frame_cond:
                            self._latest_frame = frame
                            self._frame_seq += 1
                            self._last_frame_at = datetime.now(timezone.utc).isoformat()
                            self._status = "live"
                            self._last_error = None
                            self._frame_cond.notify_all()
            finally:
                if proc.poll() is None:
                    try:
                        proc.terminate()
                        proc.wait(timeout=2.0)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass
                stderr_thread.join(timeout=1.0)
                with self._lock:
                    self._proc = None

            if self._stop_event.is_set():
                break

            with self._lock:
                still_idle = (
                    self._viewer_count == 0
                    and (time.monotonic() - self._last_activity_mono) > self.idle_seconds
                )
                if still_idle:
                    self._status = "idle"
                    break
                raw_err = b"".join(stderr_chunks).decode("utf-8", errors="replace").strip()
                err_msg = self._sanitize_error(
                    raw_err or f"ffmpeg stream exited (code {proc.returncode})"
                )
                self._status = "error"
                self._last_error = err_msg
                logger.warning("Camera stream error: %s", err_msg)

            self._stop_event.wait(3.0)

    def _fetch_go2rtc_snapshot(self, timeout: float = 6.0) -> bytes | None:
        if not self._go2rtc_snapshot_url:
            return None
        try:
            req = urllib.request.Request(
                self._go2rtc_snapshot_url,
                headers={"Accept": "image/jpeg,image/*,*/*"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
            if data:
                with self._lock:
                    self._last_frame_at = datetime.now(timezone.utc).isoformat()
                    self._last_error = None
                return data
            return None
        except Exception as exc:
            err = self._sanitize_error(f"go2rtc snapshot failed: {exc}")
            logger.warning(err)
            with self._lock:
                self._last_error = err
            return None

    def get_snapshot_jpeg(self, timeout: float = 6.0) -> bytes | None:
        """Return latest JPEG frame via go2rtc proxy, ffmpeg worker, or mock frames."""
        if self.mode == "mock" and self._mock_frames:
            with self._lock:
                self._last_activity_mono = time.monotonic()
                return self._latest_frame or self._mock_frames[0]

        if self.mode == "go2rtc":
            return self._fetch_go2rtc_snapshot(timeout=timeout)

        if self.mode != "rtsp" or not self.is_available:
            return None

        self._ensure_worker_started()
        deadline = time.monotonic() + timeout
        with self._frame_cond:
            while self._latest_frame is None and not self._stop_event.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._frame_cond.wait(timeout=remaining)
            self._last_activity_mono = time.monotonic()
            return self._latest_frame

    async def mjpeg_stream(self) -> AsyncGenerator[bytes, None]:
        """Async generator yielding multipart MJPEG frames (rtsp/mock modes)."""
        if not self.mjpeg_available:
            return

        with self._lock:
            self._viewer_count += 1
            self._last_activity_mono = time.monotonic()
        self._ensure_worker_started()

        last_seq = -1
        loop = asyncio.get_running_loop()

        def _wait_next_frame(prev_seq: int, timeout: float) -> tuple[int, bytes | None]:
            with self._frame_cond:
                if self._frame_seq == prev_seq and not self._stop_event.is_set():
                    self._frame_cond.wait(timeout=timeout)
                return self._frame_seq, self._latest_frame

        try:
            while not self._stop_event.is_set():
                seq, frame = await loop.run_in_executor(
                    None, _wait_next_frame, last_seq, 2.0
                )
                if frame is not None and seq != last_seq:
                    last_seq = seq
                    yield (
                        b"--frame\r\n"
                        b"Content-Type: image/jpeg\r\n"
                        + f"Content-Length: {len(frame)}\r\n\r\n".encode("ascii")
                        + frame
                        + b"\r\n"
                    )
        except asyncio.CancelledError:
            pass
        finally:
            with self._lock:
                self._viewer_count = max(0, self._viewer_count - 1)
                self._last_activity_mono = time.monotonic()
