"""
ui_theme.py - Общая визуальная тема, SVG-иконки, HTML-рендеринг Markdown и QSS стили NoiraLimai.
"""

from __future__ import annotations

import re

from PySide6.QtCore import QByteArray, QEasingCurve, QPropertyAnimation
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget

# -----------------------------------------------------------------------------
# Clean Monochrome Vector SVG Icons (#94a3b8 / #60a5fa / #ffffff)
# -----------------------------------------------------------------------------
SVG_BOLT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>"""
SVG_CHAT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>"""
SVG_LIST = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><rect x="8" y="2" width="8" height="4" rx="1" ry="1"/><path d="m9 14 2 2 4-4"/></svg>"""
SVG_RAM = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="6" width="20" height="12" rx="2"/><line x1="6" y1="18" x2="6" y2="21"/><line x1="10" y1="18" x2="10" y2="21"/><line x1="14" y1="18" x2="14" y2="21"/><line x1="18" y1="18" x2="18" y2="21"/><line x1="6" y1="3" x2="6" y2="6"/><line x1="10" y1="3" x2="10" y2="6"/><line x1="14" y1="3" x2="14" y2="6"/><line x1="18" y1="3" x2="18" y2="6"/><circle cx="12" cy="12" r="2"/></svg>"""
SVG_DISK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="5" width="20" height="14" rx="2"/><line x1="2" y1="13" x2="22" y2="13"/><circle cx="18" cy="16.5" r="1"/></svg>"""
SVG_TOOLS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/></svg>"""
SVG_SCENARIOS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>"""
SVG_SETTINGS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>"""
SVG_MONITOR = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/></svg>"""
SVG_ACTIVITY = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>"""
SVG_USER = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>"""
SVG_INTEGRATIONS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/></svg>"""
SVG_BOT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="11" width="18" height="10" rx="2"/><circle cx="12" cy="5" r="2"/><path d="M12 7v4"/><line x1="8" y1="16" x2="8" y2="16"/><line x1="16" y1="16" x2="16" y2="16"/></svg>"""
SVG_SEND = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>"""
SVG_CHECK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>"""
SVG_INFO = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>"""
SVG_SPARKLES = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3Z"/></svg>"""
SVG_CHART = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/></svg>"""
SVG_GMAIL = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="20" height="16" x="2" y="4" rx="2"/><path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7"/></svg>"""
SVG_DISCORD = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 6h0c0 0-1.5-1-3-1-0.2 0.3-0.4 0.7-0.5 1-1.6-0.2-3.3-0.2-4.9 0-0.2-0.3-0.4-0.7-0.5-1-1.5 0-3 1-3 1-3 4.5-3 9.5-3 9.5 1.5 1.1 3 1.1 3 1.1 0.4-0.5 0.7-1 1-1.6-0.5-0.2-1-0.5-1.5-0.8 0.1-0.1 0.2-0.2 0.3-0.3 3.3 1.5 6.9 1.5 10.2 0 0.1 0.1 0.2 0.2 0.3 0.3-0.5 0.3-1 0.6-1.5 0.8 0.3 0.6 0.6 1.1 1 1.6 0 0 1.5 0 3-1.1 0 0 0-5-3-9.5z"/><circle cx="9" cy="12" r="1.5"/><circle cx="15" cy="12" r="1.5"/></svg>"""
SVG_MUSIC = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg>"""


def svg_to_pixmap(svg_markup: str, color: str = "#60a5fa", size: int = 20) -> QPixmap:
    """Renders monochrome SVG markup to a transparent QPixmap in specified color and size."""
    xml = svg_markup.replace("currentColor", color)
    renderer = QSvgRenderer(QByteArray(xml.encode("utf-8")))
    pix = QPixmap(size, size)
    pix.fill(QColor(0, 0, 0, 0))
    p = QPainter(pix)
    renderer.render(p)
    p.end()
    return pix


def create_svg_icon(svg_markup: str, color: str = "#94a3b8", active_color: str = "#60a5fa", size: int = 16) -> QIcon:
    """Creates a multi-state QIcon for normal, hovered, and active button states."""
    icon = QIcon()
    for c, mode in [(color, QIcon.Mode.Normal), (active_color, QIcon.Mode.Active), (active_color, QIcon.Mode.Selected)]:
        xml = svg_markup.replace("currentColor", c)
        renderer = QSvgRenderer(QByteArray(xml.encode("utf-8")))
        pix = QPixmap(size, size)
        pix.fill(QColor(0, 0, 0, 0))
        p = QPainter(pix)
        renderer.render(p)
        p.end()
        icon.addPixmap(pix, mode)
    return icon


def markdown_to_html(text: str) -> str:
    """Converts markdown (headers, bold, code blocks, bullets) into rich styled HTML."""
    escaped = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    escaped = escaped.replace("$\\rightarrow$", "→").replace("\\rightarrow", "→")

    # Code blocks ```code```
    escaped = re.sub(
        r"```(.*?)```",
        r"<pre style='background:#0b0e15; border:1px solid #232b3d; padding:8px 10px; border-radius:6px; color:#38bdf8; font-family:Consolas, monospace;'>\1</pre>",
        escaped,
        flags=re.DOTALL,
    )
    # Bold **text**
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<b style='color:#ffffff;'>\1</b>", escaped)
    # Inline code `code`
    escaped = re.sub(
        r"`(.+?)`",
        r"<code style='background-color:#121622; color:#60a5fa; padding:2px 5px; border-radius:4px; font-family:Consolas, monospace;'>\1</code>",
        escaped,
    )

    lines = escaped.split("\n")
    formatted = []
    for line in lines:
        s = line.strip()
        if s.startswith("### "):
            formatted.append(f"<div style='font-size:13px; font-weight:700; color:#60a5fa; margin-top:8px; margin-bottom:4px;'>{s[4:]}</div>")
        elif s.startswith("## "):
            formatted.append(f"<div style='font-size:14px; font-weight:700; color:#ffffff; margin-top:10px; margin-bottom:4px;'>{s[3:]}</div>")
        elif s == "---":
            formatted.append("<div style='border-bottom:1px solid #283247; margin:8px 0;'></div>")
        elif s.startswith("* ") or s.startswith("- ") or s.startswith("• "):
            content = s[2:]
            formatted.append(f"<div style='margin-left:8px; margin-top:2px; margin-bottom:2px;'><span style='color:#3b82f6; font-weight:bold;'>•</span> {content}</div>")
        elif re.match(r"^\d+\.\s", s):
            idx = s.find(" ")
            formatted.append(f"<div style='margin-left:6px; margin-top:3px; margin-bottom:3px;'><b>{s[:idx+1]}</b>{s[idx+1:]}</div>")
        elif not s:
            formatted.append("<div style='height: 6px;'></div>")
        else:
            formatted.append(f"<div>{line}</div>")
    return "".join(formatted)


def streaming_markdown_to_html(text: str, is_streaming: bool = False) -> str:
    """Converts in-flight markdown into valid HTML, safely balancing unclosed markdown tokens."""
    work_text = text
    if not work_text:
        return "<span style='color:#8B5CF6; font-size:11px; margin-left:3px; vertical-align:middle;'>●</span>" if is_streaming else ""

    if work_text.count("```") % 2 != 0:
        work_text += "\n```"
    if work_text.count("**") % 2 != 0:
        work_text += "**"
    code_ticks = len(re.findall(r"(?<!`)`(?!`)", work_text))
    if code_ticks % 2 != 0:
        work_text += "`"

    html = markdown_to_html(work_text)
    if is_streaming:
        html += "<span style='color:#8B5CF6; font-size:11px; margin-left:3px; vertical-align:middle;'>●</span>"
    return html


def play_bubble_entrance(widget: QWidget, duration_ms: int = 180, slide_px: int = 8) -> None:
    """Smooth opacity fade (0.0 -> 1.0) entrance animation for chat bubbles."""
    try:
        effect = QGraphicsOpacityEffect(widget)
        widget.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b"opacity", effect)
        anim.setDuration(duration_ms)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        widget._entrance_anim = anim
        anim.start()
    except Exception:
        pass


# -----------------------------------------------------------------------------
# Stylesheet (Deep Matte Obsidian HUD #0A0B10, Organic Pills & 3D Tactile Cards)
# -----------------------------------------------------------------------------
GLOBAL_STYLE = """
/* Base application styling */
QWidget {
    background-color: #0A0B10;
    color: #F1F5F9;
    font-family: 'Segoe UI Variable', 'Segoe UI', 'Inter', 'Roboto', sans-serif;
    font-size: 13px;
    outline: none;
}

