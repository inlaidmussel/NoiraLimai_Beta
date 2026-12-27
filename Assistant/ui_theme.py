"""
ui_theme.py - Единая дизайн-система NoiraLimai v5.0 (OLED Black, SVG-иконки Lucide, централизованный QSS).
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Dict, Tuple

from PySide6.QtCore import Property, QByteArray, QEasingCurve, QPointF, QPropertyAnimation, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QGraphicsOpacityEffect, QHBoxLayout, QLabel, QSizePolicy, QWidget

# -----------------------------------------------------------------------------
# Monochrome Vector SVG Icons (Lucide Style, stroke-width="1.5")
# -----------------------------------------------------------------------------
SVG_BOLT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>"""
SVG_CHAT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>"""
SVG_LIST = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><rect x="8" y="2" width="8" height="4" rx="1" ry="1"/><path d="m9 14 2 2 4-4"/></svg>"""
SVG_RAM = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="6" width="20" height="12" rx="2"/><line x1="6" y1="18" x2="6" y2="21"/><line x1="10" y1="18" x2="10" y2="21"/><line x1="14" y1="18" x2="14" y2="21"/><line x1="18" y1="18" x2="18" y2="21"/><line x1="6" y1="3" x2="6" y2="6"/><line x1="10" y1="3" x2="10" y2="6"/><line x1="14" y1="3" x2="14" y2="6"/><line x1="18" y1="3" x2="18" y2="6"/><circle cx="12" cy="12" r="2"/></svg>"""
SVG_DISK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="5" width="20" height="14" rx="2"/><line x1="2" y1="13" x2="22" y2="13"/><circle cx="18" cy="16.5" r="1"/></svg>"""
SVG_TOOLS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/></svg>"""
SVG_SCENARIOS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>"""
SVG_SETTINGS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>"""
SVG_MONITOR = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/></svg>"""
SVG_ACTIVITY = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>"""
SVG_USER = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>"""
SVG_INTEGRATIONS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/></svg>"""
SVG_BOT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="11" width="18" height="10" rx="2"/><circle cx="12" cy="5" r="2"/><path d="M12 7v4"/><line x1="8" y1="16" x2="8" y2="16"/><line x1="16" y1="16" x2="16" y2="16"/></svg>"""
SVG_SEND = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>"""
SVG_CHECK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>"""
SVG_INFO = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>"""
SVG_SPARKLES = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3Z"/></svg>"""
SVG_ZAP = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>"""
SVG_SUN = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg>"""
SVG_MOON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>"""
SVG_COMPASS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polygon points="16.24 7.76 14.12 14.12 7.76 16.24 9.88 9.88 16.24 7.76"/></svg>"""
SVG_ARROW_RIGHT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></svg>"""
SVG_CHART = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/></svg>"""
SVG_GMAIL = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect width="20" height="16" x="2" y="4" rx="2"/><path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7"/></svg>"""
SVG_DISCORD = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M18 6h0c0 0-1.5-1-3-1-0.2 0.3-0.4 0.7-0.5 1-1.6-0.2-3.3-0.2-4.9 0-0.2-0.3-0.4-0.7-0.5-1-1.5 0-3 1-3 1-3 4.5-3 9.5-3 9.5 1.5 1.1 3 1.1 3 1.1 0.4-0.5 0.7-1 1-1.6-0.5-0.2-1-0.5-1.5-0.8 0.1-0.1 0.2-0.2 0.3-0.3 3.3 1.5 6.9 1.5 10.2 0 0.1 0.1 0.2 0.2 0.3 0.3-0.5 0.3-1 0.6-1.5 0.8 0.3 0.6 0.6 1.1 1 1.6 0 0 1.5 0 3-1.1 0 0 0-5-3-9.5z"/><circle cx="9" cy="12" r="1.5"/><circle cx="15" cy="12" r="1.5"/></svg>"""
SVG_MUSIC = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg>"""

# Extended Lucide-style icons for Stage 1–5 components
SVG_CPU = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3"/></svg>"""
SVG_GLOBE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>"""
SVG_MIC = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="22"/></svg>"""
SVG_MIC_OFF = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><line x1="2" y1="2" x2="22" y2="22"/><path d="M18.89 13.23A7.12 7.12 0 0 0 19 12v-2"/><path d="M5 10v2a7 7 0 0 0 12 5"/><path d="M15 9.34V5a3 3 0 0 0-5.68-1.33"/><path d="M9 9v3a3 3 0 0 0 5.12 2.12"/><line x1="12" y1="19" x2="12" y2="22"/></svg>"""
SVG_VOLUME = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/></svg>"""
SVG_VOLUME_LOW = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/></svg>"""
SVG_VOLUME_MUTE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><line x1="22" y1="9" x2="16" y2="15"/><line x1="16" y1="9" x2="22" y2="15"/></svg>"""
SVG_TRASH = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/><line x1="10" y1="11" x2="10" y2="17"/><line x1="14" y1="11" x2="14" y2="17"/></svg>"""
SVG_COPY = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></svg>"""
SVG_DOWNLOAD = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>"""
SVG_FOLDER = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M4 20h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.93a2 2 0 0 1-1.66-.9l-.82-1.2A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13c0 1.1.9 2 2 2Z"/></svg>"""
SVG_FOLDER_OPEN = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="m6 14 1.5-2.9A2 2 0 0 1 9.24 10H20a2 2 0 0 1 1.94 2.5l-1.54 6a2 2 0 0 1-1.95 1.5H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3.9a2 2 0 0 1 1.69.9l.81 1.2a2 2 0 0 0 1.67.9H18a2 2 0 0 1 2 2v2"/></svg>"""
SVG_FILE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/></svg>"""
SVG_SEARCH = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>"""
SVG_REFRESH = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/></svg>"""
SVG_PLAY = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><polygon points="6 3 20 12 6 21 6 3"/></svg>"""
SVG_PAUSE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/></svg>"""
SVG_SKIP_BACK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><polygon points="19 20 9 12 19 4 19 20"/><line x1="5" y1="19" x2="5" y2="5"/></svg>"""
SVG_SKIP_FORWARD = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><polygon points="5 4 15 12 5 20 5 4"/><line x1="19" y1="5" x2="19" y2="19"/></svg>"""
SVG_HEART = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"/></svg>"""
SVG_HEART_FILLED = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"/></svg>"""
SVG_THUMBS_DOWN = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M17 14V2"/><path d="M9 18.12 10 14H4.17a2 2 0 0 1-1.92-2.56l2.33-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.76a2 2 0 0 0-1.79 1.11L12 22a3.13 3.13 0 0 1-3-3.88Z"/></svg>"""
SVG_MORE_HORIZONTAL = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/></svg>"""
SVG_EXTERNAL_LINK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/></svg>"""
SVG_CLOCK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>"""
SVG_HOURGLASS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M5 22h14"/><path d="M5 2h14"/><path d="M17 22v-4.172a2 2 0 0 0-.586-1.414L12 12l-4.414 4.414A2 2 0 0 0 7 17.828V22"/><path d="M7 2v5.072a2 2 0 0 0 .586 1.414L12 12l4.414-4.414A2 2 0 0 0 17 6.172V2"/></svg>"""
SVG_BELL = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/></svg>"""
SVG_BELL_OFF = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8.7 3A6 6 0 0 1 18 8a21.3 21.3 0 0 0 .6 5"/><path d="M17 17H3s3-2 3-9a4.67 4.67 0 0 1 .3-1.7"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/><line x1="2" y1="2" x2="22" y2="22"/></svg>"""
SVG_CALENDAR = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="4" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>"""
SVG_SHIELD = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/></svg>"""
SVG_LOCK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="11" x="3" y="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>"""
SVG_KEY = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="7.5" cy="15.5" r="5.5"/><path d="m21 2-9.6 9.6"/><path d="m15.5 7.5 3 3L22 7l-3-3"/></svg>"""
SVG_PLUS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14"/><path d="M12 5v14"/></svg>"""
SVG_X = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>"""
SVG_HELP = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>"""
SVG_TERMINAL = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>"""
SVG_EYE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>"""
SVG_EYE_OFF = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M9.88 9.88a3 3 0 1 0 4.24 4.24"/><path d="M10.73 5.08A10.43 10.43 0 0 1 12 5c7 0 10 7 10 7a13.16 13.16 0 0 1-1.67 2.68"/><path d="M6.61 6.61A13.526 13.526 0 0 0 2 12s3 7 10 7a9.74 9.74 0 0 0 5.39-1.61"/><line x1="2" y1="2" x2="22" y2="22"/></svg>"""
SVG_PACKAGE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="m7.5 4.27 9 5.15"/><path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5"/><path d="M12 22V12"/></svg>"""
SVG_VIDEO = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="m22 8-6 4 6 4V8Z"/><rect width="14" height="12" x="2" y="6" rx="2" ry="2"/></svg>"""
SVG_IMAGE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="3" rx="2" ry="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"/></svg>"""
SVG_PANEL_LEFT_CLOSE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="3" rx="3"/><path d="M9 3v18"/><path d="m16 15-3-3 3-3"/></svg>"""
SVG_PANEL_LEFT_OPEN = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="3" rx="3"/><path d="M9 3v18"/><path d="m14 9 3 3-3 3"/></svg>"""
SVG_CHEVRON_DOWN = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg>"""
SVG_CHEVRON_UP = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="m18 15-6-6-6 6"/></svg>"""
SVG_MINIMIZE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><line x1="5" y1="12" x2="19" y2="12"/></svg>"""
SVG_MAXIMIZE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="5" width="14" height="14" rx="2"/></svg>"""
SVG_RESTORE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="7" y="7" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg>"""
SVG_SHUFFLE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2 18h1.4c1.3 0 2.5-.6 3.3-1.7l6.1-8.6c.7-1.1 2-1.7 3.3-1.7H22"/><path d="m18 2 4 4-4 4"/><path d="M2 6h1.9c1.5 0 2.9.9 3.6 2.2"/><path d="M22 18h-5.9c-1.3 0-2.6-.7-3.3-1.8l-.5-.8"/><path d="m18 14 4 4-4 4"/></svg>"""
SVG_REPEAT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="m17 2 4 4-4 4"/><path d="M3 11v-1a4 4 0 0 1 4-4h14"/><path d="m7 22-4-4 4-4"/><path d="M21 13v1a4 4 0 0 1-4 4H3"/></svg>"""
SVG_REPEAT_ONE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="m17 2 4 4-4 4"/><path d="M3 11v-1a4 4 0 0 1 4-4h14"/><path d="m7 22-4-4 4-4"/><path d="M21 13v1a4 4 0 0 1-4 4H3"/><path d="M11 10h1v4"/></svg>"""
SVG_SLIDERS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><line x1="21" x2="14" y1="4" y2="4"/><line x1="10" x2="3" y1="4" y2="4"/><line x1="21" x2="12" y1="12" y2="12"/><line x1="8" x2="3" y1="12" y2="12"/><line x1="21" x2="16" y1="20" y2="20"/><line x1="12" x2="3" y1="20" y2="20"/><line x1="14" x2="14" y1="2" y2="6"/><line x1="8" x2="8" y1="10" y2="14"/><line x1="16" x2="16" y1="18" y2="22"/></svg>"""


# -----------------------------------------------------------------------------
# Color Tokens (Pure OLED Black + Accent Palette)
# -----------------------------------------------------------------------------
THEME_TOKENS: Dict[str, str] = {
    "canvas": "#000000",
    "sidebar": "#050507",
    "card": "#0B0B0E",
    "hover": "#121217",
    "input": "#08080A",
    "border": "#18181D",
    "border_hover": "#272730",
    "text_primary": "#F4F4F5",
    "text_secondary": "#A1A1AA",
    "text_muted": "#52525B",
    "success": "#10B981",
    "warning": "#F59E0B",
    "danger": "#EF4444",
}


def get_accent_palette(overdrive: bool = False) -> Dict[str, str]:
    """Returns accent color tokens for standard Violet or secret Overdrive Crimson."""
    if overdrive:
        return {
            "primary": "#F43F5E",
            "hover": "#E11D48",
            "pressed": "#BE123C",
            "tint": "rgba(244, 63, 94, 0.14)",
            "border": "rgba(244, 63, 94, 0.45)",
            "glow": "rgba(244, 63, 94, 0.28)",
            "soft_text": "#FDA4AF",
        }
    return {
        "primary": "#8B5CF6",
        "hover": "#7C3AED",
        "pressed": "#6D28D9",
        "tint": "rgba(139, 92, 246, 0.12)",
        "border": "rgba(139, 92, 246, 0.45)",
        "glow": "rgba(139, 92, 246, 0.28)",
        "soft_text": "#C4B5FD",
    }


def _ensure_qss_svg_assets() -> Tuple[str, str, str]:
    """Writes crisp vector SVG assets to temp dir so QCheckBox & QComboBox never use native OS white controls."""
    cache_dir = Path(tempfile.gettempdir()) / "noiralimai_ui_assets"
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        return "", "", ""

    assets = {
        "check_white.svg": SVG_CHECK.replace("currentColor", "#FFFFFF"),
        "chevron_down.svg": SVG_CHEVRON_DOWN.replace("currentColor", "#A1A1AA"),
        "chevron_up.svg": SVG_CHEVRON_UP.replace("currentColor", "#A1A1AA"),
    }
    paths = []
    for name, content in assets.items():
        target = cache_dir / name
        try:
            if not target.exists() or target.read_text(encoding="utf-8") != content:
                target.write_text(content, encoding="utf-8")
            paths.append(target.as_posix())
        except Exception:
            paths.append("")
    return paths[0], paths[1], paths[2]


_SVG_PIXMAP_CACHE: dict[tuple[str, str, int], QPixmap] = {}
_SVG_ICON_CACHE: dict[tuple[str, str, str, int], QIcon] = {}


def svg_to_pixmap(svg_markup: str, color: str = "#A1A1AA", size: int = 20) -> QPixmap:
    """Renders monochrome SVG markup to a transparent QPixmap in specified color and size."""
    key = (svg_markup, color, int(size))
    cached = _SVG_PIXMAP_CACHE.get(key)
    if cached is not None and not cached.isNull():
        return cached
    xml = svg_markup.replace("currentColor", color)
    renderer = QSvgRenderer(QByteArray(xml.encode("utf-8")))
    pix = QPixmap(size, size)
    pix.fill(QColor(0, 0, 0, 0))
    p = QPainter(pix)
    renderer.render(p)
    p.end()
    if len(_SVG_PIXMAP_CACHE) < 512:
        _SVG_PIXMAP_CACHE[key] = pix
    return pix


def create_svg_icon(
    svg_markup: str,
    color: str = "#A1A1AA",
    active_color: str = "#F4F4F5",
    size: int = 16,
) -> QIcon:
    """Creates a multi-state QIcon for normal, hovered, and active button states."""
    key = (svg_markup, color, active_color, int(size))
    cached = _SVG_ICON_CACHE.get(key)
    if cached is not None and not cached.isNull():
        return cached
    icon = QIcon()
    for c, mode in [
        (color, QIcon.Mode.Normal),
        (active_color, QIcon.Mode.Active),
        (active_color, QIcon.Mode.Selected),
    ]:
        icon.addPixmap(svg_to_pixmap(svg_markup, c, size), mode)
    if len(_SVG_ICON_CACHE) < 512:
        _SVG_ICON_CACHE[key] = icon
    return icon


def markdown_to_html(text: str, accent_hex: str = "#8B5CF6") -> str:
    """Converts markdown (headers, bold, code blocks, bullets) into clean OLED-dark HTML."""
    escaped = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    escaped = escaped.replace("$\\rightarrow$", "→").replace("\\rightarrow", "→")

    escaped = re.sub(
        r"```(.*?)```",
        r"<pre style='background:#08080A; border:1px solid #18181D; padding:10px 12px; border-radius:8px; color:#E4E4E7; font-family:\"JetBrains Mono\", Consolas, monospace; font-size:12px;'>\1</pre>",
        escaped,
        flags=re.DOTALL,
    )
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<b style='color:#FFFFFF;'>\1</b>", escaped)
    escaped = re.sub(
        r"`(.+?)`",
        f"<code style='background-color:#121217; border:1px solid #1E1E24; color:{accent_hex}; padding:1px 5px; border-radius:4px; font-family:\"JetBrains Mono\", Consolas, monospace; font-size:12px;'>\\1</code>",
        escaped,
    )

    lines = escaped.split("\n")
    formatted = []
    for line in lines:
        s = line.strip()
        if s.startswith("### "):
            formatted.append(
                f"<div style='font-size:13px; font-weight:600; color:#F4F4F5; margin-top:8px; margin-bottom:4px;'>{s[4:]}</div>"
            )
        elif s.startswith("## "):
            formatted.append(
                f"<div style='font-size:14px; font-weight:600; color:#FFFFFF; margin-top:10px; margin-bottom:4px;'>{s[3:]}</div>"
            )
        elif s == "---":
            formatted.append("<div style='border-bottom:1px solid #18181D; margin:8px 0;'></div>")
        elif s.startswith("* ") or s.startswith("- ") or s.startswith("• "):
            content = s[2:]
            formatted.append(
                f"<div style='margin-left:8px; margin-top:2px; margin-bottom:2px;'><span style='color:{accent_hex}; font-weight:bold;'>•</span> {content}</div>"
            )
        elif re.match(r"^\d+\.\s", s):
            idx = s.find(" ")
            formatted.append(f"<div style='margin-left:6px; margin-top:3px; margin-bottom:3px;'><b>{s[:idx+1]}</b>{s[idx+1:]}</div>")
        elif not s:
            formatted.append("<div style='height: 6px;'></div>")
        else:
            formatted.append(f"<div>{line}</div>")
    return "".join(formatted)


def streaming_markdown_to_html(text: str, is_streaming: bool = False, accent_hex: str = "#8B5CF6") -> str:
    """Converts in-flight markdown into valid HTML, safely balancing unclosed markdown tokens."""
    work_text = text
    dot = f"<span style='color:{accent_hex}; font-size:10px; margin-left:4px; vertical-align:middle;'>●</span>"
    if not work_text:
        return dot if is_streaming else ""

    if work_text.count("```") % 2 != 0:
        work_text += "\n```"
    if work_text.count("**") % 2 != 0:
        work_text += "**"
    code_ticks = len(re.findall(r"(?<!`)`(?!`)", work_text))
    if code_ticks % 2 != 0:
        work_text += "`"

    html = markdown_to_html(work_text, accent_hex=accent_hex)
    if is_streaming:
        html += dot
    return html


def play_bubble_entrance(widget: QWidget, duration_ms: int = 160, slide_px: int = 8) -> None:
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
# Centralized Stylesheet Builder (Pure OLED Black + Linear/Raycast Variant System)
# -----------------------------------------------------------------------------
def build_global_stylesheet(overdrive: bool = False) -> str:
    pal = get_accent_palette(overdrive=overdrive)
    accent = pal["primary"]
    accent_hover = pal["hover"]
    accent_pressed = pal["pressed"]
    accent_tint = pal["tint"]
    accent_soft = pal["soft_text"]

    check_svg_path, chevron_down_path, chevron_up_path = _ensure_qss_svg_assets()
    check_rule = f"image: url({check_svg_path});" if check_svg_path else ""
    down_rule = f"image: url({chevron_down_path});" if chevron_down_path else ""
    up_rule = f"image: url({chevron_up_path});" if chevron_up_path else ""

    return f"""
