"""Mock telemetry generator for previewing the Bambu Lab P2S dashboard without a printer."""

from __future__ import annotations

import copy
import math
import random
from typing import Any


def initial_mock_state() -> dict[str, Any]:
    return {
        "print": {
            "gcode_state": "RUNNING",
            "subtask_name": "Cable_Tray_V4_Gridfinity_2x4",
            "gcode_file": "Metadata/plate_1.gcode",
            "mc_percent": 68,
            "layer_num": 194,
            "total_layer_num": 285,
            "mc_remaining_time": 47,
            "mc_print_stage": "2",
            "stg_cur": 0,
            "nozzle_temper": 220.2,
            "nozzle_target_temper": 220,
            "bed_temper": 60.0,
            "bed_target_temper": 60,
            "chamber_temper": 38.4,
            "spd_lvl": 2,
            "spd_mag": 100,
            "cooling_fan_speed": "12",
            "big_fan1_speed": "9",
            "big_fan2_speed": "6",
            "nozzle_diameter": "0.4",
            "wifi_signal": "-54dBm",
            "sdcard": True,
            "lights_report": [
                {"node": "chamber_light", "mode": "on"},
            ],
            "device": {
                "airduct": {"modeCur": 0},
            },
            "print_error": 0,
            "mc_print_error_code": 0,
            "hms": [],
            "ams": {
                "tray_now": "1",
                "ams": [
                    {
                        "id": "0",
                        "temp": "29.4",
                        "humidity": "4",
                        "humidity_raw": "18",
                        "dry_time": 0,
                        "dry_setting": {
                            "dry_duration": 0,
                            "dry_filament": "",
                            "dry_temperature": 0,
                        },
                        "tray": [
                            {
                                "id": "0",
                                "tray_type": "PLA",
                                "tray_sub_brands": "PLA Basic",
                                "tray_color": "161616FF",
                                "remain": 84,
                                "tray_diameter": "1.75",
                                "tray_weight": "1000",
                                "state": 11,
                            },
                            {
                                "id": "1",
                                "tray_type": "PLA",
                                "tray_sub_brands": "PLA Matte",
                                "tray_color": "2E7D32FF",
                                "remain": 58,
                                "tray_diameter": "1.75",
                                "tray_weight": "1000",
                                "state": 27,
                            },
                            {
                                "id": "2",
                                "tray_type": "PETG",
                                "tray_sub_brands": "PETG HF",
                                "tray_color": "1E88E5FF",
                                "remain": 41,
                                "tray_diameter": "1.75",
                                "tray_weight": "1000",
                                "state": 11,
                            },
                            {
                                "id": "3",
                                "tray_type": "PLA",
                                "tray_sub_brands": "PLA Silk+",
                                "tray_color": "F59E0BFF",
                                "remain": 92,
                                "tray_diameter": "1.75",
                                "tray_weight": "1000",
                                "state": 11,
                            },
                        ],
                    },
                    {
                        "id": "128",
                        "temp": "54.7",
                        "humidity": "5",
                        "humidity_raw": "11",
                        "dry_time": 214,
                        "dry_setting": {
                            "dry_duration": 8,
                            "dry_filament": "PETG",
                            "dry_temperature": 55,
                        },
                        "tray": [
                            {
                                "id": "0",
                                "tray_type": "",
                                "tray_sub_brands": "",
                                "tray_color": "94A3B8FF",
                                "remain": -1,
                                "tray_diameter": "1.75",
                                "tray_weight": "1000",
                                "state": 11,
                            }
                        ],
                    },
                ],
            },
            "vt_tray": {
                "tray_type": "TPU",
                "tray_sub_brands": "TPU 95A HF",
                "tray_color": "DC2626FF",
                "remain": 65,
            },
        }
    }


def step_mock_delta(state: dict[str, Any], tick: int) -> dict[str, Any]:
    """Generate a realistic partial delta mimicking Bambu incremental MQTT updates."""
    p = state.get("print", {})
    layer = int(p.get("layer_num", 194))
    total = int(p.get("total_layer_num", 285))

    if tick % 3 == 0:
        layer = layer + 1 if layer < total else 1

    pct = min(100, round((layer / total) * 100))
    remaining = max(0, round((total - layer) * 0.52))

    nozzle = round(220.0 + math.sin(tick * 0.45) * 0.6 + random.uniform(-0.2, 0.2), 1)
    bed = round(60.0 + math.cos(tick * 0.3) * 0.2, 1)
    chamber = round(38.4 + math.sin(tick * 0.15) * 0.4, 1)
    wifi_dbm = -54 + random.choice([-1, 0, 0, 1])

    delta: dict[str, Any] = {
        "print": {
            "layer_num": layer,
            "mc_percent": pct,
            "mc_remaining_time": remaining,
            "nozzle_temper": nozzle,
            "bed_temper": bed,
            "chamber_temper": chamber,
            "wifi_signal": f"{wifi_dbm}dBm",
        }
    }

    if tick % 6 == 0:
        delta["print"]["cooling_fan_speed"] = str(random.choice([11, 12, 13]))
        delta["print"]["big_fan2_speed"] = str(random.choice([6, 7]))

    if tick % 10 == 0:
        ams_copy = copy.deepcopy(p.get("ams", {}))
        for unit in ams_copy.get("ams", []):
            if str(unit.get("id")) == "128":
                dt = int(unit.get("dry_time", 214))
                unit["dry_time"] = dt - 1 if dt > 1 else 480
                unit["temp"] = f"{round(54.7 + random.uniform(-0.2, 0.3), 1)}"
        delta["print"]["ams"] = ams_copy

    return delta