QLabel {
    background-color: transparent;
    background: transparent;
}

QToolTip, QLabel#qtooltip_label {
    background-color: #12141E;
    background: #12141E;
    color: #F8FAFC;
    border: 1px solid #3B3F5C;
    border-radius: 6px;
    padding: 5px 10px;
    font-size: 11px;
    font-weight: 500;
}

QMainWindow {
    background-color: #0A0B10;
    border: 1px solid rgba(255, 255, 255, 0.06);
}

/* Custom Frameless Title Bar */
#CustomTitleBar {
    background-color: #0A0B10;
    border-bottom: 1px solid rgba(255, 255, 255, 0.05);
}

#CustomTitleText {
    color: #94A3B8;
    font-size: 12px;
    font-weight: 600;
    background: transparent;
}

QPushButton.titlebar-btn {
    background-color: transparent;
    border: none;
    color: #94A3B8;
    font-size: 13px;
    font-family: 'Segoe UI Variable', 'Segoe UI', sans-serif;
    min-width: 44px;
    max-width: 44px;
    min-height: 34px;
    max-height: 34px;
    margin: 0px;
    padding: 0px;
}

QPushButton.titlebar-btn:hover {
    background-color: #191C29;
    color: #FFFFFF;
}

QPushButton.titlebar-btn:pressed {
    background-color: #212536;
}

