#!/usr/bin/env python3
"""
Corporate PPTX Master Extractor for HTML-Deck-builder

Extracts theme palette, fonts (including CJK), slide dimensions, slide layouts,
and reusable media assets from a corporate .pptx master template into:
  - <course-dir>/config/custom-theme.css
  - <course-dir>/config/pptx-master-spec.json
  - <course-dir>/config/pptx-master-skill.md
  - <course-dir>/config/master.pptx (unless --no-copy-master)

Usage:
  python extract-pptx-theme.py <template.pptx> --out <course-dir> [--theme-name corporate-master]
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from pptx import Presentation

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
}


def hex_to_rgb_tuple(hex_str: str) -> tuple[int, int, int]:
    h = hex_str.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def luminance(hex_str: str) -> float:
    r, g, b = hex_to_rgb_tuple(hex_str)
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255.0


def mix_hex(c1: str, c2: str, ratio: float) -> str:
    r1, g1, b1 = hex_to_rgb_tuple(c1)
    r2, g2, b2 = hex_to_rgb_tuple(c2)
    r = round(r1 * (1 - ratio) + r2 * ratio)
    g = round(g1 * (1 - ratio) + g2 * ratio)
    b = round(b1 * (1 - ratio) + b2 * ratio)
    return f"#{r:02x}{g:02x}{b:02x}"


def parse_theme_xml(pptx_path: Path) -> dict:
    colors: dict[str, str] = {}
    fonts: dict[str, dict[str, str]] = {"major": {}, "minor": {}}
    theme_name = "PPTX Master"

    with zipfile.ZipFile(pptx_path, "r") as zf:
        theme_files = sorted(
            n for n in zf.namelist() if n.startswith("ppt/theme/theme") and n.endswith(".xml")
        )
        if not theme_files:
            return {"name": theme_name, "colors": colors, "fonts": fonts}

        root = ET.fromstring(zf.read(theme_files[0]))
        theme_name = root.attrib.get("name", theme_name)

        clr_scheme = root.find(".//a:clrScheme", NS)
        if clr_scheme is not None:
            for key in ("dk1", "lt1", "dk2", "lt2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6"):
                node = clr_scheme.find(f"a:{key}", NS)
                if node is None:
                    continue
                srgb = node.find("a:srgbClr", NS)
                sys_clr = node.find("a:sysClr", NS)
                if srgb is not None and "val" in srgb.attrib:
                    colors[key] = "#" + srgb.attrib["val"].lower()
                elif sys_clr is not None and "lastClr" in sys_clr.attrib:
                    colors[key] = "#" + sys_clr.attrib["lastClr"].lower()

        font_scheme = root.find(".//a:fontScheme", NS)
        if font_scheme is not None:
            for slot, tag in (("major", "a:majorFont"), ("minor", "a:minorFont")):
                fnode = font_scheme.find(tag, NS)
                if fnode is None:
                    continue
                latin = fnode.find("a:latin", NS)
                ea = fnode.find("a:ea", NS)
                if latin is not None and latin.attrib.get("typeface"):
                    fonts[slot]["latin"] = latin.attrib["typeface"]
                if ea is not None and ea.attrib.get("typeface"):
                    fonts[slot]["ea"] = ea.attrib["typeface"]

    return {"name": theme_name, "colors": colors, "fonts": fonts}


def extract_media(pptx_path: Path, media_out: Path) -> list[str]:
    extracted: list[str] = []
    allowed_exts = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"}
    with zipfile.ZipFile(pptx_path, "r") as zf:
        media_names = sorted(n for n in zf.namelist() if n.startswith("ppt/media/"))
        if media_names:
            media_out.mkdir(parents=True, exist_ok=True)
        for name in media_names:
            ext = Path(name).suffix.lower()
            if ext not in allowed_exts:
                continue
            target = media_out / Path(name).name
            target.write_bytes(zf.read(name))
            extracted.append(str(target.relative_to(media_out.parent.parent.parent)).replace("\\", "/"))
    return extracted


def inspect_layouts(prs: Presentation) -> list[dict]:
    layouts = []
    for idx, layout in enumerate(prs.slide_layouts):
        phs = []
        for ph in layout.placeholders:
            phs.append(
                {
                    "idx": ph.placeholder_format.idx,
                    "type": str(ph.placeholder_format.type),
                    "name": ph.name,
                }
            )
        layouts.append({"index": idx, "name": layout.name, "placeholders": phs})
    return layouts


def build_custom_theme_css(theme_key: str, theme_info: dict) -> str:
    c = theme_info.get("colors", {})
    bg = c.get("lt1", "#ffffff")
    text = c.get("dk1", "#111111")
    is_dark = luminance(bg) < 0.45

    bg_card = mix_hex(bg, "#ffffff" if is_dark else "#ffffff", 0.06 if is_dark else 0.0)
    bg_card_alt = c.get("lt2") or mix_hex(bg, text, 0.07)
    if is_dark and luminance(bg_card_alt) > 0.6:
        bg_card_alt = mix_hex(bg, "#ffffff", 0.12)
    border = mix_hex(bg, text, 0.18)
    text_dim = mix_hex(text, bg, 0.35)
    accent = c.get("accent1", "#e10600")
    accent2 = c.get("accent2", c.get("dk2", text))
    accent3 = c.get("accent3", "#777777")

    bg_rgb = " ".join(str(x) for x in hex_to_rgb_tuple(bg))
    acc_rgb = " ".join(str(x) for x in hex_to_rgb_tuple(accent))
    acc2_rgb = " ".join(str(x) for x in hex_to_rgb_tuple(accent2))
    acc3_rgb = " ".join(str(x) for x in hex_to_rgb_tuple(accent3))

    fonts = theme_info.get("fonts", {})
    major_parts = [f'"{x}"' for x in (fonts.get("major", {}).get("latin"), fonts.get("major", {}).get("ea")) if x]
    minor_parts = [f'"{x}"' for x in (fonts.get("minor", {}).get("latin"), fonts.get("minor", {}).get("ea")) if x]
    title_stack = ", ".join(major_parts + ['"Noto Sans TC"', '"Microsoft JhengHei"', "sans-serif"])
    body_stack = ", ".join(minor_parts + ['"Noto Sans TC"', '"Microsoft JhengHei"', "sans-serif"])

    return f"""/* Auto-extracted from corporate PPTX master: {theme_info.get("name", "PPTX Master")} */
