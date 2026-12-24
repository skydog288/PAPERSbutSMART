"""
Liniensymbole der Oberfläche. In Vorlagen: {{ '🗓' | symbol }} – das Zeichen wird durch das passende Bild aus
static/symbole.svg ersetzt (Lucide, siehe static/LIZENZ-symbole.txt). Zeichen ohne Bild bleiben, wie sie sind.
"""
from flask import url_for
from markupsafe import Markup, escape

SYMBOLE = {
    "⬇": "download",
    "⬆": "upload",
    "⚠": "triangle-alert",
    "🔒": "lock",
    "🔑": "key-round",
    "📊": "chart-column",
    "📑": "files",
    "💶": "euro",
    "🗓": "calendar-days",
    "🖨": "printer",
    "☎": "phone",
    "🪄": "wand-sparkles",
    "🛡": "shield-check",
    "🏠": "house",
    "📎": "paperclip",
    "🔧": "wrench",
    "🏘": "building-2",
    "🏡": "building",
    "📈": "trending-up",
    "🛒": "shopping-cart",
    "💾": "database-backup",
    "✉": "mail",
    "🗑": "trash-2",
    "📷": "camera",
    "📧": "mail",
    "🛞": "disc-3",
    "🌐": "globe",
    "🧾": "receipt-text",
    "🏦": "landmark",
    "ℹ": "info",
    "♻": "rotate-ccw",
    "🎯": "target",
    "📜": "scroll-text",
    "⚙": "settings",
    "📄": "file-text",
    "⛽": "fuel",
    "🔍": "search",
    "🚘": "car-front",
    "🧩": "blocks",
    "🚗": "car",
    "💼": "briefcase-business",
    "🌅": "sunrise",
    "🆘": "siren",
    "⚖": "scale",
    "👤": "user-round",
    "🕒": "clock",
    "🔐": "shield-half",
    "✏": "pencil",
    "💥": "zap",
    "📟": "gauge",
    "📲": "smartphone",
    "📕": "book-heart",
    "💡": "lightbulb",
    "⏰": "alarm-clock",
    "💻": "laptop",
    "🔁": "repeat",
}


def symbol(zeichen):
    name = SYMBOLE.get(str(zeichen or "").rstrip("\ufe0f"))
    if not name:
        return escape(zeichen or "")
    return Markup('<svg class="sym" aria-hidden="true"><use href="{}#{}"></use></svg>').format(
        url_for("static", filename="symbole.svg"), name)
