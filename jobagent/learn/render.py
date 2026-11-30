"""Turn a Lesson into an illustrated PDF: diagrams drawn as SVG by code, text from Markdown, printed by Chromium."""

from __future__ import annotations

from html import escape
from pathlib import Path

from markdown_it import MarkdownIt
from markupsafe import Markup

from .lesson import Diagram, Lesson

MD = MarkdownIt("commonmark", {"html": False}).enable("table")  # html off: lesson text can't inject markup
COLORS = [("#e8f0fe", "#1a56db"), ("#f3e8fd", "#7e22ce"), ("#e6f4ea", "#137333"), ("#fef3e2", "#c2410c"),
          ("#e0f2f1", "#00695c"), ("#fde8e8", "#c81e1e")]
LEVEL = {"basic": "🟢 Basic", "intermediate": "🟡 Intermediate", "advanced": "🔴 Advanced"}
FONT = "font-family:'Source Sans 3',Helvetica,Arial,sans-serif"


def md(text: str | None) -> Markup:
    return Markup(MD.render(text or ""))


def _wrap(text: str, width: int) -> list[str]:
    out, line = [], ""
    for w in text.split():
        if len(line) + len(w) + 1 > width and line:
            out.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    return out + [line] if line else out


def _label(x: float, y: float, text: str, size: int, color: str, weight: int, width: int) -> str:
    lines = _wrap(text, max(6, int(width / (size * 0.55))))[:3]
    start = y - (len(lines) - 1) * size * 0.6
    return "".join(f'<text x="{x}" y="{start + i * size * 1.2:.0f}" text-anchor="middle" font-size="{size}" '
                   f'font-weight="{weight}" fill="{color}" style="{FONT}">{escape(t)}</text>'
                   for i, t in enumerate(lines))


def _arrow_defs() -> str:
    return ('<defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
            'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#475569"/></marker></defs>')


def steps_svg(d: Diagram, width: int = 900) -> str:
    nodes = d.nodes[:8]
    per_row = min(4, max(1, len(nodes)))
    gap, bw, bh = 40, (width - 20 - 40 * (per_row - 1)) / per_row, 96
    rows = (len(nodes) + per_row - 1) // per_row
    h = rows * (bh + 40) + 10
    out = [f'<svg viewBox="0 0 {width} {h}" xmlns="http://www.w3.org/2000/svg">', _arrow_defs()]
    pos = []
    for i, n in enumerate(nodes):
        r, c = divmod(i, per_row)
        x, y = 10 + c * (bw + gap), 10 + r * (bh + 40)
        pos.append((x, y))
        fill, stroke = COLORS[i % len(COLORS)]
        out.append(f'<rect x="{x:.0f}" y="{y}" width="{bw:.0f}" height="{bh}" rx="12" fill="{fill}" stroke="{stroke}" '
                   f'stroke-width="2"/>')
        out.append(f'<circle cx="{x + 18:.0f}" cy="{y + 18}" r="11" fill="{stroke}"/>'
                   f'<text x="{x + 18:.0f}" y="{y + 23}" text-anchor="middle" font-size="13" font-weight="700" '
                   f'fill="#fff" style="{FONT}">{i + 1}</text>')
        out.append(_label(x + bw / 2, y + 40, n.label, 16, stroke, 700, int(bw - 20)))
        if n.detail:
            out.append(_label(x + bw / 2, y + 74, n.detail, 12, "#334155", 400, int(bw - 16)))
    for i in range(len(pos) - 1):
        (x1, y1), (x2, y2) = pos[i], pos[i + 1]
        if y1 == y2:
            out.append(f'<line x1="{x1 + bw:.0f}" y1="{y1 + bh / 2:.0f}" x2="{x2 - 4:.0f}" y2="{y2 + bh / 2:.0f}" '
                       f'stroke="#475569" stroke-width="2" marker-end="url(#ar)"/>')
        else:  # down to the next row
            out.append(f'<path d="M{x1 + bw / 2:.0f},{y1 + bh} V{y1 + bh + 20} H{x2 + bw / 2:.0f} V{y2 - 4}" fill="none" '
                       f'stroke="#475569" stroke-width="2" marker-end="url(#ar)"/>')
    return "".join(out) + "</svg>"