/* Base OLED Black Surface */
QWidget {{
    background-color: #000000;
    color: #F4F4F5;
    font-family: 'Inter', 'Segoe UI', sans-serif;
    font-size: 13px;
    outline: none;
}}

QLabel {{
    background-color: transparent;
    background: transparent;
}}

QToolTip, QLabel#qtooltip_label {{
    background-color: #0B0B0E;
    background: #0B0B0E;
    color: #F4F4F5;
    border: 1px solid #272730;
    border-radius: 6px;
    padding: 5px 10px;
    font-size: 11px;
    font-weight: 500;
}}

QMainWindow {{
    background-color: #000000;
    border: 1px solid #18181D;
}}

/* Custom Frameless Title Bar */
#CustomTitleBar {{
    background-color: #050507;
    border-bottom: 1px solid #141418;
}}

#CustomTitleText {{
    color: #A1A1AA;
    font-size: 12px;
    font-weight: 600;
    background: transparent;
}}

QPushButton.titlebar-btn {{
    background-color: transparent;
    border: none;
    color: #A1A1AA;
    min-width: 42px;
    max-width: 42px;
    min-height: 32px;
    max-height: 32px;
    margin: 0px;
    padding: 0px;
}}

QPushButton.titlebar-btn:hover {{
    background-color: #121217;
    color: #F4F4F5;
}}

