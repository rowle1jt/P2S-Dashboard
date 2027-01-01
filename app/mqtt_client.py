"""Background Bambu Lab P2S LAN MQTT client & state manager."""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import ssl
import threading
import time
from datetime import datetime, timezone
from typing import Any

import paho.mqtt.client as mqtt

from app.mock_data import initial_mock_state, step_mock_delta
from app.parser import build_snapshot, deep_merge

logger = logging.getLogger("bambu_dashboard.mqtt")


def mask_serial(serial: str | None) -> str | None:
    if not serial:
        return None
    if len(serial) <= 6:
        return "*" * len(serial)
    return f"{serial[:3]}•••{serial[-4:]}"


class TelemetryManager:
    """Thread-safe holder for Bambu P2S MQTT state and SSE subscriber fan-out."""

    def __init__(self) -> None:
        self.mock_mode = os.getenv("MOCK_DATA", "false").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        self.host = os.getenv("BAMBU_IP", "").strip()
        self.port = int(os.getenv("BAMBU_PORT", "8883").strip() or "8883")
        self.serial = os.getenv("BAMBU_SERIAL", "").strip()
        self.access_code = os.getenv("BAMBU_ACCESS_CODE", "").strip()
        self.tls_verify = os.getenv("BAMBU_TLS_VERIFY", "false").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        self.ca_cert_path = os.getenv("BAMBU_CA_CERT", "").strip() or None

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._client: mqtt.Client | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

        self._raw_state: dict[str, Any] = {}
        self._connected: bool = False
        self._last_update: str | None = None
        self._last_error: str | None = None
        self._last_pushall_ts: float = 0.0

    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self._stop_event.clear()

        if self.mock_mode:
            logger.info("Starting in MOCK_DATA=true demo mode")
            with self._lock:
                self._raw_state = initial_mock_state()
                self._connected = True
                self._last_update = datetime.now(timezone.utc).isoformat()
                self._last_error = None
            self._thread = threading.Thread(target=self._run_mock_loop, daemon=True)
            self._thread.start()
            return

        if not (self.host and self.serial and self.access_code):
            msg = (
                "Missing required env vars (BAMBU_IP, BAMBU_SERIAL, BAMBU_ACCESS_CODE). "
                "Set them in .env or enable MOCK_DATA=true to preview."
            )
            logger.warning(msg)
            with self._lock:
                self._connected = False
                self._last_error = msg
            return

        self._thread = threading.Thread(target=self._run_mqtt_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        client = self._client
        if client is not None:
            try:
                client.disconnect()
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def get_snapshot(self) -> dict[str, Any]:
        with self._lock:
            return build_snapshot(
                self._raw_state,
                connected=self._connected,
                mode="mock" if self.mock_mode else "live",
                last_update=self._last_update,
                last_error=self._last_error,
                printer_serial_masked=(
                    "DEMO•••P2S" if self.mock_mode else mask_serial(self.serial)
                ),
            )

    def get_raw_state(self) -> dict[str, Any]:
        with self._lock:
            return {
                "mode": "mock" if self.mock_mode else "live",
                "connected": self._connected,
                "last_update": self._last_update,
                "last_error": self._last_error,
                "raw": copy.deepcopy(self._raw_state),
            }

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=10)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(queue)

    def _notify_subscribers(self) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        snapshot = self.get_snapshot()

        def _push() -> None:
            for q in list(self._subscribers):
                try:
                    if q.full():
                        try:
                            q.get_nowait()
                        except asyncio.QueueEmpty:
                            pass
                    q.put_nowait(snapshot)
                except Exception:
                    self._subscribers.discard(q)

        loop.call_soon_threadsafe(_push)

    def request_pushall(self, *, force: bool = False) -> bool:
        """Send a pushall request on demand (rate-limited to protect printer MCU)."""
        if self.mock_mode:
            return False
        now = time.monotonic()
        if not force and (now - self._last_pushall_ts) < 15.0:
            return False
        client = self._client
        if client is None or not self._connected:
            return False
        request_topic = f"device/{self.serial}/request"
        payload = json.dumps(
            {
                "pushing": {
                    "sequence_id": str(int(now) % 100000),
                    "command": "pushall",
                }
            }
        )
        try:
            client.publish(request_topic, payload, qos=0)
            self._last_pushall_ts = now
            logger.info("Published pushall request to %s", request_topic)
            return True
        except Exception as exc:
            logger.warning("Failed to publish pushall: %s", exc)
            return False

    def _run_mock_loop(self) -> None:
        tick = 0
        while not self._stop_event.wait(2.5):
            tick += 1
            with self._lock:
                delta = step_mock_delta(self._raw_state, tick)
                deep_merge(self._raw_state, delta)
                self._last_update = datetime.now(timezone.utc).isoformat()
            self._notify_subscribers()

    def _run_mqtt_loop(self) -> None:
        report_topic = f"device/{self.serial}/report"
        request_topic = f"device/{self.serial}/request"

        client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"bambu-p2s-dash-{int(time.time()) % 10000}",
            protocol=mqtt.MQTTv311,
        )
        client.username_pw_set("bblp", self.access_code)

        if self.tls_verify and self.ca_cert_path:
            client.tls_set(
                ca_certs=self.ca_cert_path,
                cert_reqs=ssl.CERT_REQUIRED,
                tls_version=ssl.PROTOCOL_TLS_CLIENT,
            )
            client.tls_insecure_set(False)
        else:
            # Bambu printers present a self-signed device certificate on LAN port 8883.
            # Traffic remains TLS-encrypted; certificate chain verification is skipped.
            client.tls_set(
                cert_reqs=ssl.CERT_NONE,
                tls_version=ssl.PROTOCOL_TLS_CLIENT,
            )
            client.tls_insecure_set(True)

        client.reconnect_delay_set(min_delay=1, max_delay=30)

        def on_connect(
            _client: mqtt.Client,
            _userdata: Any,
            _flags: Any,
            reason_code: Any,
            _properties: Any,
        ) -> None:
            rc_val = getattr(reason_code, "value", reason_code)
            if rc_val == 0:
                logger.info("Connected to Bambu P2S MQTT at %s:%s", self.host, self.port)
                with self._lock:
                    self._connected = True
                    self._last_error = None
                _client.subscribe(report_topic, qos=0)
                pushall = json.dumps(
                    {
                        "pushing": {
                            "sequence_id": "0",
                            "command": "pushall",
                        }
                    }
                )
                _client.publish(request_topic, pushall, qos=0)
                self._last_pushall_ts = time.monotonic()
                self._notify_subscribers()
            else:
                msg = f"MQTT connection rejected (code {reason_code})"
                logger.warning(msg)
                with self._lock:
                    self._connected = False
                    self._last_error = msg
                self._notify_subscribers()

        def on_disconnect(
            _client: mqtt.Client,
            _userdata: Any,
            _disconnect_flags: Any,
            reason_code: Any,
            _properties: Any,
        ) -> None:
            logger.info("Disconnected from Bambu P2S MQTT (code %s)", reason_code)
            with self._lock:
                self._connected = False
                if getattr(reason_code, "value", reason_code) not in (0, None):
                    self._last_error = f"Disconnected (code {reason_code})"
            self._notify_subscribers()

        def on_message(_client: mqtt.Client, _userdata: Any, msg: mqtt.MQTTMessage) -> None:
            try:
                payload = json.loads(msg.payload.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return
            if not isinstance(payload, dict):
                return

            updated = False
            with self._lock:
                if "print" in payload and isinstance(payload["print"], dict):
                    self._raw_state.setdefault("print", {})
                    deep_merge(self._raw_state["print"], payload["print"])
                    updated = True
                for key, val in payload.items():
                    if key == "print":
                        continue
                    if isinstance(val, dict):
                        self._raw_state.setdefault(key, {})
                        if isinstance(self._raw_state[key], dict):
                            deep_merge(self._raw_state[key], val)
                        else:
                            self._raw_state[key] = val
                        updated = True
                if updated:
                    self._last_update = datetime.now(timezone.utc).isoformat()
            if updated:
                self._notify_subscribers()

        client.on_connect = on_connect
        client.on_disconnect = on_disconnect
        client.on_message = on_message
        self._client = client

        while not self._stop_event.is_set():
            try:
                logger.info("Connecting to Bambu P2S MQTT broker %s:%s...", self.host, self.port)
                client.connect(self.host, self.port, keepalive=60)
                client.loop_forever(retry_first_connection=True)
            except Exception as exc:
                msg = f"MQTT connection error: {type(exc).__name__}: {exc}"
                logger.warning(msg)
                with self._lock:
                    self._connected = False
                    self._last_error = msg
                self._notify_subscribers()
                self._stop_event.wait(5.0)
