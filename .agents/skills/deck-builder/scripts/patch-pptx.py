#!/usr/bin/env python3
"""
Batch PPTX Patcher & Overlap Verifier for HTML-Deck-builder

Implements deterministic batch updates on existing .pptx files without
breaking native editable charts or corporate master layouts:
  1. Step down/up CJK (or all) body font sizes while preserving title hierarchy
  2. Apply a unified footer to applicable slides while preserving page numbers
     and avoiding bottom gradient/decorative lines
  3. Recolor matching native chart series or category data points to a brand
     hex color (e.g. 2025:#F38200) while preserving all other values & colors
  4. Verify geometric footer/page-number/bottom-line overlaps and native chart
     editability, then save as a new .pptx file

Usage:
  python patch-pptx.py input.pptx --out output-v2.pptx \
    --body-step -1 \
    --footer "2025 永續報告精華版｜公開資訊" \
    --keep-page-number \
    --chart-highlight "2025:#F38200" \
    --check-overlap
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

FONT_LADDER = [10.0, 11.0, 12.0, 14.0, 16.0, 18.0, 20.0, 24.0, 28.0, 32.0, 36.0, 44.0]
CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]")
PAGE_NUM_RE = re.compile(r"^\s*\d{1,3}(\s*/\s*\d{1,3})?\s*$")


def rgb(hex_str: str) -> RGBColor:
    h = hex_str.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def step_font_size(pt_val: float, step: int, delta: float | None, min_pt: float) -> float:
    if delta is not None:
        return max(min_pt, round(pt_val + delta, 1))
    if step == 0:
        return pt_val
    # Find nearest rung in standard typography ladder
    nearest_idx = min(range(len(FONT_LADDER)), key=lambda i: abs(FONT_LADDER[i] - pt_val))
    target_idx = max(0, min(len(FONT_LADDER) - 1, nearest_idx + step))
    return max(min_pt, FONT_LADDER[target_idx])


def is_title_shape(shape, slide_height: int) -> bool:
    if shape.is_placeholder:
        ptype = shape.placeholder_format.type
        if ptype in (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE, PP_PLACEHOLDER.SUBTITLE):
            return True
    # Heuristic for freeform titles: top quarter & large font (>= 24pt)
    if shape.has_text_frame and shape.top < slide_height * 0.28:
        max_pt = 0.0
        for p in shape.text_frame.paragraphs:
            if p.font.size:
                max_pt = max(max_pt, p.font.size.pt)
            for r in p.runs:
                if r.font.size:
                    max_pt = max(max_pt, r.font.size.pt)
        if max_pt >= 24.0:
            return True
    return False


def is_page_number_shape(shape, slide_height: int) -> bool:
    if shape.is_placeholder and shape.placeholder_format.type == PP_PLACEHOLDER.SLIDE_NUMBER:
        return True
    if shape.has_text_frame and shape.top >= slide_height * 0.84:
        txt = shape.text_frame.text.strip()
        if PAGE_NUM_RE.match(txt):
            return True
    return False


def is_footer_shape(shape, slide_height: int, footer_text: str) -> bool:
    if shape.is_placeholder and shape.placeholder_format.type == PP_PLACEHOLDER.FOOTER:
        return True
    if shape.has_text_frame and shape.top >= slide_height * 0.86:
        txt = shape.text_frame.text.strip()
        if txt and not PAGE_NUM_RE.match(txt):
            if footer_text and footer_text in txt:
                return True
            if shape.height <= slide_height * 0.08:
                return True
    return False


def is_bottom_decorative_shape(shape, slide_height: int) -> bool:
    # Thin horizontal strip / gradient line near bottom edge without text
    if shape.top >= slide_height * 0.86 and shape.height <= slide_height * 0.04:
        if not shape.has_text_frame or not shape.text_frame.text.strip():
            return True
    return False


def boxes_overlap(a, b) -> bool:
    return not (
        a["right"] <= b["left"]
        or b["right"] <= a["left"]
        or a["bottom"] <= b["top"]
        or b["bottom"] <= a["top"]
    )


def shape_box(shape) -> dict:
    return {
        "name": shape.name,
        "left": shape.left,
        "top": shape.top,
        "right": shape.left + shape.width,
        "bottom": shape.top + shape.height,
    }


def adjust_text_frame_fonts(tf, body_step: int, body_delta: float | None, min_pt: float, cjk_only: bool) -> int:
    changed = 0
    for p in tf.paragraphs:
        if p.runs:
            for r in p.runs:
                txt = r.text or ""
                if not txt.strip():
                    continue
                if cjk_only and not CJK_RE.search(txt):
                    continue
                cur = r.font.size.pt if r.font.size else (p.font.size.pt if p.font.size else 16.0)
                nxt = step_font_size(cur, body_step, body_delta, min_pt)
                if nxt != cur:
                    r.font.size = Pt(nxt)
                    changed += 1
        elif p.text.strip():
            if cjk_only and not CJK_RE.search(p.text):
                continue
            cur = p.font.size.pt if p.font.size else 16.0
            nxt = step_font_size(cur, body_step, body_delta, min_pt)
            if nxt != cur:
                p.font.size = Pt(nxt)
                changed += 1
    return changed


def patch_charts_on_slide(slide, highlight_rules: list[tuple[str, str]]) -> tuple[int, int]:
    charts_found = 0
    recolored = 0
    for shape in slide.shapes:
        if not shape.has_chart:
            continue
        charts_found += 1
        chart = shape.chart
        for plot in chart.plots:
            cats = [str(c) for c in plot.categories] if plot.categories is not None else []
            for series in plot.series:
                s_name = str(series.name or "")
                for kw, hex_col in highlight_rules:
                    color = rgb(hex_col)
                    if kw in s_name:
                        series.format.fill.solid()
                        series.format.fill.fore_color.rgb = color
                        recolored += 1
                    else:
                        for idx, cat in enumerate(cats):
                            if kw in cat and idx < len(series.points):
                                pt = series.points[idx]
                                pt.format.fill.solid()
                                pt.format.fill.fore_color.rgb = color
                                recolored += 1
    return charts_found, recolored


def apply_footer_safely(slide, slide_w: int, slide_h: int, footer_text: str) -> object:
    # Locate bottom decorative lines and page number shapes to calculate a collision-free band
    page_nums = [sh for sh in slide.shapes if is_page_number_shape(sh, slide_h)]
    deco_lines = [sh for sh in slide.shapes if is_bottom_decorative_shape(sh, slide_h)]
    existing_footers = [sh for sh in slide.shapes if is_footer_shape(sh, slide_h, footer_text)]

    safe_bottom = slide_h - Inches(0.14)
    if deco_lines:
        # Place cleanly above the highest bottom decorative line
        min_deco_top = min(sh.top for sh in deco_lines)
        safe_bottom = min(safe_bottom, min_deco_top - Inches(0.05))

    safe_right = slide_w - Inches(1.8)
    if page_nums:
        min_pn_left = min(sh.left for sh in page_nums)
        safe_right = min(safe_right, min_pn_left - Inches(0.18))

    footer_h = Inches(0.28)
    footer_left = Inches(0.65)
    footer_top = max(int(slide_h * 0.87), int(safe_bottom - footer_h))
    footer_w = max(Inches(3.0), int(safe_right - footer_left))

    if existing_footers:
        fsh = existing_footers[0]
        fsh.left = footer_left
        fsh.top = footer_top
        fsh.width = footer_w
        fsh.height = footer_h
        tf = fsh.text_frame
        p = tf.paragraphs[0]
        font_name = p.runs[0].font.name if p.runs and p.runs[0].font.name else "Microsoft JhengHei"
        font_color = p.runs[0].font.color.rgb if (p.runs and p.runs[0].font.color and p.runs[0].font.color.type == 1) else RGBColor(102, 102, 102)
        p.clear()
        r = p.add_run()
        r.text = footer_text
        r.font.name = font_name
        r.font.size = Pt(10)
        r.font.color.rgb = font_color
        return fsh

    box = slide.shapes.add_textbox(footer_left, footer_top, footer_w, footer_h)
    box.name = "DeckBuilderFooter"
    tf = box.text_frame
    tf.word_wrap = False
    tf.margin_left = Inches(0.02)
    tf.margin_top = Inches(0.01)
    tf.margin_bottom = Inches(0.01)
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.LEFT
    r = p.add_run()
    r.text = footer_text
    r.font.name = "Microsoft JhengHei"
    r.font.size = Pt(10)
    r.font.color.rgb = RGBColor(102, 102, 102)
    return box


def verify_slide_overlaps(slide, slide_idx: int, slide_h: int, footer_shape) -> list[str]:
    issues = []
    if footer_shape is None:
        return issues
    fbox = shape_box(footer_shape)
    for sh in slide.shapes:
        if sh == footer_shape:
            continue
        if is_page_number_shape(sh, slide_h):
            if boxes_overlap(fbox, shape_box(sh)):
                issues.append(f"Slide {slide_idx}: footer overlaps page number ({sh.name})")
        elif is_bottom_decorative_shape(sh, slide_h):
            if boxes_overlap(fbox, shape_box(sh)):
                issues.append(f"Slide {slide_idx}: footer overlaps bottom decorative line ({sh.name})")
    return issues


def main() -> None:
    parser = argparse.ArgumentParser(description="Batch patch an existing .pptx while preserving native editable charts.")
    parser.add_argument("input_pptx", help="Path to source .pptx")
    parser.add_argument("--out", help="Path to save patched .pptx (defaults to <stem>-v2.pptx)")
    parser.add_argument("--body-step", type=int, default=0, help="Step body font size up/down on typography ladder (e.g. -1)")
    parser.add_argument("--body-delta", type=float, default=None, help="Explicit pt delta for body text (overrides --body-step)")
    parser.add_argument("--min-font", type=float, default=10.0, help="Minimum readable font size in pt (default: 10)")
    parser.add_argument("--all-body", action="store_true", help="Adjust all body text, not just CJK runs")
    parser.add_argument("--footer", default="", help="Footer text to apply to applicable content slides")
    parser.add_argument("--keep-page-number", action="store_true", help="Preserve existing page numbers and guard against overlap")
    parser.add_argument("--include-first", action="store_true", help="Also apply footer to slide 1 (cover)")
    parser.add_argument("--skip-last", action="store_true", help="Skip footer on the final slide (back cover)")
    parser.add_argument("--chart-highlight", action="append", default=[], help="Recolor matching series/point: 'keyword:#HEX' (repeatable)")
    parser.add_argument("--check-overlap", action="store_true", help="Run bounding-box overlap & native chart editability checks")
    args = parser.parse_args()

    src = Path(args.input_pptx).resolve()
    if not src.exists():
        print(f"❌ Input PPTX not found: {src}", file=sys.stderr)
        sys.exit(1)

    out_path = Path(args.out).resolve() if args.out else src.with_name(f"{src.stem}-v2{src.suffix}")
    if out_path == src:
        print("❌ Output path must differ from input path to preserve original file.", file=sys.stderr)
        sys.exit(1)

    highlight_rules: list[tuple[str, str]] = []
    for raw_rule in args.chart_highlight:
        if ":" not in raw_rule:
            print(f"❌ Invalid --chart-highlight format '{raw_rule}', expected 'keyword:#HEX'", file=sys.stderr)
            sys.exit(1)
        kw, hex_col = raw_rule.rsplit(":", 1)
        highlight_rules.append((kw.strip(), hex_col.strip()))

    prs = Presentation(str(src))
    slide_w, slide_h = prs.slide_width, prs.slide_height
    total = len(prs.slides)

    runs_adjusted = 0
    footers_applied = 0
    charts_total = 0
    charts_recolored = 0
    overlap_issues: list[str] = []

    for idx, slide in enumerate(prs.slides, start=1):
        # 1. Batch body font adjustment (preserving titles & page numbers)
        if args.body_step != 0 or args.body_delta is not None:
            for sh in slide.shapes:
                if is_title_shape(sh, slide_h) or is_page_number_shape(sh, slide_h):
                    continue
                if sh.has_text_frame:
                    runs_adjusted += adjust_text_frame_fonts(
                        sh.text_frame, args.body_step, args.body_delta, args.min_font, not args.all_body
                    )
                if sh.has_table:
                    for row in sh.table.rows:
                        for cell in row.cells:
                            runs_adjusted += adjust_text_frame_fonts(
                                cell.text_frame, args.body_step, args.body_delta, args.min_font, not args.all_body
                            )

        # 2. Native chart highlighting
        if highlight_rules:
            c_cnt, r_cnt = patch_charts_on_slide(slide, highlight_rules)
            charts_total += c_cnt
            charts_recolored += r_cnt
        else:
            charts_total += sum(1 for sh in slide.shapes if sh.has_chart)

        # 3. Safe footer placement on applicable slides
        footer_sh = None
        if args.footer:
            skip_this = (idx == 1 and not args.include_first) or (idx == total and args.skip_last)
            if not skip_this:
                footer_sh = apply_footer_safely(slide, slide_w, slide_h, args.footer)
                footers_applied += 1

        # 4. Overlap check
        if args.check_overlap:
            overlap_issues.extend(verify_slide_overlaps(slide, idx, slide_h, footer_sh))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_path))

    # Reload verification to guarantee valid OOXML & editable native charts
    reloaded = Presentation(str(out_path))
    editable_charts = 0
    for slide in reloaded.slides:
        for sh in slide.shapes:
            if sh.has_chart:
                _ = sh.chart.chart_type
                _ = len(list(sh.chart.plots[0].series))
                editable_charts += 1

    print(f"✅ Patched PPTX saved: {out_path}")
    print(f"   Slides processed     : {total}")
    print(f"   Body text runs scaled: {runs_adjusted}")
    print(f"   Footers applied      : {footers_applied}")
    print(f"   Native charts verified: {editable_charts} (recolored targets: {charts_recolored})")
    if args.check_overlap:
        if overlap_issues:
            print("⚠️  Overlap issues detected:")
            for issue in overlap_issues:
                print(f"   - {issue}")
            sys.exit(2)
        else:
            print("   Overlap check        : PASS (no footer/page-number/bottom-line collisions)")


if __name__ == "__main__":
    main()