QPushButton.titlebar-btn:pressed {{
    background-color: #18181E;
}}

QPushButton.titlebar-close-btn {{
    background-color: transparent;
    border: none;
    color: #A1A1AA;
    min-width: 44px;
    max-width: 44px;
    min-height: 32px;
    max-height: 32px;
    margin: 0px;
    padding: 0px;
}}

QPushButton.titlebar-close-btn:hover {{
    background-color: rgba(239, 68, 68, 0.85);
    color: #FFFFFF;
}}

QPushButton.titlebar-close-btn:pressed {{
    background-color: #DC2626;
    color: #FFFFFF;
}}

/* Unified Design System Variants */
QFrame[variant="card"] {{
    background-color: #0B0B0E;
    border: 1px solid #18181D;
    border-radius: 12px;
}}

QFrame[variant="card"][clickable="true"]:hover {{
    background-color: #121217;
    border: 1px solid #272730;
}}

QFrame[variant="elevated"] {{
    background-color: #050507;
    border: 1px solid #18181D;
    border-radius: 12px;
}}

QFrame[variant="segmented"] {{
    background-color: #08080A;
    border: 1px solid #18181D;
    border-radius: 8px;
}}

QPushButton[variant="primary"] {{
    background-color: {accent};
    border: none;
    border-radius: 8px;
    color: #FFFFFF;
    font-size: 12px;
    font-weight: 600;
    min-height: 32px;
    padding: 0px 14px;
}}