[data-theme="{theme_key}"] {{
  --bg: {bg};
  --bg-rgb: {bg_rgb};
  --bg-card: {bg_card};
  --bg-card-alt: {bg_card_alt};
  --text: {text};
  --text-dim: {text_dim};
  --border: {border};
  --code-bg: {bg_card_alt};
  --accent: {accent};
  --accent-rgb: {acc_rgb};
  --accent2: {accent2};
  --accent2-rgb: {acc2_rgb};
  --accent3: {accent3};
  --accent3-rgb: {acc3_rgb};
  --good: #16a34a;
  --warn: {accent};
  --font-title: {title_stack};
  --font-body: {body_stack};
}}
"""


def build_master_skill_md(theme_key: str, spec: dict) -> str:
    c = spec["theme"]["colors"]
    f = spec["theme"]["fonts"]
    lines = [
        f"# Corporate PPTX Master Spec (`{theme_key}`)",
        "",
        f"- **Source PPTX**: `{spec['source_file']}`",
        f"- **Slide Dimensions**: `{spec['slide_width_in']:.3f} in × {spec['slide_height_in']:.3f} in` ({spec['aspect_ratio']})",
        f"- **Theme Name**: `{spec['theme']['name']}`",
        "",
        "## Color Palette",
        "",
        "| Token | Hex |",
        "| :--- | :--- |",
    ]
    for k, v in c.items():
        lines.append(f"| `{k}` | `{v}` |")

    lines += [
        "",
        "## Typography",
        "",
        f"- **Headings (Major)**: Latin=`{f.get('major', {}).get('latin', 'default')}` / CJK=`{f.get('major', {}).get('ea', 'default')}`",
        f"- **Body (Minor)**: Latin=`{f.get('minor', {}).get('latin', 'default')}` / CJK=`{f.get('minor', {}).get('ea', 'default')}`",
        "",
        "## Available Slide Layouts",
        "",
    ]
    for lay in spec["layouts"]:
        ph_summary = ", ".join(p["name"] for p in lay["placeholders"]) or "blank"
        lines.append(f"- `[{lay['index']}]` **{lay['name']}** — placeholders: {ph_summary}")

    if spec["extracted_media"]:
        lines += ["", "## Extracted Media Assets", ""]
        for m in spec["extracted_media"]:
            lines.append(f"- `{m}`")

    lines += [
        "",
        "## Usage in `HTML-Deck-builder`",
        "",
        f"1. Set `page.theme: {theme_key}` in `<course-dir>/config.yaml` (CSS is auto-loaded from `config/custom-theme.css`).",
        "2. Run `node .agents/skills/deck-builder/scripts/build.mjs <course-dir>` for the interactive HTML deck.",
        "3. Run `python .agents/skills/deck-builder/scripts/export-pptx.py <course-dir>` to generate an editable `.pptx` using `config/master.pptx`.",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract corporate PPTX master theme into HTML-Deck-builder.")
    parser.add_argument("pptx", help="Path to source corporate .pptx master file")
    parser.add_argument("--out", required=True, help="Target course directory (e.g. example)")
    parser.add_argument("--theme-name", default="corporate-master", help="Theme identifier for data-theme")
    parser.add_argument("--no-copy-master", action="store_true", help="Do not copy source .pptx to config/master.pptx")
    args = parser.parse_args()

    src = Path(args.pptx).resolve()
    if not src.exists():
        print(f"❌ Source PPTX not found: {src}", file=sys.stderr)
        sys.exit(1)

    course_dir = Path(args.out).resolve()
    config_dir = course_dir / "config"
    config_dir.mkdir(parents=True, exist_ok=True)

    prs = Presentation(str(src))
    w_in = prs.slide_width / 914400.0
    h_in = prs.slide_height / 914400.0
    ratio = "16:9" if abs((w_in / h_in) - (16 / 9)) < 0.05 else f"{w_in / h_in:.2f}:1"

    theme_info = parse_theme_xml(src)
    layouts = inspect_layouts(prs)
    extracted_media = extract_media(src, config_dir / "assets" / "master")

    spec = {
        "source_file": src.name,
        "theme_key": args.theme_name,
        "slide_width_in": round(w_in, 4),
        "slide_height_in": round(h_in, 4),
        "aspect_ratio": ratio,
        "theme": theme_info,
        "layouts": layouts,
        "extracted_media": extracted_media,
    }

    css_path = config_dir / "custom-theme.css"
    spec_path = config_dir / "pptx-master-spec.json"
    skill_path = config_dir / "pptx-master-skill.md"

    css_path.write_text(build_custom_theme_css(args.theme_name, theme_info), encoding="utf-8")
    spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    skill_path.write_text(build_master_skill_md(args.theme_name, spec), encoding="utf-8")

    if not args.no_copy_master:
        master_dst = config_dir / "master.pptx"
        if src != master_dst:
            shutil.copy2(src, master_dst)

    print(f"✅ Extracted corporate PPTX master: {src.name}")
    print(f"   Theme CSS : {css_path}")
    print(f"   Spec JSON : {spec_path}")
    print(f"   Skill Doc : {skill_path}")
    print(f"   Layouts   : {len(layouts)} · Colors: {len(theme_info['colors'])} · Media: {len(extracted_media)}")


if __name__ == "__main__":
    main()
