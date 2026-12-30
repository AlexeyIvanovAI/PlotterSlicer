# @author Alexey Ivanov
"""Local JSON config persistence with partial section saving and named tracing presets."""

import json
from pathlib import Path
from typing import Any, Dict, Tuple

from src.core.paths import get_user_config_path
from src.core.presets import BUILTIN_PRESET_NAMES, get_builtin_presets
from src.core.settings import PlotterSettings

DEFAULT_CONFIG_PATH = get_user_config_path()

# Maps section -> {json_key: PlotterSettings_attr}
SECTION_KEYS: Dict[str, Dict[str, str]] = {
    "bed_scaling": {
        "bed_width_mm":        "bed_width_mm",
        "bed_height_mm":       "bed_height_mm",
        "print_width_mm":      "print_width_mm",
        "print_height_mm":     "print_height_mm",
        "curve_steps":         "curve_steps",
        "lock_image":          "lock_image",
        "lock_boundary":       "lock_boundary",
        "auto_center":         "auto_center",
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
    "global_shading": {
        "hatch_enabled":        "hatch_enabled",
        "shading_mode":         "shading_mode",
        "hatch_spacing_mm":     "hatch_spacing_mm",
        "hatch_angle_deg":      "hatch_angle_deg",
        "shading_inset_mm":     "shading_inset_mm",
        "vary_angle_by_region": "vary_angle_by_region",
    },
    "updates": {
        "check_on_startup": "update_check_on_startup",
        "skipped_version":  "update_skipped_version",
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


def _write_raw_json(config_path: Path, data: dict) -> None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="ascii")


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

    bw = max(10.0, min(settings.bed_width_mm, settings.print_width_mm))
    bh = max(10.0, min(settings.bed_height_mm, settings.print_height_mm))
    settings.bound_x_mm = max(0.0, (settings.bed_width_mm - bw) / 2.0)
    settings.bound_y_mm = max(0.0, (settings.bed_height_mm - bh) / 2.0)
    return True


def save_config_section(
    settings: PlotterSettings, section: str, config_path: Path = DEFAULT_CONFIG_PATH
) -> Path:
    """Merge one settings section into user_config.json."""
    if section not in SECTION_KEYS:
        raise ValueError(f"Unknown config section: {section}")

    data = _read_raw_json(config_path)
    data[section] = {
        json_key: getattr(settings, attr_name)
        for json_key, attr_name in SECTION_KEYS[section].items()
    }
    _write_raw_json(config_path, data)
    return config_path


def load_tracing_presets(config_path: Path = DEFAULT_CONFIG_PATH) -> Dict[str, Dict[str, Any]]:
    """Return built-in presets merged with any user-saved tracing_presets in user_config.json."""
    merged = get_builtin_presets()
    data   = _read_raw_json(config_path)
    saved  = data.get("tracing_presets")
    if isinstance(saved, dict):
        for name, cfg in saved.items():
            if isinstance(name, str) and isinstance(cfg, dict):
                merged[name] = dict(cfg)
    return merged


def save_tracing_preset(
    name: str, preset: Dict[str, Any], config_path: Path = DEFAULT_CONFIG_PATH
) -> Dict[str, Dict[str, Any]]:
    """Persist a named tracing preset under tracing_presets in user_config.json."""
    clean = name.strip()
    if not clean:
        raise ValueError("Preset name cannot be empty.")
    data  = _read_raw_json(config_path)
    saved = data.get("tracing_presets")
    if not isinstance(saved, dict):
        saved = {}
    saved[clean] = dict(preset)
    data["tracing_presets"] = saved
    _write_raw_json(config_path, data)
    return load_tracing_presets(config_path)


def delete_tracing_preset(
    name: str, config_path: Path = DEFAULT_CONFIG_PATH
) -> Tuple[bool, Dict[str, Dict[str, Any]]]:
    """Delete a custom preset (or reset an overridden built-in). Returns (removed, presets)."""
    data  = _read_raw_json(config_path)
    saved = data.get("tracing_presets")
    if not isinstance(saved, dict) or name not in saved:
        return False, load_tracing_presets(config_path)
    del saved[name]
    data["tracing_presets"] = saved
    _write_raw_json(config_path, data)
    return True, load_tracing_presets(config_path)


def is_builtin_preset(name: str) -> bool:
    return name in BUILTIN_PRESET_NAMES


def export_tracing_preset_file(name: str, preset: Dict[str, Any], dest_path: Path) -> Path:
    """Export a single named preset to a shareable JSON file."""
    clean = name.strip() or "Custom Preset"
    payload = {"name": clean, "preset": dict(preset)}
    _write_raw_json(Path(dest_path), payload)
    return Path(dest_path)


def import_tracing_preset_file(
    src_path: Path, config_path: Path = DEFAULT_CONFIG_PATH
) -> Tuple[str, Dict[str, Dict[str, Any]]]:
    """Import a premade JSON preset file into tracing_presets in user_config.json."""
    path = Path(src_path)
    data = _read_raw_json(path)
    if not data:
        raise ValueError(f"Invalid or empty preset JSON: {path.name}")

    if isinstance(data.get("preset"), dict):
        name   = str(data.get("name") or path.stem).strip() or path.stem
        recipe = dict(data["preset"])
    else:
        name   = path.stem.strip() or "Imported Preset"
        recipe = dict(data)

    presets = save_tracing_preset(name, recipe, config_path)
    return name, presets