QPushButton.titlebar-close-btn {
    background-color: transparent;
    border: none;
    color: #94A3B8;
    font-size: 13px;
    font-family: 'Segoe UI Variable', 'Segoe UI', sans-serif;
    min-width: 46px;
    max-width: 46px;
    min-height: 34px;
    max-height: 34px;
    margin: 0px;
    padding: 0px;
}

QPushButton.titlebar-close-btn:hover {
    background-color: #EF4444;
    color: #FFFFFF;
}

QPushButton.titlebar-close-btn:pressed {
    background-color: #DC2626;
    color: #FFFFFF;
}

/* Sidebar styling */
#SidebarContainer {
    background-color: #0A0B10;
    border-right: 1px solid rgba(255, 255, 255, 0.05);
}

#BrandTitle {
    color: #F3F4F6;
    font-size: 15px;
    font-weight: 700;
    background: transparent;
}

#BrandSubtitle {
    color: #6B7280;
    font-size: 11px;
    font-weight: 600;
    background: transparent;
}

#SidebarSectionLabel {
    color: #6B7280;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1px;
    padding-left: 8px;
    margin-top: 10px;
    margin-bottom: 4px;
    background: transparent;
}

/* Sidebar Navigation Button */
QPushButton.sidebar-btn {
    background-color: transparent;
    color: #94A3B8;
    text-align: left;
    padding: 0 12px;
    border-radius: 10px;
    border: 1px solid transparent;
    font-size: 13px;
    font-weight: 500;
    margin: 1px 6px;
    min-height: 36px;
    max-height: 36px;
}

QPushButton.sidebar-btn:hover {
    background-color: #191C29;
    color: #F8FAFC;
    border: 1px solid rgba(255, 255, 255, 0.05);
}

QPushButton.sidebar-btn:pressed {
    background-color: #212536;
    color: #FFFFFF;
}

QPushButton.sidebar-btn[active="true"] {
    background-color: #1C1F2E;
    color: #FFFFFF;
    font-weight: 600;
    border-left: 3px solid #8B5CF6;
}

/* Sidebar Uptime & Quick Status Mini-Widget */
#SidebarUptimeCard {
    background-color: #11131C;
    border-top: 1px solid rgba(255, 255, 255, 0.09);
    border-bottom: 1px solid rgba(255, 255, 255, 0.03);
    border-left: 1px solid rgba(255, 255, 255, 0.04);
    border-right: 1px solid rgba(255, 255, 255, 0.04);
    border-radius: 12px;
    padding: 6px 10px;
    margin: 2px 6px;
}

