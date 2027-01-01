# Bambu Lab P2S LAN MQTT Telemetry Dashboard

A lightweight, stateless Dockerized web dashboard for viewing live **Bambu Lab P2S** telemetry and live camera (**go2rtc** embed or optional **RTSPS/RTSPX** via `ffmpeg`) over your local LAN—no external CDN dependencies and no Bambu Cloud credentials required. I built this for personal use for my printer, on my network, hosted on my Docker server for me to use.  Its clean enough and simple enough that I figured others may find use in it as well.  Yes I used AI, but that's not the end of the world, if you don't like it then there is no need to download and run it.

### AI Disclosure: I use PowerShell the most... this is was all Gemini, but it works perfectly for what I wanted to use on my LAN where I already had the required networking and Docker server running.

### Security Disclosure: This is intended ONLY for local LAN use, DO NOT EXPOSE THIS TO THE INTERNET FROM YOUR LAN!

### I have only used this with go2rtc, its worth the 10 minutes it takes to set it up as you can use it for more rtsp streams than just your printer.  Its another small docker container. 

Bambu Lab P2S LAN MQTT Telemetry Dashboard
A lightweight, stateless Dockerized web dashboard for viewing live Bambu Lab P2S telemetry and live camera (go2rtc embed or optional RTSPS/RTSPX via `ffmpeg`) over your local LAN—no external CDN dependencies and no Bambu Cloud credentials required. I built this for personal use for my printer, on my network, hosted on my Docker server for me to use.  Its clean enough and simple enough that I figured others may find use in it as well.  Yes I used AI, but that's not the end of the world, if you don't like it then there is no need to download and run it.
AI Disclosure: I use powershell the most... this is was all Gemini, but it works perfectly for what I wanted to use on my LAN where I already the required Docker server running.
Security Disclosure: This is intended ONLY for local LAN use, DO NOT EXPOSE THIS TO THE INTERNET FROM YOUR LAN!

