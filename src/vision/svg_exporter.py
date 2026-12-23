# @author Alexey Ivanov
"""Export sliced ColourLayers to a standalone SVG file."""

from xml.etree import ElementTree as ET

from src.core.settings import PlotJob, PlotterSettings


def export_job_to_svg(job: PlotJob, settings: PlotterSettings, output_path: str) -> None:
    """Write enabled layers (line-art + colour fills/hatches) to an SVG in bed-mm coordinates."""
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

    for layer in job.layers:
        if not layer.enabled:
            continue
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
                "stroke-width": "0.4",
                "stroke-linecap": "round",
                "stroke-linejoin": "round",
            },
        )
        for poly in layer.all_polylines():
            if len(poly.points) < 2:
                continue
            # Convert printer bottom-left Y back to standard SVG top-down Y.
            pts_str = " ".join(f"{x:.3f},{h - y:.3f}" for x, y in poly.points)
            ET.SubElement(group, "polyline", attrib={"points": pts_str})

    tree = ET.ElementTree(svg)
    ET.indent(tree, space="  ")
    tree.write(output_path, encoding="utf-8", xml_declaration=True)