/* Sidebar Stats Card */
#SidebarStatsCard {
    background-color: #11131C;
    border-top: 1px solid rgba(255, 255, 255, 0.09);
    border-bottom: 1px solid rgba(255, 255, 255, 0.03);
    border-left: 1px solid rgba(255, 255, 255, 0.04);
    border-right: 1px solid rgba(255, 255, 255, 0.04);
    border-radius: 14px;
    padding: 6px 10px;
    margin: 4px 6px;
}

#SidebarStatsTitle {
    color: #94A3B8;
    font-size: 11px;
    font-weight: 600;
    background: transparent;
}

QProgressBar.sidebar-progress {
    background-color: #0B0C12;
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-radius: 2px;
    min-height: 4px;
    max-height: 4px;
    text-align: center;
}

QProgressBar.sidebar-progress::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #3B82F6, stop:1 #8B5CF6);
    border-radius: 2px;
}

/* Header styling */
#HeaderContainer {
    background-color: #0A0B10;
    border: none;
    border-bottom: 1px solid rgba(255, 255, 255, 0.05);
}

#ComputerNameButton {
    background-color: transparent;
    border: none;
    border-radius: 999px;
    padding: 6px 14px;
    color: #9CA3AF;
    font-size: 12px;
    font-weight: 500;
}

#ComputerNameButton:hover {
    background-color: rgba(255, 255, 255, 0.04);
    color: #F3F4F6;
}

#StatusBadge {
    background-color: rgba(16, 185, 129, 0.10);
    border: 1px solid rgba(16, 185, 129, 0.25);
    border-radius: 999px;
    padding: 5px 16px;
    color: #34D399;
    font-size: 11px;
    font-weight: 600;
}

#UserProfileButton {
    background-color: rgba(255, 255, 255, 0.04);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 999px;
    padding: 6px 16px;
    color: #E5E7EB;
    font-size: 12px;
    font-weight: 600;
}

#UserProfileButton:hover {
    background-color: #191C29;
    border: 1px solid #7C3AED;
    color: #FFFFFF;
}

/* Chat Scroll Area */
#ChatScrollArea {
    background-color: #0A0B10;
    border: none;
}

#ChatContainerWidget {
    background-color: #0A0B10;
}

/* Custom Scrollbar */
QScrollBar:vertical {
    border: none;
    background: transparent;
    width: 6px;
    margin: 0px;
}

QScrollBar::handle:vertical {
    background: #262A3D;
    min-height: 24px;
    border-radius: 3px;
}

QScrollBar::handle:vertical:hover {
    background: #3B415C;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    border: none;
    background: none;
    height: 0px;
}

QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: none;
}

/* Chat Input Bar */
#InputBarContainer {
    background-color: #0A0B10;
    border-top: 1px solid rgba(255, 255, 255, 0.05);
    padding: 12px 18px;
}

#ChatInput {
    background-color: #0B0C12;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 11px;
    padding: 10px 14px;
    color: #F8FAFC;
    font-size: 13px;
    selection-background-color: #7C3AED;
}

#ChatInput:focus {
    border: 1.5px solid #7C3AED;
    background-color: #0E1018;
}

#SendButton {
    background-color: #7C3AED;
    border: none;
    border-radius: 11px;
    color: #FFFFFF;
    font-size: 13px;
    font-weight: 700;
    padding: 0 20px;
    min-height: 46px;
    min-width: 130px;
    letter-spacing: 0.3px;
}

#SendButton:hover {
    background-color: #8B5CF6;
}

#SendButton:pressed {
    background-color: #6D28D9;
}

#SendButton:disabled {
    background-color: #191C29;
    border: 1px solid rgba(255, 255, 255, 0.04);
    color: #6B7280;
}

/* Action Chips */
QPushButton.action-chip {
    background-color: #191C29;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 14px;
    padding: 6px 14px;
    color: #94A3B8;
    font-size: 11px;
    font-weight: 600;
}

QPushButton.action-chip:hover {
    background-color: #212536;
    border: 1px solid #7C3AED;
    color: #E5E7EB;
}

/* Dialog styling */
QDialog {
    background-color: #0D0F16;
    border: 1px solid #1A1D2B;
    border-radius: 14px;
}