QPushButton[variant="primary"]:hover {{
    background-color: {accent_hover};
}}

QPushButton[variant="primary"]:pressed {{
    background-color: {accent_pressed};
}}

QPushButton[variant="primary"]:disabled {{
    background-color: #121217;
    border: 1px solid #18181D;
    color: #52525B;
}}

QPushButton[variant="secondary"] {{
    background-color: #121217;
    border: 1px solid #272730;
    border-radius: 8px;
    color: #E4E4E7;
    font-size: 12px;
    font-weight: 600;
    min-height: 32px;
    padding: 0px 12px;
}}

QPushButton[variant="secondary"]:hover {{
    background-color: #18181E;
    border: 1px solid #32323E;
    color: #FFFFFF;
}}

QPushButton[variant="secondary"]:pressed {{
    background-color: #0B0B0E;
}}

QPushButton[variant="ghost"] {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    color: #A1A1AA;
    font-size: 12px;
    font-weight: 500;
    min-height: 28px;
    padding: 0px 10px;
}}

QPushButton[variant="ghost"]:hover {{
    background-color: #121217;
    color: #F4F4F5;
}}

QPushButton[variant="danger"] {{
    background-color: rgba(239, 68, 68, 0.12);
    border: 1px solid rgba(239, 68, 68, 0.25);
    border-radius: 8px;
    color: #EF4444;
    font-size: 12px;
    font-weight: 600;
    min-height: 32px;
    padding: 0px 12px;
}}