Features
FastAPI + `paho-mqtt` v2 + Server-Sent Events (SSE) backend with automatic reconnect, polling fallback, and recursive `print` delta merging.
Sends `pushall` on connect to hydrate the full printer state immediately (plus a manual Sync button with a 15-second cooldown to avoid stressing the printer).
Live Camera Card supporting three modes:
`go2rtc` (recommended, zero `ffmpeg` CPU): Embeds your `go2rtc` player (`http://<GO2RTC_HOST>:1984/stream.html?src=<STREAM_NAME>`) directly in a responsive 16:9 `<iframe>` for native low-latency WebRTC/MSE playback. (`http://<GO2RTC_HOST>:1984/api/frame.jpeg?src=<STREAM_NAME>`) to avoid CORS issues. If you use `go2rtc`, `ffmpeg` never runs!
`rtsp` (optional fallback): Transcodes `rtspx://` or `rtsps://` (port `322`) to low-latency MJPEG via a lazy-started single-upstream `ffmpeg` worker with idle auto-shutdown (`CAMERA_IDLE_SECONDS`, default `15s`).
`mock` (`MOCK_DATA=true`): Streams 4 synthetic 16:9 demo JPEG frames with zero hardware required.
UI includes status pill, Pause/Resume (unloads the `<iframe>` or MJPEG stream and pauses when the tab is hidden), Snapshot, and Fullscreen controls. Credentials in URLs or error text are always masked.
Live P2S telemetry UI (dark/light theme toggle persisted in `localStorage`):
Print state, job name/file, progress %, layer `X / Y`, remaining time, local ETA, and speed profile (`Silent` / `Standard` / `Sport` / `Ludicrous`).
Nozzle actual/target, heatbed actual/target, and chamber temperature (when reported).
Part cooling, auxiliary, and chamber fan percentages (converted from Bambu's `0–15` scale) plus Wi-Fi signal strength.
AMS / AMS HT unit temperature, humidity (`% RH` from `humidity_raw` alongside Bambu's `1–5` dryness level), active drying status/countdown, filament color swatches, active spool detection (`state == 27` on P2S), and external spool (`vt_tray`).
Active HMS / print error codes formatted as `HMS_XXXX_XXXX_XXXX_XXXX`.
Collapsible Raw MQTT JSON / Debug Viewer with auto-refresh and copy button.
<img width="1074" height="951" alt="p2sdash-top" src="https://github.com/user-attachments/assets/16529055-f6e8-419a-9865-3221cd9293bd" />
<img width="1058" height="902" alt="p2sdash-bottom" src="https://github.com/user-attachments/assets/624ca2cc-4c29-44d5-a628-38c5a1b6c11f" />

Quick Start
1. Preview with Mock Data (Optional)
```bash
cp .env.example .env
# Edit .env and set MOCK_DATA=true
docker compose up -d --build
```
Open `http://localhost:8080` (or `http://<docker-host-ip>:8080`).
2. Connect to Your Bambu Lab P2S + go2rtc
```env
BAMBU_IP=192.168.1.50
BAMBU_SERIAL=YOUR_PRINTER_SERIAL
BAMBU_ACCESS_CODE=YOUR_8_CHAR_CODE

CAMERA_ENABLED=true
CAMERA_MODE=go2rtc
CAMERA_EMBED_URL=http://<GO2RTC_HOST>:1984/stream.html?src=<STREAM_NAME>

PORT=8080
MOCK_DATA=false
```
Start or restart the container:
```bash
docker compose up -d --build
```
(If you don't run `go2rtc`, set `CAMERA_MODE=rtsp` and optionally `BAMBU_RTSP_URL=rtspx://bblp:<CODE>@<IP>:322/streaming/live/1` to use the built-in `ffmpeg` fallback. Note: `ffmpeg` is installed in the image only for this optional fallback—when using `go2rtc`, it never runs.)
Bambu P2S Firmware & LAN-MQTT Prerequisites (Important)
Connection parameters: TCP port `8883` (MQTT over TLS), username `bblp`, password = LAN Access Code, subscribe `device/<SERIAL>/report`, publish `pushall` to `device/<SERIAL>/request`.
Cloud / Bambu Handy compatibility: Read-only LAN MQTT telemetry does not require enabling LAN-Only Mode or Developer Mode. Leave LAN Only: OFF so Bambu Cloud and Bambu Handy keep working normally.
Camera Liveview caveat: Enabling LAN Only Liveview on the P2S turns on local RTSPS port `322` (used by `go2rtc` or the `ffmpeg` fallback) without turning on full LAN-Only mode.
Network security: Keep ports `8883`, `322`, and `1984` strictly on your local LAN (never port-forward them to the internet), and keep `.env` readable only by your user (`chmod 600 .env`).
API Endpoints
Endpoint	Method	Description
`/`	`GET`	Responsive dark/light dashboard UI
`/api/stream`	`GET`	Server-Sent Events (SSE) stream of normalized telemetry
`/api/status`	`GET`	Latest normalized telemetry snapshot JSON (includes `camera`)
`/api/camera/status`	`GET`	Camera config/status (`mode`: `go2rtc`/`rtsp`/`mock`/`disabled`, `embed_url`, masked source)
`/api/camera/stream`	`GET`	MJPEG stream (`rtsp` and `mock` modes only)
`/api/raw`	`GET`	Deep-merged raw MQTT JSON state (for debugging)
`/api/pushall`	`POST`	Sends a rate-limited `pushall` request (15s cooldown)
`/api/health`	`GET`	Container healthcheck endpoint


Bambu Lab P2S LAN MQTT Telemetry Dashboard

A lightweight, stateless Dockerized web dashboard for viewing live Bambu Lab P2S telemetry and live camera (go2rtc embed or optional RTSPS/RTSPX via `ffmpeg`) over your local LAN—no external CDN dependencies and no Bambu Cloud credentials required. I built this for personal use for my printer, on my network, hosted on my Docker server for me to use.  Its clean enough and simple enough that I figured others may find use in it as well.  Yes I used AI, but that's not the end of the world, if you don't like it then there is no need to download and run it.
AI Disclosure: I use powershell the most... this is was all Gemini, but it works perfectly for what I wanted to use on my LAN where I already the required Docker server running.
Security Disclosure: This is intended ONLY for local LAN use, DO NOT EXPOSE THIS TO THE INTERNET FROM YOUR LAN!

Features
FastAPI + `paho-mqtt` v2 + Server-Sent Events (SSE) backend with automatic reconnect, polling fallback, and recursive `print` delta merging.
Sends `pushall` on connect to hydrate the full printer state immediately (plus a manual Sync button with a 15-second cooldown to avoid stressing the printer).
Live Camera Card supporting three modes:
`go2rtc` (recommended, zero `ffmpeg` CPU): Embeds your `go2rtc` player (`http://<GO2RTC_HOST>:1984/stream.html?src=<STREAM_NAME>`) directly in a responsive 16:9 `<iframe>` for native low-latency WebRTC/MSE playback. (`http://<GO2RTC_HOST>:1984/api/frame.jpeg?src=<STREAM_NAME>`) to avoid CORS issues. If you use `go2rtc`, `ffmpeg` never runs!
`rtsp` (optional fallback): Transcodes `rtspx://` or `rtsps://` (port `322`) to low-latency MJPEG via a lazy-started single-upstream `ffmpeg` worker with idle auto-shutdown (`CAMERA_IDLE_SECONDS`, default `15s`).
`mock` (`MOCK_DATA=true`): Streams 4 synthetic 16:9 demo JPEG frames with zero hardware required.
UI includes status pill, Pause/Resume (unloads the `<iframe>` or MJPEG stream and pauses when the tab is hidden), Snapshot, and Fullscreen controls. Credentials in URLs or error text are always masked.
Live P2S telemetry UI (dark/light theme toggle persisted in `localStorage`):
Print state, job name/file, progress %, layer `X / Y`, remaining time, local ETA, and speed profile (`Silent` / `Standard` / `Sport` / `Ludicrous`).
Nozzle actual/target, heatbed actual/target, and chamber temperature (when reported).
Part cooling, auxiliary, and chamber fan percentages (converted from Bambu's `0–15` scale) plus Wi-Fi signal strength.
AMS / AMS HT unit temperature, humidity (`% RH` from `humidity_raw` alongside Bambu's `1–5` dryness level), active drying status/countdown, filament color swatches, active spool detection (`state == 27` on P2S), and external spool (`vt_tray`).
Active HMS / print error codes formatted as `HMS_XXXX_XXXX_XXXX_XXXX`.
Collapsible Raw MQTT JSON / Debug Viewer with auto-refresh and copy button.
<img width="1074" height="951" alt="p2sdash-top" src="https://github.com/user-attachments/assets/16529055-f6e8-419a-9865-3221cd9293bd" />
<img width="1058" height="902" alt="p2sdash-bottom" src="https://github.com/user-attachments/assets/624ca2cc-4c29-44d5-a628-38c5a1b6c11f" />

Quick Start
1. Preview with Mock Data (Optional)
```bash
cp .env.example .env
# Edit .env and set MOCK_DATA=true
docker compose up -d --build
```
Open `http://localhost:8080` (or `http://<docker-host-ip>:8080`).
2. Connect to Your Bambu Lab P2S + go2rtc
```env
BAMBU_IP=192.168.1.50
BAMBU_SERIAL=YOUR_PRINTER_SERIAL
BAMBU_ACCESS_CODE=YOUR_8_CHAR_CODE

CAMERA_ENABLED=true
CAMERA_MODE=go2rtc
CAMERA_EMBED_URL=http://<GO2RTC_HOST>:1984/stream.html?src=<STREAM_NAME>

PORT=8080
MOCK_DATA=false
```
Start or restart the container:
```bash
docker compose up -d --build
```
(If you don't run `go2rtc`, set `CAMERA_MODE=rtsp` and optionally `BAMBU_RTSP_URL=rtspx://bblp:<CODE>@<IP>:322/streaming/live/1` to use the built-in `ffmpeg` fallback. Note: `ffmpeg` is installed in the image only for this optional fallback—when using `go2rtc`, it never runs.)
Bambu P2S Firmware & LAN-MQTT Prerequisites (Important)
Connection parameters: TCP port `8883` (MQTT over TLS), username `bblp`, password = LAN Access Code, subscribe `device/<SERIAL>/report`, publish `pushall` to `device/<SERIAL>/request`.
Cloud / Bambu Handy compatibility: Read-only LAN MQTT telemetry does not require enabling LAN-Only Mode or Developer Mode. Leave LAN Only: OFF so Bambu Cloud and Bambu Handy keep working normally.
Camera Liveview caveat: Enabling LAN Only Liveview on the P2S turns on local RTSPS port `322` (used by `go2rtc` or the `ffmpeg` fallback) without turning on full LAN-Only mode.
Network security: Keep ports `8883`, `322`, and `1984` strictly on your local LAN (never port-forward them to the internet), and keep `.env` readable only by your user (`chmod 600 .env`).
API Endpoints
Endpoint	Method	Description
`/`	`GET`	Responsive dark/light dashboard UI
`/api/stream`	`GET`	Server-Sent Events (SSE) stream of normalized telemetry
`/api/status`	`GET`	Latest normalized telemetry snapshot JSON (includes `camera`)
`/api/camera/status`	`GET`	Camera config/status (`mode`: `go2rtc`/`rtsp`/`mock`/`disabled`, `embed_url`, masked source)
`/api/camera/stream`	`GET`	MJPEG stream (`rtsp` and `mock` modes only)
`/api/raw`	`GET`	Deep-merged raw MQTT JSON state (for debugging)
`/api/pushall`	`POST`	Sends a rate-limited `pushall` request (15s cooldown)
`/api/health`	`GET`	Container healthcheck endpoint


## Features

- **FastAPI + `paho-mqtt` v2 + Server-Sent Events (SSE)** backend with automatic reconnect, polling fallback, and recursive `print` delta merging.
- **Sends `pushall` on connect** to hydrate the full printer state immediately (plus a manual **Sync** button with a 15-second cooldown to avoid stressing the printer).
- **Live Camera Card** supporting three modes:
  - **`go2rtc` (recommended, zero `ffmpeg` CPU):** Embeds your `go2rtc` player (`http://<GO2RTC_HOST>:1984/stream.html?src=<STREAM_NAME>`) directly in a responsive 16:9 `<iframe>` for native low-latency WebRTC/MSE playback. (`http://<GO2RTC_HOST>:1984/api/frame.jpeg?src=<STREAM_NAME>`) to avoid CORS issues. If you use `go2rtc`, `ffmpeg` never runs!
  - **`rtsp` (optional fallback):** Transcodes `rtspx://` or `rtsps://` (port `322`) to low-latency MJPEG via a lazy-started single-upstream `ffmpeg` worker with idle auto-shutdown (`CAMERA_IDLE_SECONDS`, default `15s`).
  - **`mock` (`MOCK_DATA=true`):** Streams 4 synthetic 16:9 demo JPEG frames with zero hardware required.
  - UI includes status pill, **Pause/Resume** (unloads the `<iframe>` or MJPEG stream and pauses when the tab is hidden), **Snapshot**, and **Fullscreen** controls. Credentials in URLs or error text are always masked.
- **Live P2S telemetry UI** (dark/light theme toggle persisted in `localStorage`):
  - Print state, job name/file, progress %, layer `X / Y`, remaining time, local ETA, and speed profile (`Silent` / `Standard` / `Sport` / `Ludicrous`).
  - Nozzle actual/target, heatbed actual/target, and chamber temperature (when reported).
  - Part cooling, auxiliary, and chamber fan percentages (converted from Bambu's `0–15` scale) plus Wi-Fi signal strength.
  - **AMS / AMS HT** unit temperature, humidity (`% RH` from `humidity_raw` alongside Bambu's `1–5` dryness level), active drying status/countdown, filament color swatches, active spool detection (`state == 27` on P2S), and external spool (`vt_tray`).
  - Active **HMS / print error codes** formatted as `HMS_XXXX_XXXX_XXXX_XXXX`.
  - Collapsible **Raw MQTT JSON / Debug Viewer** with auto-refresh and copy button.

<img width="1074" height="951" alt="p2sdash-top" src="https://github.com/user-attachments/assets/16529055-f6e8-419a-9865-3221cd9293bd" />
<img width="1058" height="902" alt="p2sdash-bottom" src="https://github.com/user-attachments/assets/624ca2cc-4c29-44d5-a628-38c5a1b6c11f" />


## Quick Start

### 1. Preview with Mock Data (Optional)

```bash
cp .env.example .env
# Edit .env and set MOCK_DATA=true
docker compose up -d --build
```

Open `http://localhost:8080` (or `http://<docker-host-ip>:8080`).

### 2. Connect to Your Bambu Lab P2S + go2rtc

```env
BAMBU_IP=192.168.1.50
BAMBU_SERIAL=YOUR_PRINTER_SERIAL
BAMBU_ACCESS_CODE=YOUR_8_CHAR_CODE

CAMERA_ENABLED=true
CAMERA_MODE=go2rtc
CAMERA_EMBED_URL=http://<GO2RTC_HOST>:1984/stream.html?src=<STREAM_NAME>

PORT=8080
MOCK_DATA=false
```

Start or restart the container:

```bash
docker compose up -d --build
```

*(If you don't run `go2rtc`, set `CAMERA_MODE=rtsp` and optionally `BAMBU_RTSP_URL=rtspx://bblp:<CODE>@<IP>:322/streaming/live/1` to use the built-in `ffmpeg` fallback. Note: `ffmpeg` is installed in the image only for this optional fallback—when using `go2rtc`, it never runs.)*

## Bambu P2S Firmware & LAN-MQTT Prerequisites (Important)

- **Connection parameters:** TCP port `8883` (MQTT over TLS), username `bblp`, password = LAN Access Code, subscribe `device/<SERIAL>/report`, publish `pushall` to `device/<SERIAL>/request`.
- **Cloud / Bambu Handy compatibility:** **Read-only LAN MQTT telemetry does *not* require enabling LAN-Only Mode or Developer Mode.** Leave **LAN Only: OFF** so Bambu Cloud and Bambu Handy keep working normally.
- **Camera Liveview caveat:** Enabling **LAN Only Liveview** on the P2S turns on local RTSPS port `322` (used by `go2rtc` or the `ffmpeg` fallback) without turning on full LAN-Only mode.
- **Network security:** Keep ports `8883`, `322`, and `1984` strictly on your local LAN (never port-forward them to the internet), and keep `.env` readable only by your user (`chmod 600 .env`).

## API Endpoints

| Endpoint | Method | Description |
| --- | --- | --- |
| `/` | `GET` | Responsive dark/light dashboard UI |
| `/api/stream` | `GET` | Server-Sent Events (SSE) stream of normalized telemetry |
| `/api/status` | `GET` | Latest normalized telemetry snapshot JSON (includes `camera`) |
| `/api/camera/status` | `GET` | Camera config/status (`mode`: `go2rtc`/`rtsp`/`mock`/`disabled`, `embed_url`, masked source) |
| `/api/camera/stream` | `GET` | MJPEG stream (`rtsp` and `mock` modes only) |
| `/api/raw` | `GET` | Deep-merged raw MQTT JSON state (for debugging) |
| `/api/pushall` | `POST` | Sends a rate-limited `pushall` request (15s cooldown) |
| `/api/health` | `GET` | Container healthcheck endpoint |
