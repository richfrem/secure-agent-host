"""Render a self-contained, CSP-hash-locked HTML snapshot for Digital Brain.

Purpose:
    Transform partition records into an editorial HTML report using assets/page_template.html.
Usage Examples:
    Called by knowledge.py page() to write view.html.
Key Input Dependencies:
    Python standard library (base64, hashlib, html, pathlib, re) and assets/page_template.html.
Key Functions:
    load_template() - Read the HTML page template from assets.
    _script_hash() - Compute the base64 SHA-256 hash of the static inline filter script.
    title_for() - Derive record kind and human-readable title.
    format_inline() - Format bold and inline code on already-escaped text.
    _render_source_card() - Render one fenced web source block safely.
    _consume_quote() - Collect consecutive blockquote lines into a warning banner.
    _consume_fenced() - Collect one fenced code block and advance the line index.
    _render_report_lines() - Convert structured research report markdown into HTML.
    render_body() - Render an idea or research report body safely.
    _render_relations() - Render owner aliases and internal record link chips.
    _render_decisions() - Render the chronological decision history panel.
    _render_provenance() - Render collapsible provenance and hash details.
    render_card() - Build the sidebar item and main card HTML for one record.
    _render_sidebar() - Group sidebar links into Ideas and Research Reports.
    build_page() - Assemble the complete standalone HTML document.
"""
from __future__ import annotations

import base64
import hashlib
import re
from html import escape
from pathlib import Path

TEMPLATE_PATH = Path(__file__).resolve().parents[1] / "assets" / "page_template.html"


def load_template() -> str:
    """Read the standalone HTML template from assets.

    Returns:
        The UTF-8 contents of assets/page_template.html.
    """
    return TEMPLATE_PATH.read_text(encoding="utf-8")


# Hash the exact inline script body so CSP allows only this static filter script.
def _script_hash(template: str) -> str:
    """Compute the base64 SHA-256 digest of the static inline script in the template.

    Args:
        template: Raw HTML template string containing the static <script> block.

    Returns:
        Base64-encoded SHA-256 digest string.
    """
    _, opening, rest = template.partition("<script>")
    body, closing, _ = rest.partition("</script>")
    if not opening or not closing or template.lower().count("<script") != 1:
        raise ValueError("template must hold exactly one static inline filter script")
    digest = hashlib.sha256(body.encode("utf-8")).digest()
    return base64.b64encode(digest).decode("ascii")


# Reports start with '# Research: '; ideas use their first non-empty line.
def title_for(item: dict) -> tuple[str, str]:
    """Return the record kind and a human-readable title.

    Args:
        item: Record dictionary from brain.show().

    Returns:
        A tuple of (kind, title) where kind is 'report' or 'idea'.
    """
    text = item.get("text", "")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    first = lines[0] if lines else item.get("source_id", "Untitled")
    if text.startswith("# Research: "):
        return "report", first.removeprefix("# Research: ").strip() or "Untitled Research"
    trimmed = first if len(first) <= 90 else f"{first[:87].rstrip()}..."
    return "idea", trimmed


def format_inline(escaped: str) -> str:
    """Format markdown bold and inline code on already HTML-escaped text.

    Args:
        escaped: Text that has already passed through html.escape().

    Returns:
        HTML string with <code> and <strong> tags applied safely.
    """
    formatted = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", escaped)
    return re.sub(r"\*\*([^*\n]+)\*\*", r"<strong>\1</strong>", formatted)


# URLs are always rendered as inert plain text, never clickable untrusted schemes.
def _render_source_card(block: list[str]) -> str:
    """Render one fenced source block as a structured source card.

    Args:
        block: Lines inside a fenced text block.

    Returns:
        Safe HTML for a .source-card element.
    """
    if len(block) >= 2 and block[1].strip():
        title = escape(block[0].strip())
        url = escape(block[1].strip())
        snippet = escape("\n".join(block[2:]).strip())
        return (
            '<div class="source-card">'
            f'<div class="source-title">{title}</div>'
            f'<div class="source-url">{url}</div>'
            f'<pre class="source-snippet">{snippet}</pre>'
            "</div>"
        )
    raw = escape("\n".join(block).strip())
    return f'<div class="source-card"><pre class="source-snippet">{raw}</pre></div>'


def _consume_quote(lines: list[str], start: int) -> tuple[str, int]:
    """Collect consecutive blockquote lines into an untrusted-content callout banner.

    Args:
        lines: All lines of the report body.
        start: Index of the first blockquote line.

    Returns:
        Tuple of (banner_html, next_line_index).
    """
    parts, idx = [], start
    while idx < len(lines) and lines[idx].startswith("> "):
        parts.append(format_inline(escape(lines[idx][2:].strip())))
        idx += 1
    return f'<div class="untrusted-banner" role="note">{" ".join(parts)}</div>', idx