QLineEdit.dialog-input {
    background-color: #0B0C12;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 8px;
    padding: 10px 12px;
    color: #F8FAFC;
    font-size: 13px;
}

QLineEdit.dialog-input:focus {
    border: 1.5px solid #7C3AED;
}

QPushButton.dialog-save-btn {
    background-color: #7C3AED;
    border: none;
    border-radius: 8px;
    color: #FFFFFF;
    font-size: 12px;
    font-weight: 700;
    padding: 8px 18px;
}

QPushButton.dialog-save-btn:hover {
    background-color: #8B5CF6;
}

QPushButton.dialog-cancel-btn {
    background-color: #191C29;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 8px;
    color: #E5E7EB;
    font-size: 12px;
    font-weight: 600;
    padding: 8px 16px;
}

QPushButton.dialog-cancel-btn:hover {
    background-color: #212536;
    color: #FFFFFF;
}

/* Memory Cleaner View Styling */
#MemoryCleanerViewContainer {
    background-color: #090A0F;
}

#MemoryStatsCard {
    background-color: #12141E;
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-radius: 14px;
}

/* Utilities Catalog Styling */
#UtilitiesViewContainer {
    background-color: #090A0F;
}

#UtilitiesScrollArea {
    background-color: #090A0F;
    border: none;
}

#UtilitiesCardsContainer {
    background-color: #090A0F;
}

#UtilityCard {
    background-color: #12141E;
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-radius: 14px;
    padding: 14px 16px;
}

#UtilityCard:hover {
    border: 1px solid rgba(124, 58, 237, 0.35);
    background-color: #161824;
}

#UtilityCard QLabel {
    background-color: transparent;
    background: transparent;
}

#UtilityTitle {
    color: #F8FAFC;
    font-size: 14px;
    font-weight: 700;
    background-color: transparent;
    background: transparent;
}

#UtilityDescription {
    color: #94A3B8;
    font-size: 12px;
    line-height: 1.4;
    background-color: transparent;
    background: transparent;
}

#UtilityCategoryBadge {
    background-color: rgba(124, 58, 237, 0.14);
    color: #A78BFA;
    border: 1px solid rgba(124, 58, 237, 0.3);
    border-radius: 4px;
    padding: 2px 7px;
    font-size: 10px;
    font-weight: 700;
}

#UtilityStatusInstalled {
    background-color: rgba(16, 185, 129, 0.12);
    color: #34D399;
    border: 1px solid rgba(16, 185, 129, 0.25);
    border-radius: 12px;
    padding: 3px 10px;
    font-size: 10px;
    font-weight: 700;
}

#UtilityStatusNotInstalled {
    background-color: #191C29;
    color: #9CA3AF;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 12px;
    padding: 3px 10px;
    font-size: 10px;
    font-weight: 600;
}

#UtilityActionBtn {
    background-color: #7C3AED;
    color: #FFFFFF;
    border: none;
    border-radius: 8px;
    padding: 6px 14px;
    font-size: 11px;
    font-weight: 700;
}

#UtilityActionBtn:hover {
    background-color: #8B5CF6;
}

#UtilityActionBtn:disabled {
    background-color: #191C29;
    color: #6B7280;
}

#UtilityGithubBtn {
    background-color: #191C29;
    color: #E5E7EB;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 8px;
    padding: 6px 12px;
    font-size: 11px;
    font-weight: 600;
}

#UtilityGithubBtn:hover {
    background-color: #212536;
    border-color: #7C3AED;
    color: #FFFFFF;
}

#UtilitySearchEdit {
    background-color: #0B0C12;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 8px;
    color: #F8FAFC;
    padding: 8px 14px;
    font-size: 12px;
}

#UtilitySearchEdit:focus {
    border-color: #7C3AED;
}

QPushButton.filter-chip {
    background-color: #191C29;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 14px;
    color: #94A3B8;
    padding: 5px 14px;
    font-size: 11px;
    font-weight: 600;
}

QPushButton.filter-chip:hover {
    background-color: #212536;
    color: #FFFFFF;
}

QPushButton.filter-chip[active="true"] {
    background-color: #7C3AED;
    border-color: #8B5CF6;
    color: #FFFFFF;
}
"""
