# @author Alexey Ivanov
"""Export PlotJob layers to standalone white-background SVG and high-res Preview PNG files."""

from typing import Tuple
from xml.etree import ElementTree as ET

from PIL import Image, ImageDraw

from src.core.settings import PlotJob, PlotterSettings


def export_job_to_svg(
    job: PlotJob,
    settings: PlotterSettings,
    output_path: str,
    include_white_bg: bool = True,
) -> None:
    """Write enabled layers to an SVG in bed-mm coordinates with a white background rect."""
    w = settings.bed_width_mm
    h = settings.bed_height_mm

    svg = ET.Element(
        "svg",
        attrib={
            "xmlns": "http://www.w3.org/2000/svg",
            "width": f"{w:.2f}mm",
            "height": f"{h:.2f}mm",
            "viewBox": f"0 0 {w:.2f} {h:.2f}",
        },
    )
    if include_white_bg:
        ET.SubElement(svg, "rect", attrib={"width": "100%", "height": "100%", "fill": "#ffffff"})

    for layer in job.layers:
        if not layer.enabled: continue
        group_id = (
            "line-art"
            if layer.name.lower().startswith("line art")
            else layer.name.replace(" ", "_").replace("(", "").replace(")", "")
        )
        group = ET.SubElement(
            svg,
            "g",
            attrib={
                "id": group_id,
                "stroke": layer.hex_color,
                "fill": "none",
                "stroke-width": f"{max(0.20, float(settings.pen_tip_mm)):.2f}",
                "stroke-linecap": "round",
                "stroke-linejoin": "round",
            },
        )
        for poly in layer.all_polylines():
            if len(poly.points) < 2: continue
            pts_str = " ".join(f"{x:.3f},{h - y:.3f}" for x, y in poly.points)
            ET.SubElement(group, "polyline", attrib={"points": pts_str})

    tree = ET.ElementTree(svg)
    ET.indent(tree, space="  ")
    tree.write(output_path, encoding="utf-8", xml_declaration=True)


def _hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    hx = hex_color.lstrip("#")
    if len(hx) != 6:
        return (17, 17, 17)
    try:
        return (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))
    except ValueError:
        return (17, 17, 17)


def _job_crop_rect(job: PlotJob, settings: PlotterSettings) -> Tuple[float, float, float, float]:
    """Return (min_x, min_y, max_x, max_y) in bed-mm with a clean 6% paper margin."""
    if job.bed_bounds is None:
        return (0.0, 0.0, settings.bed_width_mm, settings.bed_height_mm)
    x0, y0, x1, y1 = job.bed_bounds
    w = max(10.0, x1 - x0)
    h = max(10.0, y1 - y0)
    pad = max(4.0, max(w, h) * 0.06)
    return (x0 - pad, y0 - pad, x1 + pad, y1 + pad)


def export_job_to_png(
    job: PlotJob,
    settings: PlotterSettings,
    output_path: str,
    size_px: int = 2000,
    crop_to_artwork: bool = True,
) -> None:
    """Render enabled layers onto a crisp high-res white-paper PNG file."""
    x0, y0, x1, y1 = _job_crop_rect(job, settings) if crop_to_artwork else (0.0, 0.0, settings.bed_width_mm, settings.bed_height_mm)
    span_x = max(1.0, x1 - x0)
    span_y = max(1.0, y1 - y0)
    scale  = float(size_px) / max(span_x, span_y)
    img_w  = max(64, int(round(span_x * scale)))
    img_h  = max(64, int(round(span_y * scale)))

    img  = Image.new("RGB", (img_w, img_h), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    lw   = max(1, int(round(max(0.20, float(settings.pen_tip_mm)) * scale)))

    for layer in job.layers:
        if not layer.enabled: continue
        col = _hex_to_rgb(layer.hex_color)
        for poly in layer.all_polylines():
            if len(poly.points) < 2: continue
            pts = [((px - x0) * scale, (y1 - py) * scale) for px, py in poly.points]
            draw.line(pts, fill=col, width=lw)

    img.save(output_path, format="PNG")
