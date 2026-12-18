#!/usr/bin/env python3
"""
Editable PPTX Exporter for HTML-Deck-builder

Compiles the same <course-dir>/content.md + config/global.yaml + config.yaml
into an editable PowerPoint (.pptx) presentation with:
  - Native editable PowerPoint charts (COLUMN_CLUSTERED / BAR_CLUSTERED)
    supporting keyword/per-row brand color highlighting (e.g. 2025 -> #F38200)
  - Native editable tables, metrics, flows, cards, quizzes, citations, images
  - Optional corporate master inheritance (--template or config/master.pptx)
  - Batch body font scaling (page.body_font_scale) and non-overlapping slide
    footer (footer.slide_text) + page numbers

Usage:
  python export-pptx.py <course-dir> [--template master.pptx] [--out deck.pptx]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


THEMES: dict[str, dict[str, str]] = {
    "modern-magazine": {
        "bg": "#ffffff", "card": "#f4f4f5", "text": "#111111", "dim": "#555555",
        "accent": "#e10600", "accent2": "#111111", "accent3": "#777777", "border": "#d8d8d8",
        "font": "Microsoft JhengHei",
    },
    "dark-cyberpunk": {
        "bg": "#0c0d14", "card": "#161a2b", "text": "#f0f2f5", "dim": "#9aa7ba",
        "accent": "#00f0ff", "accent2": "#ff007f", "accent3": "#a855f7", "border": "#262b40",
        "font": "Microsoft JhengHei",
    },
    "nordic-frost": {
        "bg": "#f4f7f6", "card": "#ffffff", "text": "#1d2d44", "dim": "#5c677d",
        "accent": "#3a86c8", "accent2": "#0f4c81", "accent3": "#7b8e8f", "border": "#d1dbdb",
        "font": "Microsoft JhengHei",
    },
    "forest-retreat": {
        "bg": "#fafaf7", "card": "#e6eeea", "text": "#1b2e26", "dim": "#4f5d56",
        "accent": "#2d6a4f", "accent2": "#1b4332", "accent3": "#52b788", "border": "#d3ddd8",
        "font": "Microsoft JhengHei",
    },
    "warm-terracotta": {
        "bg": "#faf6f0", "card": "#ede3dc", "text": "#2b1a13", "dim": "#665248",
        "accent": "#c97a53", "accent2": "#8c4f2b", "accent3": "#d3a17e", "border": "#e6ddd8",
        "font": "Microsoft JhengHei",
    },
    "royal-navy": {
        "bg": "#0f1a2c", "card": "#16253b", "text": "#e5e9f0", "dim": "#8895b3",
        "accent": "#d4af37", "accent2": "#f3e5ab", "accent3": "#4f93e6", "border": "#1d2f4e",
        "font": "Microsoft JhengHei",
    },
    "sakura-blossom": {
        "bg": "#fffbfb", "card": "#faeaeb", "text": "#331d23", "dim": "#725a60",
        "accent": "#ff758c", "accent2": "#d63447", "accent3": "#f8bbd0", "border": "#f5dedf",
        "font": "Microsoft JhengHei",
    },
    "monochrome-sleek": {
        "bg": "#121212", "card": "#1c1c1c", "text": "#f8f9fa", "dim": "#8a8a8a",
        "accent": "#ffffff", "accent2": "#c0c0c0", "accent3": "#404040", "border": "#2c2c2c",
        "font": "Microsoft JhengHei",
    },
    "sunset-glow": {
        "bg": "#fff9f2", "card": "#f5e7dd", "text": "#22252a", "dim": "#636975",
        "accent": "#f77f00", "accent2": "#d62828", "accent3": "#fcbf49", "border": "#eedacf",
        "font": "Microsoft JhengHei",
    },
    "academic-editorial": {
        "bg": "#fdfbf7", "card": "#f4f0e6", "text": "#2a2a2a", "dim": "#606060",
        "accent": "#8b0000", "accent2": "#1f3a52", "accent3": "#607d8b", "border": "#e6e2da",
        "font": "Microsoft JhengHei",
    },
}


def rgb(hex_str: str) -> RGBColor:
    h = (hex_str or "#111111").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) < 6:
        h = "111111"
    return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


# ─── Minimal YAML parser (mirrors build.mjs, zero extra deps) ───
def unquote(s: str):
    if not s:
        return ""
    s = s.strip()
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    if s == "true":
        return True
    if s == "false":
        return False
    return s


def find_next_non_empty(lines: list[str], start: int, end: int) -> int:
    for i in range(start, end):
        if lines[i].strip() != "" and not lines[i].lstrip().startswith("#"):
            return i
    return end


def skip_block(lines: list[str], start: int, end: int, parent_indent: int) -> int:
    i = start
    while i < end:
        line = lines[i]
        if line.strip() == "" or line.lstrip().startswith("#"):
            i += 1
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent <= parent_indent:
            return i
        i += 1
    return i


def parse_yaml_array(lines: list[str], start: int, end: int, parent_indent: int) -> list:
    result = []
    i = start
    while i < end:
        line = lines[i]
        if line.strip() == "" or line.lstrip().startswith("#"):
            i += 1
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent <= parent_indent:
            break
        trimmed = line.strip()
        if trimmed.startswith("- "):
            content = trimmed[2:].strip()
            kv = re.match(r"^([\w]+):\s*(.*)", content)
            if kv:
                obj = {}
                key, val = kv.group(1), kv.group(2).strip()
                if val == ">":
                    ml = []
                    i += 1
                    while i < end:
                        nl = lines[i]
                        if nl.strip() == "" or nl.lstrip().startswith("#"):
                            i += 1
                            continue
                        if len(nl) - len(nl.lstrip(" ")) <= indent + 2:
                            break
                        ml.append(nl.strip())
                        i += 1
                    obj[key] = " ".join(ml)
                else:
                    obj[key] = unquote(val)
                    i += 1
                while i < end:
                    nl = lines[i]
                    if nl.strip() == "" or nl.lstrip().startswith("#"):
                        i += 1
                        continue
                    ni = len(nl) - len(nl.lstrip(" "))
                    if ni <= indent or nl.strip().startswith("- "):
                        break
                    nkv = re.match(r"^([\w]+):\s*(.*)", nl.strip())
                    if nkv:
                        nk, nv = nkv.group(1), nkv.group(2).strip()
                        if nv == ">":
                            ml = []
                            i += 1
                            while i < end:
                                ll = lines[i]
                                if ll.strip() == "" or ll.lstrip().startswith("#"):
                                    i += 1
                                    continue
                                if len(ll) - len(ll.lstrip(" ")) <= ni:
                                    break
                                ml.append(ll.strip())
                                i += 1
                            obj[nk] = " ".join(ml)
                        else:
                            obj[nk] = unquote(nv)
                            i += 1
                    else:
                        i += 1
                result.append(obj)
            else:
                result.append(unquote(content))
                i += 1
        else:
            i += 1
    return result


def parse_yaml_block(lines: list[str], start: int, end: int, parent_indent: int) -> dict:
    result = {}
    i = start
    while i < end:
        line = lines[i]
        if line.strip() == "" or line.lstrip().startswith("#"):
            i += 1
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent <= parent_indent:
            break
        trimmed = line.strip()
        if trimmed.startswith("- "):
            i += 1
            continue
        kv = re.match(r"^([\w]+):\s*(.*)", trimmed)
        if not kv:
            i += 1
            continue
        key, val = kv.group(1), kv.group(2).strip()
        if val == ">":
            ml = []
            i += 1
            while i < end:
                nl = lines[i]
                if nl.strip() == "" or nl.lstrip().startswith("#"):
                    i += 1
                    continue
                if len(nl) - len(nl.lstrip(" ")) <= indent:
                    break
                ml.append(nl.strip())
                i += 1
            result[key] = " ".join(ml)
            continue

        nxt = find_next_non_empty(lines, i + 1, end)
        if nxt < end and lines[nxt].strip().startswith("- ") and (len(lines[nxt]) - len(lines[nxt].lstrip(" "))) > indent:
            result[key] = parse_yaml_array(lines, i + 1, end, indent)
            i = skip_block(lines, i + 1, end, indent)
            continue

        if val == "":
            if nxt < end and (len(lines[nxt]) - len(lines[nxt].lstrip(" "))) > indent:
                result[key] = parse_yaml_block(lines, i + 1, end, indent)
                i = skip_block(lines, i + 1, end, indent)
                continue

        result[key] = unquote(val)
        i += 1
    return result


def parse_yaml(text: str) -> dict:
    lines = [l.rstrip() for l in text.splitlines()]
    return parse_yaml_block(lines, 0, len(lines), -1)


def deep_merge(base, override):
    if not override:
        return base
    if not base:
        return override
    if not isinstance(base, dict) or not isinstance(override, dict):
        return override
    out = dict(base)
    for k, v in override.items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


# ─── Markdown parser (mirrors build.mjs) ───
def parse_attrs(line: str) -> dict[str, str]:
    return dict(re.findall(r'([\w-]+)="([^"]*)"', line or ""))


def strip_md(text: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", text or "", flags=re.I)
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    return text.strip()


def is_table_sep(line: str) -> bool:
    t = (line or "").strip()
    if "|" not in t:
        return False
    cells = [c.strip() for c in t.strip("|").split("|")]
    return bool(cells) and all(re.match(r"^:?-{3,}:?$", c) for c in cells)


def parse_content(md: str) -> list[dict]:
    lines = md.splitlines()
    sections: list[dict] = []
    current = None
    i = 0
    sec_num = 0

    stop_pat = re.compile(
        r"^(#{1,3} |---\s*$|```(prompt|terminal)|\[flow\b|\[tags\]|\[summary\]|\[bonus\b|> \*\*|\[image-text\b|\[youtube\b|\[video\b|\[button\b|\[metric\b|\[chart\b|\[quiz\b|\[cards\b|\[custom-slide\b|\[source\b|- \[x\]|!\[)",
        re.I,
    )

    while i < len(lines):
        line = lines[i]
        t = line.strip()

        if re.match(r"^---\s*$", t):
            i += 1
            continue

        if line.startswith("# "):
            sec_num += 1
            title = line[2:].strip()
            m = re.match(r"^(.+?)[：:]\s*(.+)", title)
            label, h2 = (m.group(1).strip(), m.group(2).strip()) if m else (title, title)
            current = {"num": sec_num, "label": label, "h2": h2, "lead": "", "blocks": []}
            sections.append(current)
            if i + 1 < len(lines) and lines[i + 1].startswith("> ") and not lines[i + 1].startswith("> **"):
                lead_lines = []
                while i + 1 < len(lines) and lines[i + 1].startswith("> ") and not lines[i + 1].startswith("> **"):
                    i += 1
                    lead_lines.append(lines[i][2:].strip())
                current["lead"] = "\n".join(lead_lines)
            i += 1
            continue

        if line.startswith("## "):
            if current:
                current["blocks"].append({"type": "sub-title", "title": line[3:].strip()})
            i += 1
            continue

        if t.startswith("[custom-slide"):
            attrs = parse_attrs(line)
            if not (t.endswith("]") and attrs.get("src")):
                i += 1
                while i < len(lines) and not lines[i].strip().startswith("[/custom-slide]"):
                    i += 1
            if current:
                current["blocks"].append(
                    {"type": "custom-slide", "src": attrs.get("src", ""), "title": attrs.get("title", "自訂互動頁")}
                )
            i += 1
            continue

        if t.startswith("[source"):
            attrs = parse_attrs(line)
            txt = attrs.get("text", "")
            if not (t.endswith("]") and txt):
                i += 1
                buf = []
                while i < len(lines) and not lines[i].strip().startswith("[/source]"):
                    if lines[i].strip():
                        buf.append(lines[i].strip())
                    i += 1
                txt = txt or " ".join(buf)
            if current and txt:
                current["blocks"].append({"type": "source", "text": txt})
            i += 1
            continue

        if t.startswith("[metric"):
            attrs = parse_attrs(line)
            items = []
            if "value" in attrs:
                items.append(attrs)
                i += 1
            else:
                i += 1
                while i < len(lines) and not lines[i].strip().startswith("[/metric]"):
                    if lines[i].strip().startswith("- "):
                        ia = parse_attrs(lines[i])
                        if "value" in ia:
                            items.append(ia)
                    i += 1
                i += 1
            if current and items:
                current["blocks"].append({"type": "metric", "items": items})
            continue

        if t.startswith("[chart"):
            attrs = parse_attrs(line)
            rows = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("[/chart]"):
                cl = lines[i].strip()
                if cl.startswith("- "):
                    parts = [p.strip() for p in cl[2:].split("|")]
                    if len(parts) >= 2:
                        try:
                            val = float(parts[1].replace(",", ""))
                        except ValueError:
                            val = 0.0
                        note = parts[2] if len(parts) > 2 else ""
                        color = ""
                        for ex in parts[2:]:
                            cm = re.match(r"^color\s*=\s*(#[0-9a-fA-F]{3,8})$", ex, re.I)
                            if cm:
                                color = cm.group(1)
                                if ex == note:
                                    note = ""
                        rows.append({"label": parts[0], "value": val, "raw": parts[1], "note": note, "color": color})
                i += 1
            i += 1
            if current and rows:
                current["blocks"].append(
                    {
                        "type": "chart",
                        "chart_type": attrs.get("type", "bar").lower(),
                        "title": attrs.get("title", ""),
                        "unit": attrs.get("unit", ""),
                        "target": attrs.get("target", ""),
                        "highlight": attrs.get("highlight", ""),
                        "highlight_color": attrs.get("highlight_color") or attrs.get("highlightColor") or "#F38200",
                        "rows": rows,
                    }
                )
            continue

        if t.startswith("[quiz"):
            attrs = parse_attrs(line)
            opts = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("[/quiz]"):
                if lines[i].strip().startswith("- "):
                    opts.append(lines[i].strip()[2:].strip())
                i += 1
            i += 1
            if current and opts:
                current["blocks"].append(
                    {
                        "type": "quiz",
                        "question": attrs.get("question", "隨堂測驗"),
                        "answer": int(attrs.get("answer", "1") or "1"),
                        "explain": attrs.get("explain", ""),
                        "options": opts,
                    }
                )
            continue

        if t.startswith("[cards"):
            cards = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("[/cards]"):
                cl = lines[i].strip()
                if cl.startswith("- "):
                    parts = [p.strip() for p in cl[2:].split("|")]
                    if len(parts) >= 3:
                        cards.append({"title": parts[0], "summary": parts[1], "detail": " | ".join(parts[2:])})
                    elif len(parts) == 2:
                        cards.append({"title": parts[0], "summary": "", "detail": parts[1]})
                i += 1
            i += 1
            if current and cards:
                current["blocks"].append({"type": "cards", "cards": cards})
            continue

        if t.startswith("[flow"):
            steps = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("[/flow]"):
                sm = re.match(r"^\d+\.\s+(.*)", lines[i].strip())
                if sm:
                    raw = sm.group(1).strip()
                    bm = re.match(r"^\[([^\]]+)\]\s*(.*)", raw)
                    branch = ""
                    if bm:
                        branch, raw = bm.group(1).strip(), bm.group(2).strip()
                    dp = [p.strip() for p in raw.split("|")]
                    mp = re.split(r"\s[—–-]\s", dp[0], maxsplit=1)
                    steps.append(
                        {
                            "branch": branch,
                            "title": mp[0].strip(),
                            "desc": mp[1].strip() if len(mp) > 1 else "",
                            "detail": " | ".join(dp[1:]),
                        }
                    )
                i += 1
            i += 1
            if current and steps:
                current["blocks"].append({"type": "flow", "steps": steps})
            continue

        if t.startswith("[tags]"):
            tags = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("[/tags]"):
                tm = re.match(r"^-\s+\[(green|orange|purple|blue)\]\s+(.*)", lines[i].strip())
                if tm:
                    tags.append({"color": tm.group(1), "text": tm.group(2)})
                i += 1
            i += 1
            if current and tags:
                current["blocks"].append({"type": "tags", "tags": tags})
            continue

        if t.startswith("[summary]"):
            items = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("[/summary]"):
                sm = re.match(r"^-\s+(\S+)\s+\*\*(.+?)\*\*\s*\|\s*(.*)", lines[i].strip())
                if sm:
                    items.append({"icon": sm.group(1), "title": sm.group(2), "desc": sm.group(3).strip()})
                i += 1
            i += 1
            if current and items:
                current["blocks"].append({"type": "summary", "items": items})
            continue

        if t.startswith("[youtube") or t.startswith("[video"):
            attrs = parse_attrs(line)
            if current:
                current["blocks"].append({"type": "media", "label": attrs.get("title") or attrs.get("id") or attrs.get("src", "")})
            i += 1
            continue

        if t.startswith("[image-text"):
            i += 1
            img_src = ""
            txt_lines = []
            while i < len(lines) and not lines[i].strip().startswith("[/image-text]"):
                im = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)", lines[i].strip())
                if im and not img_src:
                    img_src = im.group(2)
                elif lines[i].strip():
                    txt_lines.append(lines[i].strip())
                i += 1
            i += 1
            if current:
                current["blocks"].append({"type": "image-text", "src": img_src, "lines": txt_lines})
            continue

        if re.match(r"^!\[([^\]]*)\]\(([^)]+)\)", t) and current:
            im = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)", t)
            current["blocks"].append({"type": "image", "alt": im.group(1), "src": im.group(2)})
            i += 1
            continue

        if i + 1 < len(lines) and "|" in line and is_table_sep(lines[i + 1]) and current:
            headers = [c.strip() for c in line.strip().strip("|").split("|")]
            rows = []
            i += 2
            while i < len(lines) and lines[i].strip() and "|" in lines[i]:
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            current["blocks"].append({"type": "table", "headers": headers, "rows": rows})
            continue

        if line.startswith("### "):
            title = line[4:].strip()
            card = {"type": "card", "title": title, "items": []}
            i += 1
            while i < len(lines):
                cl = lines[i]
                if stop_pat.match(cl.strip()):
                    break
                if i + 1 < len(lines) and "|" in cl and is_table_sep(lines[i + 1]):
                    break
                if cl.strip() == "" and card["items"]:
                    i += 1
                    break
                if cl.startswith("- ") and not cl.startswith("- ["):
                    card["items"].append(strip_md(cl[2:]))
                elif cl.strip():
                    card["items"].append(strip_md(cl))
                i += 1
            if current:
                current["blocks"].append(card)
            continue

        if re.match(r"^```(prompt|terminal)", t, re.I):
            attrs = parse_attrs(line)
            buf = []
            i += 1
            while i < len(lines) and lines[i].strip() != "```":
                buf.append(lines[i])
                i += 1
            i += 1
            if current:
                current["blocks"].append({"type": "prompt", "label": attrs.get("label", "Prompt"), "body": "\n".join(buf)})
            continue

        if line.startswith("> **"):
            tm = re.match(r"^> \*\*(.+?)\*\*\s*(.*)", line)
            title = tm.group(1) if tm else ""
            paras = [tm.group(2).strip()] if (tm and tm.group(2).strip()) else []
            i += 1
            while i < len(lines) and lines[i].startswith(">"):
                c = re.sub(r"^>\s?", "", lines[i]).strip()
                if c:
                    paras.append(strip_md(c))
                i += 1
            if current:
                current["blocks"].append({"type": "insight", "title": title, "lines": paras})
            continue

        if line.startswith("- [x]"):
            items = []
            while i < len(lines) and lines[i].startswith("- [x]"):
                items.append("✓ " + strip_md(lines[i][5:]))
                i += 1
            if current:
                current["blocks"].append({"type": "list", "items": items})
            continue

        if line.startswith("- ") and current:
            items = []
            while i < len(lines) and lines[i].startswith("- ") and not lines[i].startswith("- ["):
                items.append(strip_md(lines[i][2:]))
                i += 1
            current["blocks"].append({"type": "list", "items": items})
            continue

        i += 1

    return sections


def group_slides(sec: dict) -> list[dict]:
    slides = []
    cur = None
    for b in sec["blocks"]:
        if b["type"] == "custom-slide":
            if cur:
                slides.append(cur)
            slides.append({"type": "custom-slide", "title": b["title"], "blocks": [b], "bullets": []})
            cur = None
        elif b["type"] == "card":
            if cur:
                slides.append(cur)
            cur = {"type": "content", "title": b["title"], "bullets": b["items"], "blocks": []}
        elif b["type"] == "sub-title":
            if cur:
                slides.append(cur)
            cur = {"type": "subtitle", "title": b["title"], "bullets": [], "blocks": []}
        else:
            if not cur:
                cur = {"type": "intro", "title": sec["label"], "bullets": [], "blocks": []}
            cur["blocks"].append(b)
    if cur:
        slides.append(cur)
    return slides


def resolve_font_scale(val) -> float:
    if val is None or val == "":
        return 1.0
    s = str(val).strip()
    step_map = {"-2": 0.82, "-1": 0.90, "0": 1.0, "+1": 1.08, "+2": 1.16}
    if s in step_map:
        return step_map[s]
    try:
        n = float(s)
        return max(0.75, 1.0 + n * 0.08) if n < 0 else (n if 0.5 <= n <= 1.8 else 1.0)
    except ValueError:
        return 1.0


def clear_existing_slides(prs: Presentation) -> None:
    sld_id_lst = prs.slides._sldIdLst
    for sld_id in list(sld_id_lst):
        r_id = sld_id.rId
        prs.part.drop_rel(r_id)
        sld_id_lst.remove(sld_id)


def find_blank_layout(prs: Presentation):
    for lay in prs.slide_layouts:
        if "blank" in lay.name.lower() or "空白" in lay.name:
            return lay
    # Fallback to layout with fewest placeholders
    return min(prs.slide_layouts, key=lambda l: len(l.placeholders))


def set_slide_bg(slide, hex_color: str, has_template: bool) -> None:
    if has_template:
        return  # Keep corporate master background untouched
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = rgb(hex_color)


def add_textbox(slide, left, top, width, height, text, font_name, size_pt, color_hex, bold=False, align=PP_ALIGN.LEFT):
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = Inches(0.04)
    tf.margin_right = Inches(0.04)
    tf.margin_top = Inches(0.02)
    tf.margin_bottom = Inches(0.02)
    p = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = text
    run.font.name = font_name
    run.font.size = Pt(size_pt)
    run.font.bold = bold
    run.font.color.rgb = rgb(color_hex)
    return box


def add_content_chrome(slide, theme, nav_label: str, footer_text: str, page_num: int, total_pages: int, has_template: bool):
    # Top section tag
    add_textbox(slide, 0.65, 0.28, 6.0, 0.32, nav_label, theme["font"], 11, theme["dim"], bold=True)
    # Bottom progress bar (only when not using corporate master's own gradient line)
    if not has_template:
        bar_w = max(0.2, 13.333 * (page_num / max(1, total_pages)))
        bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(7.42), Inches(bar_w), Inches(0.08))
        bar.fill.solid()
        bar.fill.fore_color.rgb = rgb(theme["accent"])
        bar.line.fill.background()
    # Non-overlapping slide footer (left) + page number (right), placed safely above bottom line
    if footer_text:
        add_textbox(slide, 0.65, 7.04, 9.8, 0.30, footer_text, theme["font"], 10.5, theme["dim"], bold=False)
    add_textbox(
        slide, 11.4, 7.04, 1.3, 0.30, f"{page_num:02d} / {total_pages:02d}",
        theme["font"], 10.5, theme["dim"], bold=True, align=PP_ALIGN.RIGHT,
    )


def add_native_chart(slide, block: dict, theme: dict, body_scale: float, top_in: float):
    chart_data = CategoryChartData()
    chart_data.categories = [r["label"] for r in block["rows"]]
    series_name = block["title"] or "數值"
    chart_data.add_series(series_name, [r["value"] for r in block["rows"]])

    chart_type = XL_CHART_TYPE.COLUMN_CLUSTERED if block["chart_type"] == "column" else XL_CHART_TYPE.BAR_CLUSTERED
    chart_shape = slide.shapes.add_chart(
        chart_type, Inches(0.65), Inches(top_in), Inches(8.1), Inches(4.45), chart_data
    )
    chart = chart_shape.chart
    chart.has_legend = False
    chart.has_title = bool(block["title"])
    if block["title"]:
        chart.chart_title.text_frame.text = block["title"]
        for p in chart.chart_title.text_frame.paragraphs:
            p.font.name = theme["font"]
            p.font.size = Pt(14)
            p.font.bold = True
            p.font.color.rgb = rgb(theme["text"])

    plot = chart.plots[0]
    plot.has_data_labels = True
    data_labels = plot.data_labels
    data_labels.font.name = theme["font"]
    data_labels.font.size = Pt(round(11 * body_scale))
    data_labels.font.color.rgb = rgb(theme["text"])

    series = plot.series[0]
    series.format.fill.solid()
    series.format.fill.fore_color.rgb = rgb(theme["accent"])

    # Per-point or keyword brand color highlighting (preserves native editable data!)
    hi_kw = block.get("highlight", "")
    hi_col = block.get("highlight_color", "#F38200")
    for idx, row in enumerate(block["rows"]):
        col = row.get("color") or (hi_col if hi_kw and hi_kw in row["label"] else "")
        if col:
            pt = series.points[idx]
            pt.format.fill.solid()
            pt.format.fill.fore_color.rgb = rgb(col)

    # Right-side notes card
    card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(9.0), Inches(top_in), Inches(3.68), Inches(4.45))
    card.fill.solid()
    card.fill.fore_color.rgb = rgb(theme["card"])
    card.line.color.rgb = rgb(theme["border"])
    tf = card.text_frame
    tf.word_wrap = True
    tf.margin_left = Inches(0.2)
    tf.margin_right = Inches(0.2)
    tf.margin_top = Inches(0.2)
    p0 = tf.paragraphs[0]
    r0 = p0.add_run()
    r0.text = "重點數據說明"
    r0.font.name = theme["font"]
    r0.font.size = Pt(14)
    r0.font.bold = True
    r0.font.color.rgb = rgb(theme["accent"])

    for row in block["rows"]:
        p = tf.add_paragraph()
        p.space_before = Pt(8)
        r = p.add_run()
        unit = block.get("unit", "")
        note = f"：{row['note']}" if row.get("note") else ""
        r.text = f"• {row['label']} ({row['raw']}{unit}){note}"
        r.font.name = theme["font"]
        r.font.size = Pt(max(10, round(12.5 * body_scale)))
        r.font.color.rgb = rgb(theme["text"])


def resolve_theme(cfg: dict, course_dir: Path) -> dict:
    key = (cfg.get("page") or {}).get("theme", "modern-magazine")
    if key in THEMES:
        return dict(THEMES[key])
    spec_path = course_dir / "config" / "pptx-master-spec.json"
    if spec_path.exists():
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        c = spec.get("theme", {}).get("colors", {})
        f = spec.get("theme", {}).get("fonts", {})
        return {
            "bg": c.get("lt1", "#ffffff"),
            "card": c.get("lt2", "#f2f2f2"),
            "text": c.get("dk1", "#111111"),
            "dim": "#555555",
            "accent": c.get("accent1", "#e10600"),
            "accent2": c.get("accent2", "#111111"),
            "accent3": c.get("accent3", "#777777"),
            "border": "#d8d8d8",
            "font": f.get("minor", {}).get("ea") or f.get("minor", {}).get("latin") or "Microsoft JhengHei",
        }
    return dict(THEMES["modern-magazine"])


def export_pptx(course_dir: Path, template_path: Path | None, out_path: Path) -> None:
    global_yaml = course_dir / "config" / "global.yaml"
    if not global_yaml.exists():
        raise FileNotFoundError(f"Missing required global config: {global_yaml}")
    cfg = parse_yaml(global_yaml.read_text(encoding="utf-8"))
    course_yaml = course_dir / "config.yaml"
    if course_yaml.exists():
        cfg = deep_merge(cfg, parse_yaml(course_yaml.read_text(encoding="utf-8")))

    content_path = course_dir / "content.md"
    if not content_path.exists():
        raise FileNotFoundError(f"Missing content.md: {content_path}")
    sections = parse_content(content_path.read_text(encoding="utf-8"))

    # Auto-use extracted corporate master if present and no --template override
    if template_path is None:
        default_master = course_dir / "config" / "master.pptx"
        if default_master.exists():
            template_path = default_master

    has_template = template_path is not None and template_path.exists()
    if has_template:
        prs = Presentation(str(template_path))
        clear_existing_slides(prs)
        print(f"   Master template: {template_path}")
    else:
        prs = Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)

    blank = find_blank_layout(prs)
    theme = resolve_theme(cfg, course_dir)
    body_scale = resolve_font_scale((cfg.get("page") or {}).get("body_font_scale"))
    slide_footer = (cfg.get("footer") or {}).get("slide_text", "")
    body_pt = max(10.5, round(17 * body_scale, 1))

    # Pre-count slides for accurate page numbers
    total_pages = 3 + len(sections) + sum(len(group_slides(s)) for s in sections) + 1
    page_num = 0

    # 1. Cover Slide
    page_num += 1
    s = prs.slides.add_slide(blank)
    set_slide_bg(s, theme["bg"], has_template)
    page_cfg = cfg.get("page") or {}
    add_textbox(s, 0.9, 1.3, 6.0, 0.45, str(page_cfg.get("badge", "COURSE DECK")), theme["font"], 13, theme["accent"], bold=True)
    add_textbox(s, 0.9, 1.9, 11.4, 1.8, strip_md(str(page_cfg.get("hero_title") or page_cfg.get("title", ""))), theme["font"], 38, theme["text"], bold=True)
    add_textbox(s, 0.9, 3.9, 10.6, 1.2, strip_md(str(page_cfg.get("subtitle", ""))), theme["font"], body_pt, theme["dim"])
    opening = ((cfg.get("quotes") or {}).get("opening") or {}).get("text", "")
    if opening:
        add_textbox(s, 0.9, 5.4, 11.2, 1.0, strip_md(str(opening)), theme["font"], max(12, body_pt), theme["accent"], bold=True)

    # 2. Instructor Slide
    page_num += 1
    s = prs.slides.add_slide(blank)
    set_slide_bg(s, theme["bg"], has_template)
    inst = cfg.get("instructor") or {}
    add_textbox(s, 0.9, 1.0, 4.0, 0.4, "INSTRUCTOR", theme["font"], 12, theme["accent"], bold=True)
    add_textbox(s, 0.9, 1.5, 11.0, 0.9, str(inst.get("name", "")), theme["font"], 34, theme["text"], bold=True)
    add_textbox(s, 0.9, 2.4, 11.0, 0.6, str(inst.get("tagline", "")), theme["font"], body_pt, theme["dim"])
    add_textbox(s, 0.9, 3.2, 11.0, 1.3, strip_md(str(inst.get("bio", ""))), theme["font"], max(11, round(15 * body_scale, 1)), theme["text"])
    stats = inst.get("stats") or []
    if stats:
        stat_txt = "   |   ".join(strip_md(str(st.get("text", "") if isinstance(st, dict) else st)) for st in stats)
        add_textbox(s, 0.9, 4.8, 11.2, 0.8, stat_txt, theme["font"], max(10.5, round(13 * body_scale, 1)), theme["accent"], bold=True)

    # 3. Agenda Slide
    page_num += 1
    s = prs.slides.add_slide(blank)
    set_slide_bg(s, theme["bg"], has_template)
    add_textbox(s, 0.85, 0.8, 4.0, 0.4, "OVERVIEW", theme["font"], 12, theme["accent"], bold=True)
    add_textbox(s, 0.85, 1.3, 10.0, 0.8, "課程大綱", theme["font"], 36, theme["text"], bold=True)
    cols = min(3, max(1, len(sections)))
    card_w = (11.6 - 0.35 * (cols - 1)) / cols
    for idx, sec in enumerate(sections):
        col_i = idx % cols
        row_i = idx // cols
        x = 0.85 + col_i * (card_w + 0.35)
        y = 2.4 + row_i * 2.15
        box = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(card_w), Inches(1.85))
        box.fill.solid()
        box.fill.fore_color.rgb = rgb(theme["card"])
        box.line.color.rgb = rgb(theme["border"])
        tf = box.text_frame
        tf.word_wrap = True
        tf.margin_left = Inches(0.2)
        tf.margin_right = Inches(0.2)
        tf.margin_top = Inches(0.18)
        p = tf.paragraphs[0]
        r = p.add_run()
        r.text = f"CHAPTER {idx + 1:02d}"
        r.font.name = theme["font"]
        r.font.size = Pt(11)
        r.font.bold = True
        r.font.color.rgb = rgb(theme["accent"])
        p2 = tf.add_paragraph()
        p2.space_before = Pt(6)
        r2 = p2.add_run()
        r2.text = sec["label"]
        r2.font.name = theme["font"]
        r2.font.size = Pt(17)
        r2.font.bold = True
        r2.font.color.rgb = rgb(theme["text"])
        if sec["lead"]:
            p3 = tf.add_paragraph()
            p3.space_before = Pt(5)
            r3 = p3.add_run()
            r3.text = strip_md(sec["lead"])[:60]
            r3.font.name = theme["font"]
            r3.font.size = Pt(max(10, round(12.5 * body_scale, 1)))
            r3.font.color.rgb = rgb(theme["dim"])

    # 4. Sections & Content Slides
    for sec_idx, sec in enumerate(sections):
        # Transition Slide
        page_num += 1
        s = prs.slides.add_slide(blank)
        set_slide_bg(s, theme["bg"], has_template)
        accent_bar = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.9), Inches(2.2), Inches(0.12), Inches(2.6))
        accent_bar.fill.solid()
        accent_bar.fill.fore_color.rgb = rgb(theme["accent"])
        accent_bar.line.fill.background()
        add_textbox(s, 1.3, 2.25, 4.0, 0.4, f"CHAPTER {sec_idx + 1:02d}", theme["font"], 13, theme["accent"], bold=True)
        add_textbox(s, 1.3, 2.75, 10.8, 1.1, sec["h2"], theme["font"], 36, theme["text"], bold=True)
        if sec["lead"]:
            add_textbox(s, 1.3, 3.95, 10.5, 1.1, strip_md(sec["lead"]), theme["font"], body_pt, theme["dim"])

        for sl in group_slides(sec):
            page_num += 1
            s = prs.slides.add_slide(blank)
            set_slide_bg(s, theme["bg"], has_template)
            add_content_chrome(s, theme, sec["label"], slide_footer, page_num, total_pages, has_template)

            if sl["type"] == "custom-slide":
                b = sl["blocks"][0]
                add_textbox(s, 0.65, 0.85, 11.8, 0.9, b["title"], theme["font"], 30, theme["text"], bold=True)
                card = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.65), Inches(2.0), Inches(12.0), Inches(4.5))
                card.fill.solid()
                card.fill.fore_color.rgb = rgb(theme["card"])
                card.line.color.rgb = rgb(theme["accent"])
                tf = card.text_frame
                tf.word_wrap = True
                tf.vertical_anchor = MSO_ANCHOR.MIDDLE
                p = tf.paragraphs[0]
                p.alignment = PP_ALIGN.CENTER
                r = p.add_run()
                r.text = f"[自訂互動 HTML 頁：{b['src'] or 'inline'}]\n此頁包含高度互動網頁元件，簡報播放時請開啟對應 HTML 簡報或於此貼入截圖。"
                r.font.name = theme["font"]
                r.font.size = Pt(body_pt)
                r.font.color.rgb = rgb(theme["dim"])
                continue

            add_textbox(s, 0.65, 0.72, 12.0, 0.85, strip_md(sl["title"]), theme["font"], 28, theme["text"], bold=True)
            cur_y = 1.72

            if sl["bullets"]:
                box = s.shapes.add_textbox(Inches(0.65), Inches(cur_y), Inches(12.0), Inches(min(2.2, 0.48 * len(sl["bullets"]) + 0.3)))
                tf = box.text_frame
                tf.word_wrap = True
                for b_idx, item in enumerate(sl["bullets"]):
                    p = tf.paragraphs[0] if b_idx == 0 else tf.add_paragraph()
                    p.space_after = Pt(6)
                    r = p.add_run()
                    r.text = f"• {item}"
                    r.font.name = theme["font"]
                    r.font.size = Pt(body_pt)
                    r.font.color.rgb = rgb(theme["text"])
                cur_y += min(2.2, 0.48 * len(sl["bullets"]) + 0.35)

            for b in sl["blocks"]:
                btype = b["type"]
                if btype == "chart":
                    add_native_chart(s, b, theme, body_scale, cur_y)
                    cur_y += 4.6
                elif btype == "metric":
                    items = b["items"]
                    mw = (12.0 - 0.3 * (len(items) - 1)) / max(1, len(items))
                    for m_idx, m in enumerate(items):
                        mx = 0.65 + m_idx * (mw + 0.3)
                        card = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(mx), Inches(cur_y), Inches(mw), Inches(3.8))
                        card.fill.solid()
                        card.fill.fore_color.rgb = rgb(theme["card"])
                        card.line.color.rgb = rgb(theme["accent"])
                        tf = card.text_frame
                        tf.word_wrap = True
                        tf.margin_left = Inches(0.3)
                        tf.margin_top = Inches(0.3)
                        p = tf.paragraphs[0]
                        r = p.add_run()
                        r.text = m.get("label", "")
                        r.font.name = theme["font"]
                        r.font.size = Pt(16)
                        r.font.bold = True
                        r.font.color.rgb = rgb(theme["dim"])
                        p2 = tf.add_paragraph()
                        p2.space_before = Pt(14)
                        r2 = p2.add_run()
                        r2.text = f"{m.get('value', '')} {m.get('unit', '')}".strip()
                        r2.font.name = theme["font"]
                        r2.font.size = Pt(54 if len(items) == 1 else 38)
                        r2.font.bold = True
                        r2.font.color.rgb = rgb(theme["accent"])
                        if m.get("delta") or m.get("sub"):
                            p3 = tf.add_paragraph()
                            p3.space_before = Pt(12)
                            r3 = p3.add_run()
                            r3.text = " · ".join(x for x in (m.get("delta", ""), strip_md(m.get("sub", ""))) if x)
                            r3.font.name = theme["font"]
                            r3.font.size = Pt(body_pt)
                            r3.font.color.rgb = rgb(theme["text"])
                    cur_y += 4.0
                elif btype == "flow":
                    steps = b["steps"]
                    sw = (12.0 - 0.22 * (len(steps) - 1)) / max(1, len(steps))
                    for st_idx, st in enumerate(steps):
                        sx = 0.65 + st_idx * (sw + 0.22)
                        card = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(sx), Inches(cur_y), Inches(sw), Inches(3.7))
                        card.fill.solid()
                        card.fill.fore_color.rgb = rgb(theme["card"])
                        card.line.color.rgb = rgb(theme["border"])
                        tf = card.text_frame
                        tf.word_wrap = True
                        tf.margin_left = Inches(0.16)
                        tf.margin_right = Inches(0.16)
                        tf.margin_top = Inches(0.18)
                        p = tf.paragraphs[0]
                        r = p.add_run()
                        br = f" [{st['branch']}]" if st["branch"] else ""
                        r.text = f"{st_idx + 1:02d}{br}"
                        r.font.name = theme["font"]
                        r.font.size = Pt(12)
                        r.font.bold = True
                        r.font.color.rgb = rgb(theme["accent"])
                        p2 = tf.add_paragraph()
                        p2.space_before = Pt(6)
                        r2 = p2.add_run()
                        r2.text = strip_md(st["title"])
                        r2.font.name = theme["font"]
                        r2.font.size = Pt(16)
                        r2.font.bold = True
                        r2.font.color.rgb = rgb(theme["text"])
                        desc = strip_md(st["detail"] or st["desc"])
                        if desc:
                            p3 = tf.add_paragraph()
                            p3.space_before = Pt(6)
                            r3 = p3.add_run()
                            r3.text = desc
                            r3.font.name = theme["font"]
                            r3.font.size = Pt(max(10, round(13 * body_scale, 1)))
                            r3.font.color.rgb = rgb(theme["dim"])
                    cur_y += 3.9
                elif btype in ("cards", "summary"):
                    items = b["cards"] if btype == "cards" else b["items"]
                    cw = (12.0 - 0.25 * (len(items) - 1)) / max(1, len(items))
                    for c_idx, it in enumerate(items):
                        cx = 0.65 + c_idx * (cw + 0.25)
                        card = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(cx), Inches(cur_y), Inches(cw), Inches(3.8))
                        card.fill.solid()
                        card.fill.fore_color.rgb = rgb(theme["card"])
                        card.line.color.rgb = rgb(theme["border"])
                        tf = card.text_frame
                        tf.word_wrap = True
                        tf.margin_left = Inches(0.2)
                        tf.margin_right = Inches(0.2)
                        tf.margin_top = Inches(0.2)
                        p = tf.paragraphs[0]
                        r = p.add_run()
                        prefix = (it.get("icon", "") + " ").strip()
                        r.text = f"{prefix} {strip_md(it['title'])}".strip()
                        r.font.name = theme["font"]
                        r.font.size = Pt(18)
                        r.font.bold = True
                        r.font.color.rgb = rgb(theme["accent"])
                        body_txt = strip_md(it.get("detail") or it.get("desc") or it.get("summary", ""))
                        if body_txt:
                            p2 = tf.add_paragraph()
                            p2.space_before = Pt(10)
                            r2 = p2.add_run()
                            r2.text = body_txt
                            r2.font.name = theme["font"]
                            r2.font.size = Pt(max(10.5, round(14.5 * body_scale, 1)))
                            r2.font.color.rgb = rgb(theme["text"])
                    cur_y += 4.0
                elif btype == "table":
                    rows_n = len(b["rows"]) + 1
                    cols_n = len(b["headers"])
                    tbl_h = min(4.5, 0.52 * rows_n + 0.2)
                    tbl = s.shapes.add_table(rows_n, cols_n, Inches(0.65), Inches(cur_y), Inches(12.0), Inches(tbl_h)).table
                    for ci, htxt in enumerate(b["headers"]):
                        cell = tbl.cell(0, ci)
                        cell.fill.solid()
                        cell.fill.fore_color.rgb = rgb(theme["accent"])
                        p = cell.text_frame.paragraphs[0]
                        r = p.add_run()
                        r.text = strip_md(htxt)
                        r.font.name = theme["font"]
                        r.font.size = Pt(13)
                        r.font.bold = True
                        r.font.color.rgb = RGBColor(255, 255, 255)
                    for ri, row in enumerate(b["rows"], start=1):
                        for ci in range(cols_n):
                            cell = tbl.cell(ri, ci)
                            cell.fill.solid()
                            cell.fill.fore_color.rgb = rgb(theme["card"] if ri % 2 == 1 else theme["bg"])
                            p = cell.text_frame.paragraphs[0]
                            r = p.add_run()
                            r.text = strip_md(row[ci] if ci < len(row) else "")
                            r.font.name = theme["font"]
                            r.font.size = Pt(max(10, round(13.5 * body_scale, 1)))
                            r.font.color.rgb = rgb(theme["text"])
                    cur_y += tbl_h + 0.25
                elif btype == "quiz":
                    add_textbox(s, 0.65, cur_y, 12.0, 0.65, "Q: " + strip_md(b["question"]), theme["font"], 19, theme["accent"], bold=True)
                    cur_y += 0.75
                    for oi, opt in enumerate(b["options"], start=1):
                        mark = " (正解)" if oi == b["answer"] else ""
                        add_textbox(s, 0.9, cur_y, 11.4, 0.48, f"{chr(64 + oi)}. {strip_md(opt)}{mark}", theme["font"], body_pt, theme["text"], bold=(oi == b["answer"]))
                        cur_y += 0.55
                    if b.get("explain"):
                        add_textbox(s, 0.65, cur_y + 0.15, 12.0, 0.85, "解析：" + strip_md(b["explain"]), theme["font"], max(10.5, round(14 * body_scale, 1)), theme["dim"])
                        cur_y += 1.0
                elif btype == "prompt":
                    card = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.65), Inches(cur_y), Inches(12.0), Inches(1.45))
                    card.fill.solid()
                    card.fill.fore_color.rgb = RGBColor(30, 30, 30)
                    card.line.color.rgb = rgb(theme["border"])
                    tf = card.text_frame
                    tf.word_wrap = True
                    tf.margin_left = Inches(0.2)
                    tf.margin_top = Inches(0.14)
                    p = tf.paragraphs[0]
                    r = p.add_run()
                    r.text = f"[{b['label']}]\n{b['body']}"
                    r.font.name = "Consolas"
                    r.font.size = Pt(max(10, round(13 * body_scale, 1)))
                    r.font.color.rgb = RGBColor(212, 212, 212)
                    cur_y += 1.6
                elif btype == "insight":
                    card = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.65), Inches(cur_y), Inches(12.0), Inches(1.4))
                    card.fill.solid()
                    card.fill.fore_color.rgb = rgb(theme["card"])
                    card.line.color.rgb = rgb(theme["accent"])
                    tf = card.text_frame
                    tf.word_wrap = True
                    tf.margin_left = Inches(0.22)
                    tf.margin_top = Inches(0.14)
                    p = tf.paragraphs[0]
                    r = p.add_run()
                    r.text = f"{b['title']}\n" + "\n".join(b["lines"])
                    r.font.name = theme["font"]
                    r.font.size = Pt(max(10.5, round(14 * body_scale, 1)))
                    r.font.color.rgb = rgb(theme["text"])
                    cur_y += 1.55
                elif btype == "tags":
                    txt = "   •   ".join(t["text"] for t in b["tags"])
                    add_textbox(s, 0.65, cur_y, 12.0, 0.6, txt, theme["font"], max(10.5, round(14 * body_scale, 1)), theme["accent"], bold=True)
                    cur_y += 0.65
                elif btype == "list":
                    add_textbox(s, 0.65, cur_y, 12.0, 1.8, "\n".join(f"• {x}" for x in b["items"]), theme["font"], body_pt, theme["text"])
                    cur_y += 1.8
                elif btype == "source":
                    add_textbox(s, 0.65, 6.52, 12.0, 0.36, "SOURCE: " + strip_md(b["text"]), theme["font"], 10.5, theme["dim"])
                elif btype == "image" and b.get("src"):
                    img_path = (course_dir / b["src"]).resolve()
                    if img_path.exists() and img_path.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif"}:
                        s.shapes.add_picture(str(img_path), Inches(0.65), Inches(cur_y), height=Inches(3.6))
                        cur_y += 3.8
                elif btype == "media":
                    add_textbox(s, 0.65, cur_y, 12.0, 0.8, f"🎬 媒體內容：{b['label']}", theme["font"], body_pt, theme["accent"], bold=True)
                    cur_y += 0.9

    # 5. Back Cover Slide
    page_num += 1
    s = prs.slides.add_slide(blank)
    set_slide_bg(s, theme["bg"], has_template)
    add_textbox(s, 1.0, 2.5, 11.3, 1.4, "簡報結束  ·  恭請講評", theme["font"], 44, theme["text"], bold=True, align=PP_ALIGN.CENTER)
    cta = (cfg.get("footer") or {}).get("cta", "")
    if cta:
        add_textbox(s, 1.2, 4.4, 10.9, 0.8, str(cta), theme["font"], body_pt, theme["dim"], align=PP_ALIGN.CENTER)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_path))
    print(f"✅ Editable PPTX Exported: {out_path}")
    print(f"   Slides: {len(prs.slides)} · Body font scale: {body_scale:.2f}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Export HTML-Deck-builder course into editable PPTX.")
    parser.add_argument("course_dir", help="Path to course directory (e.g. example)")
    parser.add_argument("--template", help="Optional corporate .pptx master template")
    parser.add_argument("--out", help="Output .pptx path (defaults to <course-dir>/deck.pptx)")
    args = parser.parse_args()

    course_dir = Path(args.course_dir).resolve()
    template_path = Path(args.template).resolve() if args.template else None
    out_path = Path(args.out).resolve() if args.out else (course_dir / "deck.pptx")

    export_pptx(course_dir, template_path, out_path)


if __name__ == "__main__":
    main()