QPushButton[variant="danger"]:hover {{
    background-color: rgba(239, 68, 68, 0.20);
    border: 1px solid rgba(239, 68, 68, 0.45);
    color: #FCA5A5;
}}

QPushButton[variant="segment"] {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    color: #A1A1AA;
    font-size: 12px;
    font-weight: 600;
    min-height: 28px;
    padding: 0px 12px;
}}

QPushButton[variant="segment"]:hover {{
    color: #F4F4F5;
}}

QPushButton[variant="segment"][active="true"],
QPushButton[variant="segment"]:checked {{
    background-color: #18181E;
    border: 1px solid #272730;
    color: #FFFFFF;
}}

/* Unified Typography Classes */
QLabel[role="h1"] {{
    color: #F4F4F5;
    font-size: 20px;
    font-weight: 600;
}}

QLabel[role="h2"] {{
    color: #F4F4F5;
    font-size: 14px;
    font-weight: 600;
}}

QLabel[role="subtitle"] {{
    color: #A1A1AA;
    font-size: 12px;
    font-weight: 400;
}}

QLabel[role="caption"] {{
    color: #71717A;
    font-size: 11px;
    font-weight: 500;
}}

QLabel[role="mono"] {{
    color: #A1A1AA;
    font-family: 'JetBrains Mono', 'Consolas', monospace;
    font-size: 11px;
}}

/* Native Controls Replacement (Zero Default Qt Grey/White) */
QCheckBox {{
    color: #E4E4E7;
    font-size: 12px;
    spacing: 8px;
    background: transparent;
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    background-color: #0B0B0E;
    border: 1px solid #272730;
}}

QCheckBox::indicator:hover {{
    border: 1px solid #3F3F46;
}}

QCheckBox::indicator:checked {{
    background-color: {accent};
    border: 1px solid {accent};
    {check_rule}
}}

QLineEdit, QPlainTextEdit, QTextEdit {{
    background-color: #121217;
    border: 1px solid #22222A;
    border-radius: 8px;
    padding: 7px 12px;
    color: #F4F4F5;
    font-size: 13px;
    selection-background-color: {accent};
}}

QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus {{
    border: 1px solid {accent};
    background-color: #121217;
}}

QComboBox, QDateTimeEdit, QSpinBox {{
    background-color: #121217;
    border: 1px solid #22222A;
    border-radius: 8px;
    padding: 0px 10px;
    min-height: 34px;
    color: #F4F4F5;
    font-size: 12px;
}}

QComboBox:hover, QDateTimeEdit:hover, QSpinBox:hover {{
    border: 1px solid #272730;
}}

QComboBox:focus, QDateTimeEdit:focus, QSpinBox:focus {{
    border: 1px solid {accent};
}}

QComboBox::drop-down, QDateTimeEdit::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 24px;
    border: none;
    background: transparent;
}}

QComboBox::down-arrow, QDateTimeEdit::down-arrow {{
    width: 12px;
    height: 12px;
    {down_rule}
}}

QDateTimeEdit::up-button, QSpinBox::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 20px;
    border: none;
    background: transparent;
}}

QDateTimeEdit::down-button, QSpinBox::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 20px;
    border: none;
    background: transparent;
}}

QDateTimeEdit::up-arrow, QSpinBox::up-arrow {{
    width: 10px;
    height: 10px;
    {up_rule}
}}

QComboBox QAbstractItemView {{
    background-color: #0B0B0E;
    border: 1px solid #272730;
    border-radius: 8px;
    color: #F4F4F5;
    selection-background-color: #18181E;
    selection-color: #FFFFFF;
    padding: 4px;
    outline: none;
}}

QProgressBar {{
    background-color: #121217;
    border: none;
    border-radius: 2px;
    min-height: 4px;
    max-height: 6px;
    text-align: center;
}}

QProgressBar::chunk {{
    background-color: {accent};
    border-radius: 2px;
}}

QSlider::groove:horizontal {{
    background: #1E1E26;
    height: 4px;
    border-radius: 2px;
}}

QSlider::sub-page:horizontal {{
    background: {accent};
    height: 4px;
    border-radius: 2px;
}}

