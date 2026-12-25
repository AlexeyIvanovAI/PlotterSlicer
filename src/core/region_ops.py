# @author Alexey Ivanov
"""Pure region-level editing helpers: reassign, split to sub-category, custom palette, and layer split."""

from typing import List, Optional

from src.core.settings import ColourLayer, FilledRegion


def _is_ink_name(name: str) -> bool:
    low = name.lower()
    return "line art" in low or "ink" in low or "shadow" in low


def _pop_region(layer: ColourLayer, region_id: int) -> Optional[FilledRegion]:
    for idx, reg in enumerate(layer.regions):
        if reg.region_id == region_id:
            return layer.regions.pop(idx)
    return None


def _region_centroid_xy(reg: FilledRegion) -> tuple[float, float]:
    if reg.center is not None:
        return reg.center
    if not reg.exterior:
        return (0.0, 0.0)
    xs = [p[0] for p in reg.exterior]
    ys = [p[1] for p in reg.exterior]
    return (sum(xs) / len(xs), sum(ys) / len(ys))


def _region_size_key(reg: FilledRegion) -> float:
    if reg.radius > 0.0:
        return reg.radius
    if not reg.exterior:
        return 0.0
    xs = [p[0] for p in reg.exterior]
    ys = [p[1] for p in reg.exterior]
    return (max(xs) - min(xs)) * (max(ys) - min(ys))


def add_custom_color_layer(
    raw_layers: List[ColourLayer], hex_color: str, name: str
) -> int:
    """Insert a new empty custom colour layer before ink/shadow layers and return its index."""
    new_lyr = ColourLayer(
        name=name,
        hex_color=hex_color.upper(),
        enabled=True,
        shading_enabled=True,
        draw_outlines=False,
    )
    insert_at = len(raw_layers)
    for idx, lyr in enumerate(raw_layers):
        if _is_ink_name(lyr.name):
            insert_at = idx
            break
    raw_layers.insert(insert_at, new_lyr)
    return insert_at


def reassign_region(
    raw_layers: List[ColourLayer], src_lyr_idx: int, region_id: int, dst_lyr_idx: int
) -> bool:
    """Move a region to dst_lyr_idx, or delete/hide it when dst_lyr_idx < 0."""
    if not (0 <= src_lyr_idx < len(raw_layers)): return False
    if dst_lyr_idx == src_lyr_idx: return False
    reg = _pop_region(raw_layers[src_lyr_idx], region_id)
    if reg is None: return False
    if 0 <= dst_lyr_idx < len(raw_layers):
        raw_layers[dst_lyr_idx].regions.append(reg)
    return True


def split_region_to_new_layer(
    raw_layers: List[ColourLayer],
    src_lyr_idx: int,
    region_id: int,
    new_hex: Optional[str] = None,
    new_name: Optional[str] = None,
) -> int:
    """Pop one region into a new sub-category ColourLayer right after src_lyr_idx."""
    if not (0 <= src_lyr_idx < len(raw_layers)): return -1
    src = raw_layers[src_lyr_idx]
    reg = _pop_region(src, region_id)
    if reg is None: return -1

    hx      = (new_hex or src.hex_color).upper()
    label   = new_name or f"{src.name} (Sub #{region_id})"
    new_lyr = ColourLayer(
        name=label,
        hex_color=hx,
        enabled=True,
        shading_enabled=src.shading_enabled,
        spacing_scale=src.spacing_scale,
        shading_mode=src.shading_mode,
        spacing_mm=src.spacing_mm,
        angle_deg=src.angle_deg,
        draw_outlines=src.draw_outlines,
        regions=[reg],
    )
    ins_idx = src_lyr_idx + 1
    raw_layers.insert(ins_idx, new_lyr)
    return ins_idx


def _make_sub_layer(src: ColourLayer, suffix: str, regs: List[FilledRegion]) -> ColourLayer:
    return ColourLayer(
        name=f"{src.name} ({suffix})",
        hex_color=src.hex_color,
        enabled=src.enabled,
        shading_enabled=src.shading_enabled,
        spacing_scale=src.spacing_scale,
        shading_mode=src.shading_mode,
        spacing_mm=src.spacing_mm,
        angle_deg=src.angle_deg,
        draw_outlines=src.draw_outlines,
        regions=regs,
    )


def split_layer_into_subcategories(
    raw_layers: List[ColourLayer], lyr_idx: int, mode: str = "top_bottom", top_n: int = 3
) -> int:
    """Split a colour layer's regions spatially or by largest-N into sub-category layers."""
    if not (0 <= lyr_idx < len(raw_layers)): return 0
    src = raw_layers[lyr_idx]
    if len(src.regions) < 2: return 0

    if mode in ("top_bottom", "left_right"):
        axis   = 1 if mode == "top_bottom" else 0
        vals   = sorted(_region_centroid_xy(r)[axis] for r in src.regions)
        median = vals[len(vals) // 2]
        grp_a  = [r for r in src.regions if _region_centroid_xy(r)[axis] <= median]
        grp_b  = [r for r in src.regions if _region_centroid_xy(r)[axis] > median]
        if not grp_a or not grp_b:
            mid   = len(src.regions) // 2
            grp_a = src.regions[:mid]
            grp_b = src.regions[mid:]
        src.regions = grp_a
        suffix      = "Bottom" if mode == "top_bottom" else "Right"
        raw_layers.insert(lyr_idx + 1, _make_sub_layer(src, suffix, grp_b))
        return 1

    # mode == "top_n": extract up to top_n largest regions into individual sub-layers.
    ranked  = sorted(src.regions, key=_region_size_key, reverse=True)
    count   = min(max(1, int(top_n)), len(ranked) - 1)
    picked  = ranked[:count]
    picked_ids = {r.region_id for r in picked}
    src.regions = [r for r in src.regions if r.region_id not in picked_ids]

    for i, reg in enumerate(picked, start=1):
        raw_layers.insert(lyr_idx + i, _make_sub_layer(src, f"Part {i}", [reg]))
    return count