def _consume_fenced(lines: list[str], start: int) -> tuple[str, int]:
    """Collect one fenced block starting at a triple-backtick line.

    Args:
        lines: All lines of the report body.
        start: Index of the opening fence line.

    Returns:
        Tuple of (source_card_html, next_line_index).
    """
    block, idx = [], start + 1
    while idx < len(lines) and not lines[idx].startswith("```"):
        block.append(lines[idx])
        idx += 1
    if idx < len(lines):
        idx += 1
    return _render_source_card(block), idx


# Every line of untrusted report content is escaped before wrapping in safe HTML tags.
def _render_report_lines(lines: list[str]) -> str:
    """Convert structured research report lines into safe HTML blocks.

    Args:
        lines: Lines of a '# Research: ' markdown report.

    Returns:
        Concatenated HTML blocks for the report body.
    """
    if lines and lines[0].startswith("# Research: "):
        lines = lines[1:]
    out, idx = [], 0
    while idx < len(lines):
        line = lines[idx]
        if not line.strip():
            idx += 1
        elif line.startswith("> "):
            html_part, idx = _consume_quote(lines, idx)
            out.append(html_part)
        elif line.startswith("```"):
            html_part, idx = _consume_fenced(lines, idx)
            out.append(html_part)
        elif line.startswith("## "):
            out.append(f'<h3 class="source-heading">{format_inline(escape(line[3:].strip()))}</h3>')
            idx += 1
        elif line.startswith("**Saved:**"):
            out.append(f'<p class="report-meta">{format_inline(escape(line.strip()))}</p>')
            idx += 1
        else:
            out.append(f'<p class="report-prose">{format_inline(escape(line))}</p>')
            idx += 1
    return "".join(out)


def render_body(text: str, kind: str) -> str:
    """Render an idea or research report body with strict HTML escaping.

    Args:
        text: Raw record text.
        kind: Either 'report' or 'idea'.

    Returns:
        Safe HTML string for the card body.
    """
    if kind == "report":
        return _render_report_lines(text.splitlines())
    return f'<div class="idea-body">{format_inline(escape(text))}</div>'


# Only links whose target is also visible in this partition are rendered as clickable anchors.
def _render_relations(item: dict, visible: set[str]) -> str:
    """Render owner aliases and internal relationship chips.

    Args:
        item: Record dictionary from brain.show().
        visible: Set of record IDs present in this partition snapshot.

    Returns:
        HTML for the relations row, or an empty string if none exist.
    """
    key = item["id"]
    aliases = [f'<span class="chip">{escape(a)}</span>' for a in item.get("aliases", [])]
    links = [
        f'<a class="chip" href="#{escape(link["target"])}">{escape(link["relation"])} &rarr;</a>'
        for link in item.get("links", [])
        if link["source"] == key and link["target"] in visible
    ]
    if not aliases and not links:
        return ""
    parts = ['<div class="relations-row">']
    if aliases:
        parts.append('<span class="row-label">Aliases:</span>' + "".join(aliases))
    if links:
        parts.append('<span class="row-label">Links:</span>' + "".join(links))
    parts.append("</div>")
    return "".join(parts)


# Decisions are ordered chronologically as returned by brain.show().
def _render_decisions(decisions: list[dict]) -> str:
    """Render the decision history panel for one record.

    Args:
        decisions: List of decision dicts with seq, text, decided_at, supersedes.

    Returns:
        HTML string for the decision history panel.
    """
    if not decisions:
        return '<div class="decisions-panel"><h3>Decision History</h3><p class="muted">No decision recorded</p></div>'
    rows = []
    for dec in decisions:
        sup = f' (supersedes #{escape(str(dec["supersedes"]))})' if dec.get("supersedes") else ""
        meta = f'<span class="decision-meta">{escape(dec.get("decided_at", ""))}{sup}</span>'
        rows.append(f'<li>{format_inline(escape(dec["text"]))}{meta}</li>')
    return f'<div class="decisions-panel"><h3>Decision History</h3><ol class="decisions-list">{"".join(rows)}</ol></div>'


def _render_provenance(item: dict) -> str:
    """Render collapsible technical provenance and SHA-256 details.

    Args:
        item: Record dictionary from brain.show().

    Returns:
        HTML string for the <details> provenance block.
    """
    fields = (
        ("Library ID", item.get("id", "")),
        ("Source ID", item.get("source_id", "")),
        ("Origin", item.get("origin", "")),
        ("Imported At", item.get("imported_at", "")),
        ("SHA-256", item.get("sha256", "")),
    )
    rows = "".join(f"<dt>{escape(label)}</dt><dd>{escape(str(val))}</dd>" for label, val in fields)
    return f'<details class="provenance"><summary>Provenance &amp; Technical IDs</summary><dl class="provenance-grid">{rows}</dl></details>'