QSlider::handle:horizontal {{
    background: #FFFFFF;
    border: 1px solid rgba(0, 0, 0, 0.35);
    width: 10px;
    height: 10px;
    margin: -3px 0;
    border-radius: 5px;
}}

QSlider::handle:horizontal:hover {{
    width: 12px;
    height: 12px;
    margin: -4px 0;
    border-radius: 6px;
}}

/* Sidebar Container & Navigation */
#SidebarContainer {{
    background-color: #050507;
    border-right: 1px solid #141418;
}}

#BrandTitle {{
    color: #F4F4F5;
    font-size: 14px;
    font-weight: 600;
    background: transparent;
}}

#BrandSubtitle {{
    color: #71717A;
    font-family: 'JetBrains Mono', 'Consolas', monospace;
    font-size: 10px;
    font-weight: 500;
    letter-spacing: 0.5px;
    background: transparent;
}}

#SidebarSectionLabel {{
    color: #52525B;
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 0.9px;
    padding-left: 10px;
    margin-top: 8px;
    margin-bottom: 4px;
    background: transparent;
}}

QPushButton.sidebar-btn {{
    background-color: transparent;
    color: #A1A1AA;
    text-align: left;
    padding: 0px 12px 0px 14px;
    border-radius: 8px;
    border: none;
    font-size: 13px;
    font-weight: 500;
    margin: 1px 4px;
    min-height: 36px;
    max-height: 36px;
}}

QPushButton.sidebar-btn:hover {{
    background-color: #121217;
    color: #F4F4F5;
}}

QPushButton.sidebar-btn:pressed {{
    background-color: #18181E;
    color: #FFFFFF;
}}

QPushButton.sidebar-btn[active="true"] {{
    background-color: #121217;
    color: #FFFFFF;
    font-weight: 600;
}}

#SidebarStatsCard {{
    background-color: #0B0B0E;
    border: 1px solid #18181D;
    border-radius: 12px;
    padding: 8px 10px;
    margin: 4px 4px;
}}

#SidebarStatsTitle {{
    color: #71717A;
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 0.6px;
    background: transparent;
}}

QProgressBar.sidebar-progress {{
    background-color: #18181D;
    border: none;
    border-radius: 2px;
    min-height: 4px;
    max-height: 4px;
    text-align: center;
}}

QProgressBar.sidebar-progress::chunk {{
    background-color: {accent};
    border-radius: 2px;
}}

/* Header styling */
#HeaderContainer {{
    background-color: #050507;
    border: none;
    border-bottom: 1px solid #141418;
}}

#ComputerNameButton {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 5px 10px;
    color: #A1A1AA;
    font-size: 12px;
    font-weight: 500;
}}

#ComputerNameButton:hover {{
    background-color: #121217;
    border: 1px solid #18181D;
    color: #F4F4F5;
}}

#StatusBadge {{
    background-color: #0B0B0E;
    border: 1px solid #18181D;
    border-radius: 6px;
    padding: 4px 10px;
    color: #E4E4E7;
    font-family: 'JetBrains Mono', 'Consolas', monospace;
    font-size: 11px;
    font-weight: 600;
}}

#UserProfileButton {{
    background-color: #0B0B0E;
    border: 1px solid #18181D;
    border-radius: 8px;
    padding: 5px 12px;
    color: #E4E4E7;
    font-size: 12px;
    font-weight: 500;
}}

#UserProfileButton:hover {{
    background-color: #121217;
    border: 1px solid #272730;
    color: #FFFFFF;
}}

/* Chat Scroll Area & Transparent Viewport */
#ChatScrollArea {{
    background-color: transparent;
    border: none;
}}

#ChatContainerWidget {{
    background-color: transparent;
}}

/* Custom 5px Scrollbar */
QScrollBar:vertical {{
    border: none;
    background: #050507;
    width: 6px;
    margin: 0px;
}}

QScrollBar::handle:vertical {{
    background: #22222A;
    min-height: 24px;
    border-radius: 3px;
}}

QScrollBar::handle:vertical:hover {{
    background: #3A3A46;
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    border: none;
    background: none;
    height: 0px;
    width: 0px;
}}

QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: none;
}}

QScrollBar:horizontal {{
    border: none;
    background: #050507;
    height: 6px;
    margin: 0px;
}}

QScrollBar::handle:horizontal {{
    background: #22222A;
    min-width: 24px;
    border-radius: 3px;
}}

QScrollBar::handle:horizontal:hover {{
    background: #3A3A46;
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    border: none;
    background: none;
    width: 0px;
    height: 0px;
}}

QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: none;
}}

/* Raycast-style Centered Chat Input Dock */
#InputBarContainer {{
    background-color: transparent;
    border: none;
    padding: 8px 24px 20px 24px;
}}

#InputDockCapsule {{
    background-color: #121217;
    border: 1px solid #22222A;
    border-radius: 14px;
}}

#InputDockCapsule[focused="true"] {{
    border: 1px solid {accent};
}}

#ChatInput {{
    background-color: transparent;
    border: none;
    padding: 8px 10px;
    color: #F4F4F5;
    font-size: 13px;
    selection-background-color: {accent};
}}

#ChatInput:focus {{
    border: none;
    background-color: transparent;
}}

#SendButton {{
    background-color: {accent};
    border: none;
    border-radius: 10px;
    color: #FFFFFF;
    min-width: 34px;
    max-width: 34px;
    min-height: 34px;
    max-height: 34px;
    padding: 0px;
}}

#SendButton:hover {{
    background-color: {accent_hover};
}}

#SendButton:pressed {{
    background-color: {accent_pressed};
}}

#SendButton:disabled {{
    background-color: #18181E;
    color: #52525B;
}}