def layers_svg(d: Diagram, width: int = 900) -> str:
    nodes = d.nodes[:6]
    bh, gap = 70, 26
    h = len(nodes) * (bh + gap) + 10
    out = [f'<svg viewBox="0 0 {width} {h}" xmlns="http://www.w3.org/2000/svg">', _arrow_defs()]
    for i, n in enumerate(nodes):
        y = 10 + i * (bh + gap)
        inset = i * 20
        fill, stroke = COLORS[i % len(COLORS)]
        out.append(f'<rect x="{60 + inset}" y="{y}" width="{width - 120 - 2 * inset}" height="{bh}" rx="12" '
                   f'fill="{fill}" stroke="{stroke}" stroke-width="2"/>')
        out.append(_label(width / 2, y + (28 if n.detail else 42), n.label, 17, stroke, 700, width - 200))
        if n.detail:
            out.append(_label(width / 2, y + 54, n.detail, 13, "#334155", 400, width - 220))
        if i < len(nodes) - 1:
            out.append(f'<line x1="{width / 2}" y1="{y + bh}" x2="{width / 2}" y2="{y + bh + gap - 4}" '
                       f'stroke="#475569" stroke-width="2" marker-end="url(#ar)"/>')
    return "".join(out) + "</svg>"


def sequence_svg(d: Diagram, width: int = 900) -> str:
    actors = d.actors[:4]
    msgs = [m for m in d.messages[:9] if max(m.from_actor, m.to_actor) < len(actors)]
    step, top = 44, 70
    h = top + len(msgs) * step + 30
    xs = [width * (i + 0.5) / len(actors) for i in range(len(actors))]
    out = [f'<svg viewBox="0 0 {width} {h}" xmlns="http://www.w3.org/2000/svg">', _arrow_defs()]
    for i, (a, x) in enumerate(zip(actors, xs)):
        fill, stroke = COLORS[i % len(COLORS)]
        out.append(f'<rect x="{x - 95:.0f}" y="8" width="190" height="44" rx="10" fill="{fill}" stroke="{stroke}" '
                   f'stroke-width="2"/>' + _label(x, 36, a, 15, stroke, 700, 180))
        out.append(f'<line x1="{x:.0f}" y1="52" x2="{x:.0f}" y2="{h - 10}" stroke="{stroke}" stroke-dasharray="5,5"/>')
    for j, m in enumerate(msgs):
        y = top + j * step + 10
        x1, x2 = xs[m.from_actor], xs[m.to_actor]
        if m.from_actor == m.to_actor:
            out.append(f'<path d="M{x1:.0f},{y - 8} h40 v16 h-36" fill="none" stroke="#475569" stroke-width="2" '
                       f'marker-end="url(#ar)"/>')
            out.append(f'<text x="{x1 + 48:.0f}" y="{y + 4}" font-size="13" fill="#0f172a" style="{FONT}">'
                       f'{escape(m.text)}</text>')
            continue
        end = x2 - 6 if x2 > x1 else x2 + 6
        out.append(f'<line x1="{x1:.0f}" y1="{y}" x2="{end:.0f}" y2="{y}" stroke="#475569" stroke-width="2" '
                   f'marker-end="url(#ar)"/>')
        out.append(f'<text x="{(x1 + x2) / 2:.0f}" y="{y - 7}" text-anchor="middle" font-size="13" fill="#0f172a" '
                   f'style="{FONT}">{escape(m.text)}</text>')
    return "".join(out) + "</svg>"


def compare_html(d: Diagram) -> str:
    head = "".join(f"<th>{escape(c)}</th>" for c in d.columns)
    body = "".join("<tr>" + "".join(f"<td>{escape(c)}</td>" for c in r) + "</tr>" for r in d.rows)
    return f'<table class="compare"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def diagram_html(d: Diagram | None) -> Markup:
    if d is None:
        return Markup("")
    body = {"steps": steps_svg, "layers": layers_svg, "sequence": sequence_svg}.get(d.kind)
    inner = body(d) if body and (d.nodes or d.actors) else compare_html(d) if d.kind == "compare" else ""
    if not inner:
        return Markup("")
    return Markup(f'<figure class="fig">{inner}<figcaption>{escape(d.caption)}</figcaption></figure>')


def css_text(text: str) -> Markup:
    """Text safe inside a CSS content: "..." string (the page footer): no quotes, backslashes or tags."""
    import re

    return Markup(re.sub(r'[\\"<>]', "", text).replace("'", "\u2019"))


def lesson_data(lesson: Lesson, day: int, total: int, plan: dict, date_text: str) -> dict:
    return {"l": lesson, "day": day, "total": total, "plan": plan, "date": date_text, "md": md,
            "diagram": diagram_html, "level": LEVEL, "footer": css_text(f"Day {day} · {lesson.title}")}


def render_pdf(lesson: Lesson, day: int, total: int, plan: dict, date_text: str, templates_dir: Path) -> bytes:
    from ..tailor.render import Renderer

    with Renderer(templates_dir) as r:
        return r.pdf("lesson.html.j2", lesson_data(lesson, day, total, plan, date_text))
