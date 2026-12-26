# @author Alexey Ivanov
"""Local JSON config persistence with partial section saving for machine defaults."""

import json
from pathlib import Path
from typing import Dict

from src.core.settings import PlotterSettings

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "user_config.json"

# Maps section -> {json_key: PlotterSettings_attr}
SECTION_KEYS: Dict[str, Dict[str, str]] = {
    "bed_scaling": {
        "bed_width_mm":    "bed_width_mm",
        "bed_height_mm":   "bed_height_mm",
        "print_width_mm":  "print_width_mm",
        "print_height_mm": "print_height_mm",
        "curve_steps":     "curve_steps",
        "lock_image":      "lock_image",
        "lock_boundary":   "lock_boundary",
        "auto_center":     "auto_center",
        "draw_skirt":          "enable_skirt",
        "optimize_paths":      "optimize_paths",
        "use_opengl_viewport": "use_opengl_viewport",
    },
    "pen_speeds": {
        "z_draw_mm":              "z_draw_mm",
        "z_travel_mm":            "z_travel_mm",
        "pen_tip_mm":             "pen_tip_mm",
        "draw_speed_f":           "feed_draw",
        "travel_speed_f":         "feed_travel",
        "z_speed_f":              "feed_z",
        "gcode_dialect":          "gcode_dialect",
        "gcode_auto_home":        "gcode_auto_home",
        "gcode_disable_steppers": "gcode_disable_steppers",
        "gcode_pen_change_pause": "gcode_pen_change_pause",
        "gcode_dwell_enabled":    "gcode_dwell_enabled",
        "gcode_dwell_s":          "gcode_dwell_s",
        "servo_pen_down_pwm":     "servo_pen_down_pwm",
        "servo_pen_up_pwm":       "servo_pen_up_pwm",
    },
}


def _read_raw_json(config_path: Path) -> dict:
    if not config_path.is_file():
        return {}
    try:
        data = json.loads(config_path.read_text(encoding="ascii"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def load_user_config(
    settings: PlotterSettings, config_path: Path = DEFAULT_CONFIG_PATH
) -> bool:
    """Load saved sections from user_config.json onto settings. Returns True if loaded."""
    data = _read_raw_json(config_path)
    if not data:
        return False

    for sec_name, key_map in SECTION_KEYS.items():
        sec_data = data.get(sec_name)
        if not isinstance(sec_data, dict): continue
        for json_key, attr_name in key_map.items():
            if json_key in sec_data and hasattr(settings, attr_name):
                setattr(settings, attr_name, sec_data[json_key])

    # Keep default boundary box centered if print size changed from default.
    bw = max(10.0, min(settings.bed_width_mm, settings.print_width_mm))
    bh = max(10.0, min(settings.bed_height_mm, settings.print_height_mm))
    settings.bound_x_mm = max(0.0, (settings.bed_width_mm - bw) / 2.0)
    settings.bound_y_mm = max(0.0, (settings.bed_height_mm - bh) / 2.0)
    return True


def save_config_section(
    settings: PlotterSettings, section: str, config_path: Path = DEFAULT_CONFIG_PATH
) -> Path:
    """Merge one settings section ('bed_scaling' or 'pen_speeds') into user_config.json."""
    if section not in SECTION_KEYS:
        raise ValueError(f"Unknown config section: {section}")

    data = _read_raw_json(config_path)
    data[section] = {
        json_key: getattr(settings, attr_name)
        for json_key, attr_name in SECTION_KEYS[section].items()
    }
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="ascii")
    return config_path
