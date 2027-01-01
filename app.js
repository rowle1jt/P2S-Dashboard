(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  // Theme initialization
  const savedTheme = localStorage.getItem("bambu-theme");
  const initialTheme = savedTheme || (window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark");
  applyTheme(initialTheme);

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("bambu-theme", theme);
    const sun = $("theme-icon-sun");
    const moon = $("theme-icon-moon");
    if (sun && moon) {
      sun.hidden = theme !== "dark";
      moon.hidden = theme === "dark";
    }
  }

  $("theme-toggle").addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme") || "dark";
    applyTheme(cur === "dark" ? "light" : "dark");
  });

  function formatMinutes(minutes) {
    if (minutes === null || minutes === undefined) return "—";
    if (minutes <= 0) return "0m";
    if (minutes < 60) return `${minutes}m`;
    const h = Math.floor(minutes / 60);
    const m = minutes % 60;
    return m > 0 ? `${h}h ${m}m` : `${h}h`;
  }

  function formatEta(etaIso) {
    if (!etaIso) return "—";
    const dt = new Date(etaIso);
    if (Number.isNaN(dt.getTime())) return "—";
    return dt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  const HERO_RING_CIRC = 2 * Math.PI * 48; // 301.59
  const LAYER_RING_CIRC = 2 * Math.PI * 31; // 194.78
  const ARC_LEN = (2 * Math.PI * 46) * (240 / 360); // 192.68

  function setRingOffset(id, fraction, totalLen) {
    const el = $(id);
    if (!el) return;
    const clamped = Math.max(0, Math.min(1, Number(fraction) || 0));
    el.style.strokeDashoffset = (totalLen * (1 - clamped)).toFixed(2);
  }

  function tempArcFraction(pair, safeMax) {
    if (!pair || pair.actual == null) return 0;
    if (pair.target && pair.target > 0) {
      return Math.max(0, Math.min(1, pair.actual / pair.target));
    }
    return Math.max(0, Math.min(1, pair.actual / safeMax));
  }

  function formatTempVal(pair) {
    if (!pair || pair.actual == null) return "—";
    return `${Number(pair.actual).toFixed(0)}°C`;
  }

  function formatTempTarget(pair, fallbackLabel) {
    if (!pair || pair.target == null || pair.target <= 0) return fallbackLabel;
    return `target ${Number(pair.target).toFixed(0)}°C`;
  }

  function findActiveFilament(ams) {
    for (const unit of ams?.units || []) {
      for (const slot of unit.slots || []) {
        if (slot.in_use) return slot;
      }
    }
    if (ams?.external_spool?.in_use) return ams.external_spool;
    return null;
  }

  function updateWifiBars(dbm) {
    const bars = $("wifi-bars")?.querySelectorAll("i") || [];
    let level = 0;
    if (dbm != null) {
      if (dbm >= -55) level = 4;
      else if (dbm >= -65) level = 3;
      else if (dbm >= -75) level = 2;
      else level = 1;
    }
    bars.forEach((bar, idx) => {
      bar.classList.toggle("on", idx < level);
    });
  }

  function stateClass(state) {
    const s = (state || "").toUpperCase();
    if (s === "RUNNING") return "running";
    if (s === "PREPARE") return "prepare";
    if (s === "PAUSE") return "pause";
    if (s === "FAILED") return "failed";
    if (s === "FINISH") return "finish";
    return "idle";
  }

  // Camera state & controls (supports go2rtc iframe, RTSPS MJPEG, and mock)
  let cameraEnabled = false;
  let cameraMode = "disabled";
  let cameraEmbedUrl = null;
  let cameraPaused = false;
  let cameraStreamActive = false;

  function setCameraStreamOn(active) {
    const iframe = $("camera-iframe");
    const img = $("camera-img");
    const overlay = $("camera-overlay");

    if (active && cameraEnabled && !cameraPaused && !document.hidden) {
      if (cameraMode === "go2rtc" && cameraEmbedUrl) {
        if (img.getAttribute("src")) img.removeAttribute("src");
        img.hidden = true;
        if (!cameraStreamActive || iframe.getAttribute("src") !== cameraEmbedUrl) {
          iframe.src = cameraEmbedUrl;
          cameraStreamActive = true;
        }
        iframe.hidden = false;
        overlay.hidden = true;
        return;
      }
      if (iframe.getAttribute("src")) iframe.removeAttribute("src");
      iframe.hidden = true;
      if (!cameraStreamActive) {
        img.src = `/api/camera/stream?t=${Date.now()}`;
        cameraStreamActive = true;
      }
      img.hidden = false;
      overlay.hidden = true;
      return;
    }

    if (iframe && iframe.getAttribute("src")) iframe.removeAttribute("src");
    if (iframe) iframe.hidden = true;
    if (img && img.getAttribute("src")) img.removeAttribute("src");
    if (img) img.hidden = true;
    cameraStreamActive = false;
    overlay.hidden = false;
  }

  function renderCameraStatus(cam) {
    const chip = $("camera-status-chip");
    const msg = $("camera-message");
    const meta = $("camera-meta");
    const toggleBtn = $("camera-toggle-btn");
    const fsBtn = $("camera-fullscreen-btn");

    if (!cam) return;
    cameraMode = cam.mode || "disabled";
    cameraEmbedUrl = cam.embed_url || null;
    cameraEnabled = Boolean(cam.enabled && cam.configured);

    toggleBtn.disabled = !cameraEnabled;
    fsBtn.disabled = !cameraEnabled;

    if (!cam.enabled || cameraMode === "disabled") {
      chip.textContent = "Disabled";
      chip.className = "card-chip";
      msg.innerHTML = 'Camera disabled. Set <code>CAMERA_ENABLED=true</code> with <code>CAMERA_EMBED_URL</code> (go2rtc) or <code>BAMBU_RTSP_URL</code> (RTSPS) in <code>.env</code>.';
      meta.hidden = true;
      setCameraStreamOn(false);
      return;
    }

    if (cameraPaused) {
      chip.textContent = "Paused";
      chip.className = "card-chip warn";
      toggleBtn.textContent = "Resume";
      msg.textContent = "Stream paused to save LAN/CPU bandwidth. Click Resume to reconnect.";
      setCameraStreamOn(false);
      return;
    }

    toggleBtn.textContent = "Pause";

    if (cameraMode === "go2rtc") {
      if (cam.status === "error" || !cameraEmbedUrl) {
        chip.textContent = "Error";
        chip.className = "card-chip alert";
        msg.textContent = cam.last_error || "go2rtc embed URL missing or invalid.";
        meta.hidden = true;
        setCameraStreamOn(false);
      } else {
        chip.textContent = "go2rtc";
        chip.className = "card-chip ok";
        meta.textContent = `Mode: go2rtc iframe · ${cam.source_masked || ""}`;
        meta.hidden = false;
        setCameraStreamOn(true);
      }
      return;
    }

    if (cam.status === "mock") {
      chip.textContent = "Demo";
      chip.className = "card-chip demo";
      meta.textContent = `Source: ${cam.source_masked || "mock://demo-frames"} · ${cam.width}px`;
      meta.hidden = false;
      setCameraStreamOn(true);
    } else if (cam.status === "live") {
      chip.textContent = "Live";
      chip.className = "card-chip ok";
      meta.textContent = `Source: ${cam.source_masked || "rtsps://***"} · ${cam.fps} fps · ${cam.viewer_count || 0} viewer${cam.viewer_count === 1 ? "" : "s"}`;
      meta.hidden = false;
      setCameraStreamOn(true);
    } else if (cam.status === "connecting" || cam.status === "idle") {
      chip.textContent = cam.status === "connecting" ? "Connecting" : "Ready";
      chip.className = "card-chip warn";
      meta.textContent = cam.source_masked ? `Source: ${cam.source_masked}` : "";
      meta.hidden = !cam.source_masked;
      setCameraStreamOn(true);
    } else {
      chip.textContent = "Error";
      chip.className = "card-chip alert";
      msg.textContent = cam.last_error || "Camera stream unavailable. Check CAMERA_ENABLED, CAMERA_EMBED_URL / BAMBU_RTSP_URL, and LAN Only Liveview on the P2S.";
      meta.textContent = cam.source_masked ? `Source: ${cam.source_masked}` : "";
      meta.hidden = !cam.source_masked;
      setCameraStreamOn(false);
    }
  }

  $("camera-toggle-btn").addEventListener("click", () => {
    cameraPaused = !cameraPaused;
    $("camera-toggle-btn").textContent = cameraPaused ? "Resume" : "Pause";
    const chip = $("camera-status-chip");
    if (cameraPaused) {
      chip.textContent = "Paused";
      chip.className = "card-chip warn";
      $("camera-message").textContent = "Stream paused to save LAN/CPU bandwidth. Click Resume to reconnect.";
      setCameraStreamOn(false);
    } else {
      setCameraStreamOn(true);
    }
  });

  $("camera-fullscreen-btn").addEventListener("click", () => {
    const vp = $("camera-viewport");
    if (!vp) return;
    if (document.fullscreenElement) {
      document.exitFullscreen().catch(() => {});
    } else if (vp.requestFullscreen) {
      vp.requestFullscreen().catch(() => {});
    }
  });

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      setCameraStreamOn(false);
    } else if (cameraEnabled && !cameraPaused) {
      setCameraStreamOn(true);
    }
  });

  // Live MQTT Heartbeat tracking
  let lastHeartbeatAt = 0;
  let lastHeartbeatConnected = false;

  function updateHeartbeatUI(pulse = false) {
    const pill = $("enc-heartbeat");
    const dot = $("enc-heartbeat-dot");
    const text = $("enc-heartbeat-text");
    if (!pill || !dot || !text) return;

    if (!lastHeartbeatConnected || lastHeartbeatAt === 0) {
      pill.className = "enc-pill hb-pill offline";
      text.textContent = "Offline";
      return;
    }

    const ageSec = Math.max(0, Math.floor((Date.now() - lastHeartbeatAt) / 1000));
    if (ageSec > 10) {
      pill.className = "enc-pill hb-pill stale";
      text.textContent = `Stale · ${ageSec}s`;
    } else {
      pill.className = "enc-pill hb-pill live";
      text.textContent = ageSec < 2 ? "Live" : `${ageSec}s ago`;
    }

    if (pulse && ageSec <= 10) {
      dot.classList.remove("pulse");
      void dot.offsetWidth;
      dot.classList.add("pulse");
    }
  }

  setInterval(() => updateHeartbeatUI(false), 1000);

  function setEncPill(id, text, cls) {
    const el = $(id);
    if (!el) return;
    el.textContent = text;
    el.className = "enc-pill" + (cls ? ` ${cls}` : "");
  }

  function renderEnclosure(data) {
    const stageInfo = data.print?.stage_info || {};
    const stageCode = stageInfo.code;
    const stageLabel = stageInfo.label;

    const codeChip = $("enc-stage-code");
    if (codeChip) {
      codeChip.textContent = stageCode != null ? `stg_cur: ${stageCode}` : "stg_cur: —";
    }

    if (stageLabel) {
      let stageCls = "cool";
      if (stageCode === 0) stageCls = "ok";
      else if (stageCode === -1 || stageCode === 255) stageCls = "off";
      else if ([5, 6, 16, 23, 26, 30].includes(stageCode)) stageCls = "warn";
      else if ([17, 20, 21, 27, 28, 32, 33, 34, 35].includes(stageCode)) stageCls = "alert";
      setEncPill("enc-stage", stageLabel, stageCls);
    } else {
      setEncPill("enc-stage", "—", "");
    }

    const enc = data.enclosure || {};
    const lights = enc.lights || {};

    const cLight = lights.chamber_light;
    if (cLight) {
      const cap = cLight.charAt(0).toUpperCase() + cLight.slice(1);
      const cls = cLight === "on" ? "on" : cLight === "off" ? "off" : "warn";
      setEncPill("enc-chamber-light", cap, cls);
    } else {
      setEncPill("enc-chamber-light", "—", "");
    }



    const airduct = enc.airduct || {};
    if (airduct.label) {
      const cls = airduct.mode_id === 0 ? "cool" : airduct.mode_id === 1 ? "heat" : "";
      setEncPill("enc-airduct", airduct.label, cls);
    } else {
      setEncPill("enc-airduct", "—", "");
    }

    if (enc.sdcard === true) {
      setEncPill("enc-sdcard", "Inserted", "ok");
    } else if (enc.sdcard === false) {
      setEncPill("enc-sdcard", "Missing", "warn");
    } else {
      setEncPill("enc-sdcard", "—", "");
    }

    if (enc.door === "Open") {
      setEncPill("enc-door", "Open", "warn");
    } else if (enc.door === "Closed") {
      setEncPill("enc-door", "Closed", "ok");
    } else {
      setEncPill("enc-door", "—", "");
    }
  }

  function renderHms(hms) {
    const chip = $("hms-count");
    const list = $("hms-list");
    const items = Array.isArray(hms) ? hms : [];
    list.innerHTML = "";
    if (items.length === 0) {
      chip.textContent = "0 Active";
      chip.className = "card-chip ok";
      const ok = document.createElement("div");
      ok.className = "hms-ok";
      ok.textContent = "No active HMS alerts or print error codes reported.";
      list.appendChild(ok);
      return;
    }
    chip.textContent = `${items.length} Active`;
    chip.className = "card-chip alert";
    for (const item of items) {
      const row = document.createElement("div");
      row.className = "hms-item";
      const code = document.createElement("span");
      code.textContent = item.formatted || String(item.code ?? "Unknown");
      const badge = document.createElement("span");
      badge.className = "hms-type";
      badge.textContent = item.type || "hms";
      row.appendChild(code);
      row.appendChild(badge);
      list.appendChild(row);
    }
  }

  function renderAms(ams) {
    const root = $("ams-container");
    const summary = $("ams-summary");
    root.innerHTML = "";

    const units = ams?.units || [];
    const ext = ams?.external_spool || null;
    if (units.length === 0 && !ext) {
      summary.textContent = "Not reported";
      const p = document.createElement("p");
      p.className = "muted";
      p.textContent = "No AMS or spool telemetry reported yet.";
      root.appendChild(p);
      return;
    }

    const parts = [];
    if (units.length > 0) parts.push(`${units.length} AMS unit${units.length > 1 ? "s" : ""}`);
    if (ext) parts.push("Ext spool");
    summary.textContent = parts.join(" · ");

    for (const unit of units) {
      const box = document.createElement("div");
      box.className = "ams-unit" + (unit.drying?.active ? " drying" : "");

      const head = document.createElement("div");
      head.className = "ams-unit-head";
      const title = document.createElement("h4");
      title.textContent = unit.name || `AMS ${unit.id}`;
      const env = document.createElement("span");
      env.className = "ams-env";
      const envBits = [];
      if (unit.temperature_c != null) envBits.push(`${Number(unit.temperature_c).toFixed(1)}°C`);
      if (unit.humidity_raw_pct != null) {
        let h = `${unit.humidity_raw_pct}% RH`;
        if (unit.humidity_level != null) h += ` · Lvl ${unit.humidity_level}`;
        envBits.push(h);
      } else if (unit.humidity_level != null) {
        envBits.push(`Dryness Lvl ${unit.humidity_level}`);
      }
      env.textContent = envBits.join(" · ") || "—";
      head.appendChild(title);
      head.appendChild(env);
      box.appendChild(head);

      if (unit.drying?.active) {
        const dryDiv = document.createElement("div");
        dryDiv.className = "drying-pill";
        const fil = unit.drying.filament || "Filament";
        const tgt = unit.drying.target_temp_c != null ? `${unit.drying.target_temp_c}°C` : "—";
        const rem = formatMinutes(unit.drying.remaining_minutes);
        dryDiv.textContent = `Drying ${fil} · target ${tgt} · ${rem} left`;
        box.appendChild(dryDiv);
      }

      const trays = document.createElement("div");
      trays.className = "tray-list";
      for (const slot of unit.slots || []) {
        const row = document.createElement("div");
        row.className = "tray-row" + (slot.in_use ? " active" : "");

        const sw = document.createElement("span");
        sw.className = "swatch";
        if (slot.color) sw.style.background = slot.color;

        const nameWrap = document.createElement("span");
        nameWrap.className = "tray-name";
        const label = document.createElement("span");
        label.textContent = slot.sub_brand || slot.type || "Empty";
        nameWrap.appendChild(label);
        if (slot.in_use) {
          const activeTag = document.createElement("span");
          activeTag.className = "active-tag";
          activeTag.textContent = "In use";
          nameWrap.appendChild(activeTag);
        }

        const rem = document.createElement("span");
        rem.className = "tray-rem";
        rem.textContent = slot.remaining_percent != null ? `${slot.remaining_percent}%` : "";

        row.appendChild(sw);
        row.appendChild(nameWrap);
        row.appendChild(rem);
        trays.appendChild(row);
      }
      box.appendChild(trays);
      root.appendChild(box);
    }

    if (ext) {
      const box = document.createElement("div");
      box.className = "ams-unit";
      const head = document.createElement("div");
      head.className = "ams-unit-head";
      const title = document.createElement("h4");
      title.textContent = "External Spool";
      const env = document.createElement("span");
      env.className = "ams-env";
      env.textContent = "vt_tray";
      head.appendChild(title);
      head.appendChild(env);
      box.appendChild(head);

      const row = document.createElement("div");
      row.className = "tray-row" + (ext.in_use ? " active" : "");
      const sw = document.createElement("span");
      sw.className = "swatch";
      if (ext.color) sw.style.background = ext.color;
      const nameWrap = document.createElement("span");
      nameWrap.className = "tray-name";
      const label = document.createElement("span");
      label.textContent = ext.sub_brand || ext.type || "Loaded";
      nameWrap.appendChild(label);
      if (ext.in_use) {
        const tag = document.createElement("span");
        tag.className = "active-tag";
        tag.textContent = "In use";
        nameWrap.appendChild(tag);
      }
      const rem = document.createElement("span");
      rem.className = "tray-rem";
      rem.textContent = ext.remaining_percent != null ? `${ext.remaining_percent}%` : "";
      row.appendChild(sw);
      row.appendChild(nameWrap);
      row.appendChild(rem);
      box.appendChild(row);
      root.appendChild(box);
    }
  }

  let debugOpen = false;
  let lastRawRefresh = 0;

  function renderSnapshot(data) {
    if (!data) return;

    const pill = $("conn-badge");
    const connText = $("conn-text");
    const modeBadge = $("mode-badge");
    if (data.mode === "mock") {
      pill.className = "status-pill demo";
      connText.textContent = "Demo Live";
      modeBadge.hidden = false;
    } else if (data.connected) {
      pill.className = "status-pill live";
      connText.textContent = "Connected";
      modeBadge.hidden = true;
    } else {
      pill.className = "status-pill offline";
      connText.textContent = "Offline";
      modeBadge.hidden = true;
    }

    $("printer-serial").textContent = data.printer_serial || "—";

    const errBanner = $("error-banner");
    if (data.last_error) {
      errBanner.hidden = false;
      $("error-banner-text").textContent = data.last_error;
    } else {
      errBanner.hidden = true;
    }

    const p = data.print || {};
    const state = p.state || "IDLE";
    const stateBadge = $("print-state-badge");
    stateBadge.textContent = state;
    stateBadge.className = `state-badge ${stateClass(state)}`;

    $("job-name").textContent = p.job_name || (data.connected ? "No active print job" : "Waiting for printer…");
    $("job-file").textContent = p.file || "—";

    const pct = p.progress_pct;
    $("progress-pct").textContent = pct != null ? `${pct}%` : "—";
    setRingOffset("progress-ring", pct != null ? pct / 100 : 0, HERO_RING_CIRC);
    $("progress-track").setAttribute("aria-valuenow", String(pct ?? 0));

    const activeFil = findActiveFilament(data.ams);
    const filPill = $("hero-filament");
    if (activeFil && (activeFil.sub_brand || activeFil.type)) {
      filPill.hidden = false;
      $("hero-filament-label").textContent = activeFil.sub_brand || activeFil.type;
      $("hero-filament-swatch").style.background = activeFil.color || "#64748b";
    } else {
      filPill.hidden = true;
    }

    if (p.layer != null && p.total_layers != null && p.total_layers > 0) {
      $("layers").textContent = `${p.layer} / ${p.total_layers}`;
      const layerFrac = p.layer / p.total_layers;
      setRingOffset("layer-ring", layerFrac, LAYER_RING_CIRC);
      $("layer-ring-pct").textContent = `${Math.round(Math.min(100, Math.max(0, layerFrac * 100)))}%`;
    } else {
      $("layers").textContent = "—";
      setRingOffset("layer-ring", 0, LAYER_RING_CIRC);
      $("layer-ring-pct").textContent = "—";
    }

    $("remaining").textContent = formatMinutes(p.remaining_minutes);
    $("eta").textContent = formatEta(p.eta_iso);

    const sp = data.speed || {};
    if (sp.label && sp.percent != null) {
      $("speed").textContent = `${sp.label} · ${sp.percent}%`;
    } else if (sp.percent != null) {
      $("speed").textContent = `${sp.percent}%`;
    } else {
      $("speed").textContent = "—";
    }

    const temps = data.temperatures || {};
    $("nozzle-temp").textContent = formatTempVal(temps.nozzle);
    $("nozzle-target").textContent = formatTempTarget(temps.nozzle, "max 300°C");
    setRingOffset("nozzle-arc", tempArcFraction(temps.nozzle, 300), ARC_LEN);

    $("bed-temp").textContent = formatTempVal(temps.bed);
    $("bed-target").textContent = formatTempTarget(temps.bed, "max 110°C");
    setRingOffset("bed-arc", tempArcFraction(temps.bed, 110), ARC_LEN);

    $("chamber-temp").textContent = formatTempVal(temps.chamber);
    $("chamber-target").textContent = formatTempTarget(temps.chamber, "max 65°C");
    setRingOffset("chamber-arc", tempArcFraction(temps.chamber, 65), ARC_LEN);

    const dia = data.toolhead?.nozzle_diameter;
    $("nozzle-dia").textContent = dia ? `${dia} mm nozzle` : "Nozzle";

    const fans = data.fans || {};
    $("fan-part").textContent = fans.part_cooling_pct != null ? `${fans.part_cooling_pct}%` : "—";
    setRingOffset("fan-part-arc", fans.part_cooling_pct != null ? fans.part_cooling_pct / 100 : 0, ARC_LEN);

    $("fan-aux").textContent = fans.aux_pct != null ? `${fans.aux_pct}%` : "—";
    setRingOffset("fan-aux-arc", fans.aux_pct != null ? fans.aux_pct / 100 : 0, ARC_LEN);

    $("fan-chamber").textContent = fans.chamber_pct != null ? `${fans.chamber_pct}%` : "—";
    setRingOffset("fan-chamber-arc", fans.chamber_pct != null ? fans.chamber_pct / 100 : 0, ARC_LEN);

    const net = data.network || {};
    $("wifi-signal").textContent = net.wifi_signal || "—";
    updateWifiBars(net.wifi_dbm);

    if (data.camera) renderCameraStatus(data.camera);
    renderHms(data.hms);
    renderAms(data.ams);
    lastHeartbeatConnected = Boolean(data.connected || data.mode === "mock");
    if (lastHeartbeatConnected) {
      lastHeartbeatAt = Date.now();
    }
    updateHeartbeatUI(lastHeartbeatConnected);
    renderEnclosure(data);

    if (data.last_update) {
      const dt = new Date(data.last_update);
      $("last-updated").textContent = `Last update: ${dt.toLocaleTimeString()}`;
    } else {
      $("last-updated").textContent = "Last update: —";
    }

    if (debugOpen && $("debug-auto").checked && Date.now() - lastRawRefresh > 2000) {
      fetchRawJson();
    }
  }

  async function fetchRawJson() {
    try {
      const res = await fetch("/api/raw", { cache: "no-store" });
      if (!res.ok) return;
      const json = await res.json();
      $("raw-json").textContent = JSON.stringify(json, null, 2);
      lastRawRefresh = Date.now();
    } catch (_err) {
      // ignore transient network errors
    }
  }

  $("debug-toggle").addEventListener("click", () => {
    debugOpen = !debugOpen;
    $("debug-toggle").setAttribute("aria-expanded", String(debugOpen));
    $("debug-panel").hidden = !debugOpen;
    $("debug-controls").hidden = !debugOpen;
    $("debug-chevron").classList.toggle("open", debugOpen);
    if (debugOpen) fetchRawJson();
  });

  $("debug-refresh").addEventListener("click", fetchRawJson);

  $("debug-copy").addEventListener("click", async () => {
    const text = $("raw-json").textContent || "{}";
    const btn = $("debug-copy");
    try {
      await navigator.clipboard.writeText(text);
      btn.textContent = "Copied!";
      setTimeout(() => { btn.textContent = "Copy JSON"; }, 1400);
    } catch (_err) {
      btn.textContent = "Copy failed";
      setTimeout(() => { btn.textContent = "Copy JSON"; }, 1400);
    }
  });

  $("pushall-btn").addEventListener("click", async () => {
    const btn = $("pushall-btn");
    btn.disabled = true;
    try {
      await fetch("/api/pushall", { method: "POST" });
    } catch (_err) {
      // ignore
    } finally {
      setTimeout(() => { btn.disabled = false; }, 1000);
    }
  });

  // Live SSE stream with automatic polling fallback
  let pollTimer = null;

  async function pollOnce() {
    try {
      const res = await fetch("/api/status", { cache: "no-store" });
      if (res.ok) renderSnapshot(await res.json());
    } catch (_err) {
      // wait for next retry
    }
  }

  function startStream() {
    if (!window.EventSource) {
      $("transport-status").textContent = "Stream: polling (5s)";
      pollOnce();
      pollTimer = setInterval(pollOnce, 5000);
      return;
    }

    const es = new EventSource("/api/stream");
    es.onopen = () => {
      $("transport-status").textContent = "Stream: SSE live";
      if (pollTimer) {
        clearInterval(pollTimer);
        pollTimer = null;
      }
    };
    es.onmessage = (event) => {
      try {
        renderSnapshot(JSON.parse(event.data));
      } catch (_err) {
        // ignore malformed frame
      }
    };
    es.onerror = () => {
      $("transport-status").textContent = "Stream: reconnecting (polling)";
      if (!pollTimer) {
        pollTimer = setInterval(pollOnce, 5000);
      }
    };
  }

  startStream();
})();