/* Dialog styling */
QDialog {{
    background-color: #050507;
    border: 1px solid #22222A;
    border-radius: 14px;
}}

QLineEdit.dialog-input {{
    background-color: #08080A;
    border: 1px solid #1E1E24;
    border-radius: 8px;
    padding: 8px 12px;
    color: #F4F4F5;
    font-size: 13px;
}}

QLineEdit.dialog-input:focus {{
    border: 1px solid {accent};
}}

QPushButton.dialog-save-btn {{
    background-color: {accent};
    border: none;
    border-radius: 8px;
    color: #FFFFFF;
    font-size: 12px;
    font-weight: 600;
    min-height: 32px;
    padding: 0px 16px;
}}

QPushButton.dialog-save-btn:hover {{
    background-color: {accent_hover};
}}

QPushButton.dialog-cancel-btn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    color: #A1A1AA;
    font-size: 12px;
    font-weight: 500;
    min-height: 32px;
    padding: 0px 14px;
}}

QPushButton.dialog-cancel-btn:hover {{
    background-color: #121217;
    color: #F4F4F5;
}}

/* View Containers */
#MemoryCleanerViewContainer,
#DiskCleanerViewContainer,
#UtilitiesViewContainer,
#UtilitiesScrollArea,
#UtilitiesCardsContainer,
#TodoViewContainer,
#ScenarioViewContainer,
#SettingsViewContainer,
#IntegrationsViewContainer,
#AutomationHubViewContainer {{
    background-color: #000000;
    border: none;
}}

#MemoryStatsCard,
#UtilityCard {{
    background-color: #0B0B0E;
    border: 1px solid #18181D;
    border-radius: 12px;
}}

#UtilityCard:hover {{
    border: 1px solid #272730;
    background-color: #121217;
}}

#UtilityTitle {{
    color: #F4F4F5;
    font-size: 13px;
    font-weight: 600;
}}

#UtilityDescription {{
    color: #A1A1AA;
    font-size: 12px;
}}

#UtilityCategoryBadge {{
    background-color: #121217;
    color: #71717A;
    border: 1px solid #1E1E24;
    border-radius: 6px;
    padding: 2px 6px;
    font-size: 10px;
    font-weight: 500;
}}

#UtilitySearchEdit {{
    background-color: #08080A;
    border: 1px solid #1E1E24;
    border-radius: 8px;
    color: #F4F4F5;
    min-height: 34px;
    padding: 0px 12px;
    font-size: 12px;
}}

#UtilitySearchEdit:focus {{
    border: 1px solid {accent};
}}

QPushButton.filter-chip {{
    background-color: #0B0B0E;
    border: 1px solid #18181D;
    border-radius: 6px;
    color: #A1A1AA;
    min-height: 26px;
    max-height: 26px;
    padding: 0px 10px;
    font-size: 11px;
    font-weight: 500;
}}

QPushButton.filter-chip:hover {{
    background-color: #121217;
    border: 1px solid #272730;
    color: #F4F4F5;
}}

QPushButton.filter-chip[active="true"] {{
    background-color: {accent};
    border: 1px solid {accent};
    color: #FFFFFF;
    font-weight: 600;
}}

/* Unified Tree / Process List Surfaces */
QTreeWidget, QListWidget {{
    background-color: #0B0B0E;
    border: 1px solid #18181D;
    border-radius: 12px;
    color: #F4F4F5;
    outline: none;
}}

QTreeWidget::item, QListWidget::item {{
    min-height: 36px;
    border-bottom: 1px solid #141419;
    padding: 4px 8px;
}}

QTreeWidget::item:hover, QListWidget::item:hover {{
    background-color: #121217;
}}

QTreeWidget::item:selected, QListWidget::item:selected {{
    background-color: {accent_tint};
    color: #FFFFFF;
}}

QTreeWidget::indicator, QListWidget::indicator {{
    width: 15px;
    height: 15px;
    border-radius: 4px;
    background-color: #121217;
    border: 1px solid #2C2C36;
}}

QTreeWidget::indicator:checked, QListWidget::indicator:checked {{
    background-color: {accent};
    border: 1px solid {accent};
    {check_rule}
}}

QHeaderView::section {{
    background-color: #0B0B0E;
    color: #71717A;
    border: none;
    border-bottom: 1px solid #18181D;
    padding: 8px 10px;
    font-size: 11px;
    font-weight: 600;
}}

QTableCornerButton::section {{
    background-color: #0B0B0E;
    border: none;
}}

/* QTabWidget minimal styling */
QTabWidget::pane {{
    border: none;
    background: transparent;
}}

QTabBar::tab {{
    background-color: transparent;
    color: #A1A1AA;
    padding: 8px 14px;
    border-radius: 6px;
    font-size: 12px;
    font-weight: 600;
}}

QTabBar::tab:hover {{
    color: #F4F4F5;
    background-color: #121217;
}}

