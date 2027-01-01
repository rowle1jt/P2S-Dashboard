"""Telemetry parser and normalizer for Bambu Lab P2S MQTT reports."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any


def deep_merge(target: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge partial MQTT delta dicts into target state in place."""
    for key, value in update.items():
        if key in target and isinstance(target[key], dict) and isinstance(value, dict):
            deep_merge(target[key], value)
        else:
            target[key] = value
    return target


def first_value(data: dict[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        value = data.get(key)
        if value is not None:
            return value
    return default


def safe_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def safe_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def fan_percent(value: Any) -> int | None:
    """Convert Bambu 0-15 fan speed step scale into 0-100%."""
    num = safe_float(value)
    if num is None:
        return None
    if num > 15:
        return max(0, min(100, round(num)))
    return max(0, min(100, round((num / 15.0) * 100.0)))


def normalize_hex_color(value: Any) -> str | None:
    if not value:
        return None
    cleaned = str(value).strip().lstrip("#")
    if len(cleaned) < 6:
        return None
    hex_part = cleaned[:6].upper()
    if not all(ch in "0123456789ABCDEF" for ch in hex_part):
        return None
    return f"#{hex_part}"


def format_hms_code(attr: Any, code: Any) -> str:
    """Format Bambu HMS integer attr/code pair into HMS_XXXX_XXXX_XXXX_XXXX."""
    a = safe_int(attr)
    c = safe_int(code)
    if a is None or c is None:
        return f"HMS_{attr}_{code}"
    return (
        f"HMS_{(a >> 16) & 0xFFFF:04X}_{a & 0xFFFF:04X}_"
        f"{(c >> 16) & 0xFFFF:04X}_{c & 0xFFFF:04X}"
    )


def parse_hms(print_data: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    raw_hms = print_data.get("hms")
    if isinstance(raw_hms, list):
        for entry in raw_hms:
            if not isinstance(entry, dict):
                continue
            attr = entry.get("attr")
            code = entry.get("code")
            if attr is None and code is None:
                continue
            items.append(
                {
                    "formatted": format_hms_code(attr, code),
                    "attr": attr,
                    "code": code,
                    "type": "hms",
                }
            )
    print_error = safe_int(print_data.get("print_error"))
    if print_error and print_error != 0:
        items.append(
            {
                "formatted": f"PRINT_ERR_{print_error:08X}",
                "attr": None,
                "code": print_error,
                "type": "print_error",
            }
        )
    mc_err = safe_int(print_data.get("mc_print_error_code"))
    if mc_err and mc_err != 0:
        items.append(
            {
                "formatted": f"MC_ERR_{mc_err:08X}",
                "attr": None,
                "code": mc_err,
                "type": "mc_error",
            }
        )
    return items


STAGE_LABELS: dict[int, str] = {
    -1: "Idle",
    255: "Idle",
    0: "Printing",
    1: "Auto Bed Leveling",
    2: "Heatbed Preheating",
    3: "Vibration Compensation",
    4: "Changing Filament",
    5: "M400 Pause",
    6: "Filament Runout Pause",
    7: "Heating Hotend",
    8: "Calibrating Extrusion",
    9: "Scanning Bed Surface",
    10: "Inspecting First Layer",
    11: "Identifying Build Plate Type",
    12: "Calibrating Micro Lidar",
    13: "Homing Toolhead",
    14: "Cleaning Nozzle Tip",
    15: "Checking Extruder Temp",
    16: "User Paused",
    17: "Front Cover Falling",
    18: "Calibrating Micro Lidar",
    19: "Calibrating Extrusion Flow",
    20: "Nozzle Temp Malfunction",
    21: "Heatbed Temp Malfunction",
    22: "Filament Unloading",
    23: "Skip Step Pause",
    24: "Filament Loading",
    25: "Motor Noise Calibration",
    26: "AMS Lost Pause",
    27: "Heatbreak Fan Low Speed",
    28: "Chamber Temp Control Error",
    29: "Cooling Chamber",
    30: "G-code Pause",
    31: "Motor Noise Showoff",
    32: "Nozzle Filament Covered",
    33: "Cutter Error",
    34: "First Layer Error",
    35: "Nozzle Clog",
    36: "Check Absolute Accuracy",
    37: "Absolute Accuracy Calibration",
    38: "Cali Offset",
    39: "Nozzle Offset Calibration",
}

AIRDUCT_MODES: dict[int, str] = {
    0: "Cooling",
    1: "Heating",
}


def parse_stage(print_data: dict[str, Any]) -> dict[str, Any]:
    """Map Bambu numeric stg_cur code to a readable stage label."""
    raw = print_data.get("stg_cur")
    code = safe_int(raw)
    if code is None:
        return {"code": None, "label": None}
    label = STAGE_LABELS.get(code, f"Stage {code}")
    return {"code": code, "label": label}


def parse_lights(print_data: dict[str, Any]) -> dict[str, str | None]:
    """Parse chamber_light / work_light mode from lights_report."""
    result: dict[str, str | None] = {"chamber_light": None, "work_light": None}
    report = print_data.get("lights_report")
    if isinstance(report, list):
        for entry in report:
            if not isinstance(entry, dict):
                continue
            node = str(entry.get("node") or "").strip().lower()
            mode = str(entry.get("mode") or "").strip().lower()
            if not mode:
                continue
            if node in ("chamber_light", "chamber"):
                result["chamber_light"] = mode
            elif node in ("work_light", "work"):
                result["work_light"] = mode
    return result


def parse_airduct(print_data: dict[str, Any]) -> dict[str, Any]:
    """Parse P2S airduct airflow mode from device.airduct.modeCur or fallbacks."""
    mode_val: Any = None
    device = print_data.get("device")
    if isinstance(device, dict):
        airduct = device.get("airduct")
        if isinstance(airduct, dict):
            mode_val = airduct.get("modeCur")
    if mode_val is None:
        airduct_top = print_data.get("airduct")
        if isinstance(airduct_top, dict):
            mode_val = airduct_top.get("modeCur")
    if mode_val is None:
        mode_val = print_data.get("airduct_mode")

    code = safe_int(mode_val)
    if code is None:
        return {"mode_id": None, "label": None}
    return {"mode_id": code, "label": AIRDUCT_MODES.get(code, f"Mode {code}")}


def parse_sdcard(print_data: dict[str, Any]) -> bool | None:
    """Return True if sdcard inserted, False if missing, None if unreported."""
    val = print_data.get("sdcard")
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        low = val.strip().lower()
        if low in ("true", "1", "yes", "inserted"):
            return True
        if low in ("false", "0", "no", "missing"):
            return False
    return None


def parse_door(print_data: dict[str, Any]) -> str | None:
    """Return 'Open' or 'Closed' only when explicitly reported (never guess bitmasks)."""
    val: Any = None
    device = print_data.get("device")
    if isinstance(device, dict) and device.get("door") is not None:
        val = device.get("door")
    elif print_data.get("door") is not None:
        val = print_data.get("door")
    if val is None:
        return None
    if isinstance(val, bool):
        return "Open" if val else "Closed"
    if isinstance(val, (int, float)):
        return "Open" if int(val) != 0 else "Closed"
    if isinstance(val, str):
        low = val.strip().lower()
        if low in ("open", "opened", "1", "true"):
            return "Open"
        if low in ("closed", "close", "0", "false"):
            return "Closed"
    return None


def parse_chamber_temp(print_data: dict[str, Any]) -> float | None:
    direct = first_value(print_data, "chamber_temper", "chamber_temp")
    if direct is not None:
        return safe_float(direct)
    device = print_data.get("device")
    if isinstance(device, dict):
        ctc = device.get("ctc")
        if isinstance(ctc, dict):
            info = ctc.get("info")
            if isinstance(info, dict) and info.get("temp") is not None:
                return safe_float(info.get("temp"))
    return None


def parse_speed_profile(print_data: dict[str, Any]) -> dict[str, Any]:
    speed_level_map = {
        1: "Silent",
        2: "Standard",
        3: "Sport",
        4: "Ludicrous",
    }
    spd_lvl = safe_int(print_data.get("spd_lvl"))
    spd_mag = safe_int(print_data.get("spd_mag"))
    return {
        "percent": spd_mag,
        "level": spd_lvl,
        "label": speed_level_map.get(spd_lvl) if spd_lvl is not None else None,
    }


def parse_ams(print_data: dict[str, Any]) -> dict[str, Any]:
    ams_root = print_data.get("ams")
    if not isinstance(ams_root, dict):
        ams_root = {}

    tray_now_raw = first_value(ams_root, "tray_now", "tray_tar")
    tray_now_id = safe_int(tray_now_raw)

    units: list[dict[str, Any]] = []
    raw_units = ams_root.get("ams")
    if isinstance(raw_units, list):
        for unit in raw_units:
            if not isinstance(unit, dict):
                continue
            unit_id = str(unit.get("id", ""))
            if unit_id == "128":
                name = "AMS HT"
            else:
                try:
                    name = f"AMS {int(unit_id) + 1}"
                except ValueError:
                    name = f"AMS {unit_id or '?'}"

            dry = unit.get("dry_setting") if isinstance(unit.get("dry_setting"), dict) else {}
            dry_duration = safe_int(dry.get("dry_duration"))
            dry_target = safe_float(dry.get("dry_temperature"))
            dry_time = safe_int(unit.get("dry_time"))
            drying_active = (
                (dry_duration or 0) > 0
                and (dry_target or 0) > 0
                and (dry_time or 0) > 0
            )

            slots: list[dict[str, Any]] = []
            raw_trays = unit.get("tray")
            if isinstance(raw_trays, list):
                for tray in raw_trays:
                    if not isinstance(tray, dict):
                        continue
                    slot_state = safe_int(tray.get("state"))
                    # On P2S firmware, state 27 has been observed for the actively feeding tray,
                    # avoiding tray_now collisions across multiple AMS units.
                    in_use = slot_state == 27
                    filament_type = first_value(tray, "tray_type", "type")
                    sub_brand = first_value(tray, "tray_sub_brands", "sub_brand")
                    if not filament_type and not sub_brand and drying_active:
                        filament_type = dry.get("dry_filament") or None

                    remain = safe_int(first_value(tray, "remain", "remaining"))
                    if remain is not None and remain < 0:
                        remain = None

                    slots.append(
                        {
                            "id": str(tray.get("id", "")),
                            "type": filament_type,
                            "sub_brand": sub_brand,
                            "color": normalize_hex_color(first_value(tray, "tray_color", "color")),
                            "remaining_percent": remain,
                            "diameter": safe_float(first_value(tray, "tray_diameter", "diameter")),
                            "weight_g": safe_int(first_value(tray, "tray_weight", "weight")),
                            "state": slot_state,
                            "in_use": in_use,
                        }
                    )

            units.append(
                {
                    "id": unit_id,
                    "name": name,
                    "temperature_c": safe_float(unit.get("temp")),
                    "humidity_level": safe_int(unit.get("humidity")),
                    "humidity_raw_pct": safe_int(unit.get("humidity_raw")),
                    "drying": {
                        "active": drying_active,
                        "filament": dry.get("dry_filament") or None,
                        "target_temp_c": dry_target if (dry_target or -1) >= 0 else None,
                        "duration_hours": dry_duration if (dry_duration or -1) >= 0 else None,
                        "remaining_minutes": dry_time if drying_active else None,
                    },
                    "slots": slots,
                }
            )

    # Fallback: if no slot reported state == 27 and there is only 1 AMS unit, match tray_now.
    any_in_use = any(s["in_use"] for u in units for s in u["slots"])
    if not any_in_use and len(units) == 1 and tray_now_id is not None and tray_now_id < 128:
        for slot in units[0]["slots"]:
            if safe_int(slot["id"]) == tray_now_id:
                slot["in_use"] = True
                break

    vt_tray_raw = print_data.get("vt_tray")
    external_spool: dict[str, Any] | None = None
    if isinstance(vt_tray_raw, dict) and first_value(vt_tray_raw, "tray_type", "type"):
        remain = safe_int(first_value(vt_tray_raw, "remain", "remaining"))
        if remain is not None and remain < 0:
            remain = None
        external_spool = {
            "type": first_value(vt_tray_raw, "tray_type", "type"),
            "sub_brand": first_value(vt_tray_raw, "tray_sub_brands", "sub_brand"),
            "color": normalize_hex_color(first_value(vt_tray_raw, "tray_color", "color")),
            "remaining_percent": remain,
            "in_use": tray_now_id == 254,
        }

    return {
        "units": units,
        "external_spool": external_spool,
        "tray_now": tray_now_raw,
    }


def build_snapshot(
    raw_state: dict[str, Any],
    *,
    connected: bool,
    mode: str,
    last_update: str | None,
    last_error: str | None = None,
    printer_serial_masked: str | None = None,
) -> dict[str, Any]:
    """Build normalized UI-friendly JSON snapshot from merged raw MQTT state."""
    p = raw_state.get("print") if isinstance(raw_state.get("print"), dict) else {}
    remaining_min = safe_int(first_value(p, "mc_remaining_time", "remain_time"))
    eta_iso: str | None = None
    if remaining_min is not None and remaining_min > 0:
        ref_dt = datetime.now(timezone.utc)
        eta_iso = (ref_dt + timedelta(minutes=remaining_min)).isoformat()

    wifi_raw = p.get("wifi_signal")
    wifi_dbm: int | None = None
    if isinstance(wifi_raw, str):
        stripped = wifi_raw.lower().replace("dbm", "").strip()
        wifi_dbm = safe_int(stripped)
    else:
        wifi_dbm = safe_int(wifi_raw)

    raw_state_str = first_value(p, "gcode_state", "state")
    if isinstance(raw_state_str, str):
        state_str = raw_state_str.upper()
    else:
        state_str = None

    return {
        "mode": mode,
        "connected": connected,
        "last_update": last_update,
        "last_error": last_error,
        "printer_serial": printer_serial_masked,
        "print": {
            "state": state_str,
            "job_name": p.get("subtask_name") or p.get("gcode_file"),
            "file": first_value(p, "gcode_file", "file"),
            "progress_pct": safe_int(first_value(p, "mc_percent", "percent")),
            "layer": safe_int(p.get("layer_num")),
            "total_layers": safe_int(p.get("total_layer_num")),
            "remaining_minutes": remaining_min,
            "eta_iso": eta_iso,
            "stage": p.get("mc_print_stage"),
            "sub_stage": p.get("stg_cur"),
            "stage_info": parse_stage(p),
        },
        "enclosure": {
            "lights": parse_lights(p),
            "airduct": parse_airduct(p),
            "sdcard": parse_sdcard(p),
            "door": parse_door(p),
        },
        "temperatures": {
            "nozzle": {
                "actual": safe_float(first_value(p, "nozzle_temper", "nozzle_temp")),
                "target": safe_float(first_value(p, "nozzle_target_temper", "nozzle_target_temp")),
            },
            "bed": {
                "actual": safe_float(first_value(p, "bed_temper", "bed_temp")),
                "target": safe_float(first_value(p, "bed_target_temper", "bed_target_temp")),
            },
            "chamber": {
                "actual": parse_chamber_temp(p),
            },
        },
        "speed": parse_speed_profile(p),
        "fans": {
            "part_cooling_pct": fan_percent(first_value(p, "cooling_fan_speed", "fan_gear")),
            "aux_pct": fan_percent(p.get("big_fan1_speed")),
            "chamber_pct": fan_percent(p.get("big_fan2_speed")),
        },
        "toolhead": {
            "nozzle_diameter": first_value(p, "nozzle_diameter", "nozzle_diameter_type"),
        },
        "network": {
            "wifi_signal": wifi_raw,
            "wifi_dbm": wifi_dbm,
        },
        "ams": parse_ams(p),
        "hms": parse_hms(p),
    }