# Combines header, body, relations, decisions, and provenance into one card plus its sidebar entry.
def render_card(item: dict, visible: set[str]) -> tuple[str, str]:
    """Render the sidebar navigation item and main content card for one record.

    Args:
        item: Record dictionary from brain.show().
        visible: Set of record IDs present in this partition snapshot.

    Returns:
        Tuple of (sidebar_li_html, card_section_html).
    """
    key = escape(item["id"])
    kind, title = title_for(item)
    status = item.get("status", "draft")
    status_cls = "accepted" if status == "accepted" else "draft"
    type_label = "Research Report" if kind == "report" else "Idea"
    nav_li = (
        f'<li data-target="{key}"><a href="#{key}"><span class="nav-title">{escape(title)}</span>'
        f'<span class="badge badge-{status_cls}">{escape(status)}</span></a></li>'
    )
    search_parts = [
        title,
        item.get("text", ""),
        item.get("project", ""),
        status,
        type_label,
        *item.get("aliases", []),
        *(dec.get("text", "") for dec in item.get("decisions", [])),
    ]
    search_blob = escape(" ".join(part for part in search_parts if part).lower(), quote=True)
    project_pill = f'<span class="badge badge-project">{escape(item["project"])}</span>' if item.get("project") else ""
    card = (
        f'<section id="{key}" class="card" data-kind="{kind}" data-status="{status_cls}" data-search="{search_blob}">'
        '<div class="card-header">'
        f'<div><h2 class="card-title">{escape(title)}</h2>'
        f'<span class="card-time">{escape(item.get("source_time", ""))}</span></div>'
        f'<div class="card-badges"><span class="badge badge-type">{type_label}</span>'
        f'<span class="badge badge-{status_cls}">{escape(status)}</span>{project_pill}</div>'
        "</div>"
        f'{render_body(item.get("text", ""), kind)}'
        f'{_render_relations(item, visible)}'
        f'{_render_decisions(item.get("decisions", []))}'
        f'{_render_provenance(item)}'
        "</section>"
    )
    return nav_li, card


def _render_sidebar(ideas: list[str], reports: list[str]) -> str:
    """Group sidebar navigation items into Ideas and Research Reports.

    Args:
        ideas: Sidebar <li> items for ideas.
        reports: Sidebar <li> items for research reports.

    Returns:
        HTML string for the sidebar container.
    """
    groups = []
    if ideas:
        groups.append(f'<div class="sidebar-group"><h2 class="sidebar-heading">Ideas ({len(ideas)})</h2><ul class="nav-list">{"".join(ideas)}</ul></div>')
    if reports:
        groups.append(f'<div class="sidebar-group"><h2 class="sidebar-heading">Research Reports ({len(reports)})</h2><ul class="nav-list">{"".join(reports)}</ul></div>')
    return "".join(groups) or '<p class="muted">No records in this partition.</p>'


# Uses comment placeholder replacement so CSS curly braces in the template are untouched.
def build_page(partition: str, items: list[dict], generated_at: str) -> str:
    """Assemble the complete standalone HTML snapshot for one partition.

    Args:
        partition: Partition name ('personal' or 'research').
        items: List of full record dictionaries from brain.show().
        generated_at: ISO 8601 timestamp string.

    Returns:
        Complete HTML5 document string.
    """
    visible = {item["id"] for item in items}
    idea_nav, report_nav, cards = [], [], []
    for item in items:
        nav_li, card_html = render_card(item, visible)
        cards.append(card_html)
        (report_nav if title_for(item)[0] == "report" else idea_nav).append(nav_li)
    drafts = sum(1 for item in items if item.get("status") == "draft")
    accepted = sum(1 for item in items if item.get("status") == "accepted")
    decisions = sum(len(item.get("decisions", [])) for item in items)
    summary = (
        f'<span class="stat-chip">{len(items)} records</span>'
        f'<span class="stat-chip">{drafts} drafts</span>'
        f'<span class="stat-chip">{accepted} accepted</span>'
        f'<span class="stat-chip">{decisions} decisions</span>'
    )
    content = "".join(cards) or '<section class="card"><h2 class="card-title">No records yet</h2><p class="muted">Capture or import records into this partition to see them here.</p></section>'
    part_label = partition.capitalize()
    part_class = "partition-research" if partition == "research" else "partition-personal"
    html = load_template()
    script_hash = _script_hash(html)
    for token, value in (
        ("<!--SCRIPT_HASH-->", script_hash),
        ("<!--TOTAL-->", str(len(items))),
        ("<!--TITLE-->", f"Digital Brain · {escape(part_label)}"),
        ("<!--PARTITION-->", escape(part_label)),
        ("<!--PARTITION_CLASS-->", part_class),
        ("<!--GENERATED-->", escape(generated_at)),
        ("<!--SUMMARY-->", summary),
        ("<!--SIDEBAR-->", _render_sidebar(idea_nav, report_nav)),
        ("<!--CONTENT-->", content),
    ):
        html = html.replace(token, value)
    return html
