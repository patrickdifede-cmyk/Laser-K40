"""Procedural crisp SVG QIcon generator (zero external PNG dependencies)."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_SVG_ICONS = {
    "select": '<path d="M5 3l14 9-6 1.5L10 20z" fill="{c}" stroke="{s}" stroke-width="1.4" stroke-linejoin="round"/>',
    "rect": '<rect x="4" y="6" width="16" height="12" rx="1.5" fill="none" stroke="{c}" stroke-width="2"/>',
    "ellipse": '<ellipse cx="12" cy="12" rx="8.5" ry="6.5" fill="none" stroke="{c}" stroke-width="2"/>',
    "line": '<line x1="4" y1="20" x2="20" y2="4" stroke="{c}" stroke-width="2.2" stroke-linecap="round"/>',
    "polygon": '<polygon points="12,3 20,8 17,19 7,19 4,8" fill="none" stroke="{c}" stroke-width="2" stroke-linejoin="round"/>',
    "text": '<path d="M5 6h14M12 6v13M9 19h6" fill="none" stroke="{c}" stroke-width="2.2" stroke-linecap="round"/>',
    "import": '<path d="M12 3v12m0 0l-4-4m4 4l4-4M4 17v2a2 2 0 002 2h12a2 2 0 002-2v-2" fill="none" stroke="{c}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
    "image": '<rect x="3" y="5" width="18" height="14" rx="2" fill="none" stroke="{c}" stroke-width="1.8"/><circle cx="8.5" cy="10" r="1.8" fill="{c}"/><path d="M4 17l5-5 4 4 3-3 4 4" fill="none" stroke="{c}" stroke-width="1.8" stroke-linejoin="round"/>',
    "save": '<path d="M5 4h11l3 3v13H5z" fill="none" stroke="{c}" stroke-width="1.8" stroke-linejoin="round"/><rect x="8" y="4" width="6" height="5" fill="none" stroke="{c}" stroke-width="1.5"/><rect x="8" y="13" width="8" height="7" fill="none" stroke="{c}" stroke-width="1.5"/>',
    "open": '<path d="M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z" fill="none" stroke="{c}" stroke-width="1.8" stroke-linejoin="round"/>',
    "new": '<path d="M6 3h8l4 4v14H6z" fill="none" stroke="{c}" stroke-width="1.8" stroke-linejoin="round"/><path d="M14 3v4h4M12 11v6M9 14h6" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>',
    "undo": '<path d="M8 7L4 11l4 4" fill="none" stroke="{c}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/><path d="M4 11h10a5 5 0 010 10h-3" fill="none" stroke="{c}" stroke-width="2" stroke-linecap="round"/>',
    "redo": '<path d="M16 7l4 4-4 4" fill="none" stroke="{c}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/><path d="M20 11H10a5 5 0 000 10h3" fill="none" stroke="{c}" stroke-width="2" stroke-linecap="round"/>',
    "zoom_fit": '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" fill="none" stroke="{c}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/><rect x="8" y="8" width="8" height="8" fill="none" stroke="{c}" stroke-width="1.5"/>',
    "play": '<polygon points="7,4 20,12 7,20" fill="{c}"/>',
    "frame": '<rect x="4" y="4" width="16" height="16" rx="1" fill="none" stroke="{c}" stroke-width="2" stroke-dasharray="4 3"/>',
    "mirror_h": '<path d="M12 3v18M9 7L4 17h5zM15 7l5 10h-5z" fill="none" stroke="{c}" stroke-width="1.7" stroke-linejoin="round"/>',
    "mirror_v": '<path d="M3 12h18M7 9l10-5v5zM7 15l10 5v-5z" fill="none" stroke="{c}" stroke-width="1.7" stroke-linejoin="round"/>',
    "settings": '<circle cx="12" cy="12" r="3.2" fill="none" stroke="{c}" stroke-width="2"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1" stroke="{c}" stroke-width="2" stroke-linecap="round"/>',
    "home": '<path d="M3 11l9-7 9 7v9a1 1 0 01-1 1h-5v-6H9v6H4a1 1 0 01-1-1z" fill="none" stroke="{c}" stroke-width="1.8" stroke-linejoin="round"/>',
    "trash": '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
    "copy": '<rect x="8" y="8" width="12" height="12" rx="1.5" fill="none" stroke="{c}" stroke-width="1.8"/><path d="M16 8V5a1 1 0 00-1-1H5a1 1 0 00-1 1v10a1 1 0 001 1h3" fill="none" stroke="{c}" stroke-width="1.8"/>',
    "laser": '<circle cx="12" cy="12" r="4" fill="{c}"/><path d="M12 2v5M12 17v5M2 12h5M17 12h5M5 5l3.5 3.5M15.5 15.5L19 19M5 19l3.5-3.5M15.5 8.5L19 5" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>',
    "egv": '<path d="M7 4h10l3 3v13H4V4z" fill="none" stroke="{c}" stroke-width="1.8"/><path d="M8 11h8M8 15h5" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>',
    "center": '<circle cx="12" cy="12" r="6" fill="none" stroke="{c}" stroke-width="1.8"/><path d="M12 3v4M12 17v4M3 12h4M17 12h4" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>',
}


def make_icon(name: str, color: str = "#E5E7EB", size: int = 24) -> QIcon:
    body = _SVG_ICONS.get(name, _SVG_ICONS["rect"]).format(c=color, s="#111827")
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="{size}" height="{size}">{body}</svg>'
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixmap = QPixmap(QSize(size * 2, size * 2))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2.0)
    return QIcon(pixmap)
