"""Sanitize email HTML for an isolated, script-free reader. No network access."""
import base64
import binascii
import re
from html import escape
from html.parser import HTMLParser
from urllib.parse import urlsplit

from providers import MAX_HTML, MAX_INLINE_TOTAL, MAX_INLINE_IMAGE, normalize_cid, _raster_data_url

TAGS = frozenset("a abbr b blockquote br caption center code dd del div dl dt em font h1 h2 h3 h4 h5 h6 hr i img ins li ol p pre s small span strike strong sub sup table tbody td tfoot th thead tr u ul".split())
VOID = {"br", "hr", "img"}
HIDDEN = {"head", "script", "style", "template", "iframe", "object", "svg", "math", "noscript", "form", "textarea", "button", "select", "video", "audio", "canvas"}
CSS = frozenset("color background-color font-family font-size font-weight font-style line-height letter-spacing text-align text-decoration text-transform vertical-align white-space width max-width min-width height max-height margin margin-top margin-right margin-bottom margin-left padding padding-top padding-right padding-bottom padding-left border border-top border-right border-bottom border-left border-width border-style border-color border-radius border-collapse border-spacing table-layout list-style-type".split())
# No strings, escapes, comments, resource references, custom properties or CSS functions,
# except simple color functions. Inline formatting is retained, not arbitrary CSS.
CSS_VALUE = re.compile(r"^[\w\s#.,%+\-]+$", re.ASCII)
COLOR = re.compile(r"^(?:rgba?|hsla?)\([\d\s.,%+\-]+\)$", re.I)
DIMENSION = re.compile(r"^\d{1,5}(?:\.\d+)?%?$")
DATA = re.compile(r"data:(image/(?:png|jpeg|gif|webp));base64,([A-Za-z0-9+/=\s]+)\Z", re.I)

def safe_style(style):
    result = []
    for declaration in style[:8192].split(";"):
        key, sep, value = declaration.partition(":")
        key, value = key.strip().lower(), value.strip()
        if sep and key in CSS and len(value) <= 200 and (CSS_VALUE.fullmatch(value) or COLOR.fullmatch(value)):
            result.append(f"{key}:{value}")
    return ";".join(result)

def safe_url(value, schemes):
    if not value or len(value) > 8192 or any(c.isspace() or ord(c) < 32 or c == "\\" for c in value):
        return ""
    try:
        p = urlsplit(value)
        if p.scheme.lower() in schemes and p.hostname and not p.username and not p.password:
            return value
    except ValueError:
        pass
    return ""

def safe_data(value):
    if len(value) > MAX_INLINE_IMAGE * 2:
        return None
    match = DATA.fullmatch(value)
    if not match:
        return None
    try:
        data = base64.b64decode(re.sub(r"\s+", "", match[2]), validate=True)
    except (ValueError, binascii.Error):
        return None
    return _raster_data_url(match[1], data)

class EmailHTML(HTMLParser):
    def __init__(self, images):
        super().__init__(convert_charrefs=True)
        self.images = images
        self.out = []
        self.hidden = []
        self.stack = []
        self.remote_count = 0
        self.inline_size = 0

    def handle_starttag(self, tag, attrs):
        if self.hidden:
            if tag in HIDDEN:
                self.hidden.append(tag)
            return
        if tag in HIDDEN:
            self.hidden.append(tag)
            return
        if tag not in TAGS:
            return
        values = {k: v or "" for k, v in attrs}
        kept = {}
        for key in ("title", "alt"):
            if key in values:
                kept[key] = values[key][:1000]
        for key in ("width", "height", "colspan", "rowspan", "cellpadding", "cellspacing", "border"):
            if key in values and DIMENSION.fullmatch(values[key]):
                kept[key] = values[key]
        for key in ("align", "valign", "dir"):
            if values.get(key, "").lower() in {"left", "right", "center", "justify", "top", "middle", "bottom", "ltr", "rtl", "auto"}:
                kept[key] = values[key].lower()
        for key in ("bgcolor", "color", "face", "size"):
            if key in values and len(values[key]) <= 100 and CSS_VALUE.fullmatch(values[key]):
                kept[key] = values[key]
        style = safe_style(values.get("style", ""))
        if style:
            kept["style"] = style
        if tag == "a":
            href = safe_url(values.get("href", "").strip(), {"http", "https"})
            if href:
                kept.update(href=href, target="_blank", rel="noopener noreferrer")
        if tag == "img":
            src = values.get("src", "").strip()
            if src.lower().startswith("cid:"):
                src = self.images.get(normalize_cid(src), "")
            data = safe_data(src) if src.lower().startswith("data:") else None
            if data and self.inline_size + len(data) <= MAX_INLINE_TOTAL * 4 // 3 + 1024:
                kept["src"] = data
                self.inline_size += len(data)
            elif safe_url(src, {"https"}):
                kept["data-harbor-remote-src"] = src
                self.remote_count += 1
            else:
                kept.setdefault("alt", "Image unavailable")
            kept["referrerpolicy"] = "no-referrer"
            kept["loading"] = "lazy"
        self.out.append("<" + tag + "".join(f' {k}="{escape(v, quote=True)}"' for k, v in kept.items()) + ">")
        if tag not in VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self.hidden:
            if tag in self.hidden:
                # Skip until the matching blocked element is closed.
                idx = len(self.hidden) - 1 - self.hidden[::-1].index(tag)
                del self.hidden[idx:]
            return
        if tag in self.stack:
            while self.stack:
                last = self.stack.pop()
                self.out.append("</" + last + ">")
                if last == tag:
                    break

    def handle_data(self, data):
        if not self.hidden:
            self.out.append(escape(data))

    def finish(self):
        while self.stack:
            self.out.append("</" + self.stack.pop() + ">")
        return "".join(self.out), self.remote_count

def sanitize_email(raw, images=None):
    if not isinstance(raw, str) or not raw or len(raw.encode("utf-8", errors="replace")) > MAX_HTML:
        return "", 0
    parser = EmailHTML(images if isinstance(images, dict) else {})
    try:
        parser.feed(raw)
        parser.close()
        return parser.finish()
    except (ValueError, AssertionError, RecursionError, TypeError):
        return "", 0