QTabBar::tab:selected {{
    background-color: #18181E;
    color: #FFFFFF;
    border: 1px solid #272730;
}}
"""


GLOBAL_STYLE = build_global_stylesheet(overdrive=False)
DARK_THEME_QSS = GLOBAL_STYLE


class _ToggleTrack(QWidget):
    """Animated 38x20px pill toggle track (180ms OutCubic)."""

    clicked = Signal()

    def __init__(self, checked: bool = False, accent: str = "#8B5CF6", parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(38, 20)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._checked = bool(checked)
        self._pos = 1.0 if self._checked else 0.0
        self._accent = QColor(accent)
        self._hovered = False
        self._anim = QPropertyAnimation(self, b"thumb_pos", self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _get_pos(self) -> float:
        return self._pos

    def _set_pos(self, val: float) -> None:
        self._pos = max(0.0, min(1.0, float(val)))
        self.update()

    thumb_pos = Property(float, _get_pos, _set_pos)

    def set_checked(self, checked: bool, animate: bool = True) -> None:
        target = 1.0 if checked else 0.0
        self._checked = bool(checked)
        self._anim.stop()
        if animate and self.isVisible():
            self._anim.setStartValue(self._pos)
            self._anim.setEndValue(target)
            self._anim.start()
        else:
            self._pos = target
            self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        t = self._pos
        off_bg = QColor("#18181E")
        on_bg = self._accent
        bg = QColor(
            int(off_bg.red() + (on_bg.red() - off_bg.red()) * t),
            int(off_bg.green() + (on_bg.green() - off_bg.green()) * t),
            int(off_bg.blue() + (on_bg.blue() - off_bg.blue()) * t),
        )
        border = QColor(self._accent) if self._checked else QColor("#2A2A35" if self._hovered else "#22222A")
        p.setBrush(bg)
        p.setPen(QPen(border, 1.0))
        p.drawRoundedRect(QRectF(0.5, 0.5, 37.0, 19.0), 9.5, 9.5)

        knob_x = 3.0 + t * 18.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(knob_x, 3.0, 14.0, 14.0))


class ToggleSwitch(QWidget):
    """Drop-in QCheckBox replacement with animated Toggle Switch + optional label."""

    toggled = Signal(bool)
    stateChanged = Signal(int)

    def __init__(self, text: str = "", parent: QWidget | None = None, accent: str = "#8B5CF6"):
        super().__init__(parent)
        self._checked = False
        self._text = text
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(10)

        self.track = _ToggleTrack(checked=False, accent=accent, parent=self)
        self.track.clicked.connect(self.toggle)
        lay.addWidget(self.track)

        self.label = QLabel(text, self)
        self.label.setStyleSheet("color: #E4E4E7; font-size: 12px; background: transparent; border: none;")
        self.label.setVisible(bool(text))
        lay.addWidget(self.label, 1)

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, checked: bool) -> None:
        val = bool(checked)
        changed = val != self._checked
        self._checked = val
        self.track.set_checked(val, animate=self.isVisible())
        if changed and not self.signalsBlocked():
            self.toggled.emit(val)
            self.stateChanged.emit(2 if val else 0)

    def toggle(self) -> None:
        self.setChecked(not self._checked)

    def setText(self, text: str) -> None:
        self._text = text
        self.label.setText(text)
        self.label.setVisible(bool(text))

    def text(self) -> str:
        return self._text

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle()
            event.accept()
            return
        super().mousePressEvent(event)


class ThinSlider(QWidget):
    """Drop-in QSlider(Horizontal) replacement: 4px track + 10px->12px hover knob."""

    valueChanged = Signal(int)
    sliderPressed = Signal()
    sliderReleased = Signal()

    def __init__(self, orientation=Qt.Orientation.Horizontal, parent: QWidget | None = None, accent: str = "#8B5CF6"):
        super().__init__(parent)
        self._min = 0
        self._max = 100
        self._step = 1
        self._value = 0
        self._accent = QColor(accent)
        self._hovered = False
        self._dragging = False
        self.setFixedHeight(20)
        self.setMinimumWidth(80)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)

    def minimum(self) -> int:
        return self._min

    def maximum(self) -> int:
        return self._max

    def setMinimum(self, val: int) -> None:
        self._min = int(val)
        self.setValue(self._value)

    def setMaximum(self, val: int) -> None:
        self._max = int(val)
        self.setValue(self._value)

    def setRange(self, lo: int, hi: int) -> None:
        self._min = int(lo)
        self._max = max(int(lo) + 1, int(hi))
        self.setValue(self._value)

    def setSingleStep(self, step: int) -> None:
        self._step = max(1, int(step))

    def value(self) -> int:
        return self._value

    def setValue(self, val: int) -> None:
        clamped = max(self._min, min(self._max, int(val)))
        changed = clamped != self._value
        self._value = clamped
        self.update()
        if changed and not self.signalsBlocked():
            self.valueChanged.emit(clamped)

    def _x_to_val(self, x: float) -> int:
        pad = 6.0
        usable = max(1.0, float(self.width()) - 2.0 * pad)
        ratio = max(0.0, min(1.0, (x - pad) / usable))
        raw = self._min + ratio * (self._max - self._min)
        if self._step > 1:
            raw = round(raw / self._step) * self._step
        return max(self._min, min(self._max, int(round(raw))))

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self.sliderPressed.emit()
            self.setValue(self._x_to_val(event.position().x()))
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            self.setValue(self._x_to_val(event.position().x()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self.sliderReleased.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)

        cy = self.height() / 2.0
        pad = 6.0
        track_w = max(1.0, float(self.width()) - 2.0 * pad)
        top_y = cy - 2.0

        p.setBrush(QColor("#1E1E26"))
        p.drawRoundedRect(QRectF(pad, top_y, track_w, 4.0), 2.0, 2.0)

        span = max(1, self._max - self._min)
        ratio = max(0.0, min(1.0, (self._value - self._min) / float(span)))
        fill_w = track_w * ratio
        if fill_w > 0.5:
            p.setBrush(self._accent)
            p.drawRoundedRect(QRectF(pad, top_y, fill_w, 4.0), 2.0, 2.0)

        r = 6.0 if (self._hovered or self._dragging) else 5.0
        p.setBrush(QColor("#FFFFFF"))
        p.setPen(QPen(QColor(0, 0, 0, 90), 1.0))
        p.drawEllipse(QPointF(pad + fill_w, cy), r, r)
