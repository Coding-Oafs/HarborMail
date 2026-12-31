"""Harbor Mail's real mail transports. Standard-library only.

Provider secrets are supplied by the caller from its private vault, never logged
or persisted here. Remote TLS is verified with the platform trust store. Proton
Bridge is loopback-only and uses a user-supplied, explicitly pinned certificate.
"""

import base64
import binascii
import hashlib
import hmac
import imaplib
import json
import re
import smtplib
import ssl
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import formataddr, formatdate, getaddresses, make_msgid, parsedate_to_datetime
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


class ProviderError(Exception):
    """A user-facing provider error. Do not include raw server replies or secrets."""


class ProviderAuthError(ProviderError):
    """Authorization was rejected; credentials may need replacing or refreshing."""


def normalize_gmail_app_password(value):
    """Google displays its 16-character app password in groups of four."""
    # Copying the code from a browser can include non-breaking spaces or invisible
    # formatting characters. Remove those, never print or return the input on error.
    password = re.sub(r"[\s\u200b\u200c\u200d\ufeff]+", "", str(value or ""))
    if not re.fullmatch(r"[A-Za-z0-9]{16}", password):
        raise ProviderAuthError("Gmail app passwords must contain 16 characters. Paste the complete app password generated for this Google account, not your regular password.")
    return password


def gmail_auth_error(error, oauth=False, protocol="IMAP"):
    """Translate known Google response markers; never show raw server text."""
    reason = str(error).lower()
    if "web browser" in reason or "webloginrequired" in reason or "browser sign-in" in reason or "suspicious" in reason:
        return ProviderAuthError("Google requires a browser security check. Review your Google Account's recent security activity, confirm any attempt you recognize, then Refresh or Reconnect Harbor Mail.")
    if "application-specific password" in reason or "app password required" in reason:
        return ProviderAuthError("Google requires an app-specific password for this login. Use a newly generated 16-character app password for this exact mailbox, or select Google OAuth when reconnecting.")
    if "logindisabled" in reason or "oauth" in reason and "required" in reason:
        return ProviderAuthError("Google requires OAuth for this connection. Select Google OAuth when reconnecting this Gmail account.")
    if oauth:
        return ProviderAuthError(f"Google rejected the {protocol} OAuth authorization. Reconnect with Google OAuth and confirm that you select the matching Gmail account.")
    marker = " (AUTHENTICATIONFAILED)" if "authenticationfailed" in reason else ""
    return ProviderAuthError(f"Google rejected the {protocol} app-password login{marker}. Verify it was generated under this Gmail account, then use Reconnect with a fresh app password. If it is still rejected, use Google OAuth.")


LIMITS = {"inbox": 80, "sent": 60, "archive": 60, "trash": 40}
MAX_MESSAGE = 32 * 1024 * 1024
MAX_UPLOAD = 20 * 1024 * 1024
TIMEOUT = 25
# Display data is smaller than the transport limit. Inline images are included
# only if referenced by the selected HTML body, with no remote image fetches.
MAX_HTML = 1024 * 1024
MAX_INLINE_IMAGE = 4 * 1024 * 1024
MAX_INLINE_TOTAL = 8 * 1024 * 1024
MAX_INLINE_COUNT = 32
RASTER_TYPES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})


def _stable(*parts):
    return hashlib.sha256("\x1f".join(str(p) for p in parts).encode()).hexdigest()[:40]


def _utc(value):
    try:
        d = parsedate_to_datetime(str(value))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError, OverflowError):
        return "1970-01-01T00:00:00+00:00"


def _header(msg, name):
    try:
        return str(msg.get(name, ""))
    except (ValueError, LookupError):
        return ""


def _addresses(value):
    if not value:
        return []
    values = value if isinstance(value, (list, tuple)) else [value]
    result = []
    for item in values:
        if isinstance(item, dict):
            item = formataddr((str(item.get("name", "")), str(item.get("address", item.get("email", "")))))
        item = str(item)
        if "\r" in item or "\n" in item:
            raise ProviderError("Email addresses cannot contain line breaks.")
        for name, address in getaddresses([item]):
            if not address or "@" not in address or any(c.isspace() for c in address):
                raise ProviderError("Enter a valid recipient email address.")
            result.append((name, address))
    return result


def _send_fields(payload):
    to = _addresses(payload.get("to"))
    cc = _addresses(payload.get("cc"))
    if not to:
        raise ProviderError("Add at least one recipient.")
    subject = str(payload.get("subject", ""))
    if "\r" in subject or "\n" in subject:
        raise ProviderError("The subject must be a single line.")
    body = str(payload.get("body", ""))
    if len(body.encode("utf-8")) > MAX_UPLOAD:
        raise ProviderError("The message is too large.")
    attachments = []
    size = 0
    for item in payload.get("attachments") or []:
        if not isinstance(item, dict):
            raise ProviderError("Invalid attachment.")
        name = _filename(item.get("name", ""))
        ctype = str(item.get("type") or "application/octet-stream").split(";", 1)[0].strip().lower()
        if not re.fullmatch(r"[a-z0-9.+_-]+/[a-z0-9.+_-]+", ctype):
            ctype = "application/octet-stream"
        try:
            data = base64.b64decode(str(item.get("data", "")), validate=True)
        except (ValueError, binascii.Error):
            raise ProviderError("An attachment could not be decoded.") from None
        size += len(data)
        if size > MAX_UPLOAD:
            raise ProviderError("Total attachments must be 20 MB or less.")
        attachments.append((name, ctype, data))
    return to, cc, subject, body, attachments


def _filename(name):
    name = str(name or "attachment").replace("\\", "/").rsplit("/", 1)[-1]
    return re.sub(r"[\x00-\x1f\x7f<>:\"|?*]", "_", name).strip(" .")[:180] or "attachment"


class _PlainHTML(HTMLParser):
    """Display HTML email as text. Never execute or load email content."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "head", "template", "noscript"}:
            self.hidden += 1
        elif not self.hidden and tag in {"p", "div", "br", "li", "tr", "table", "blockquote", "h1", "h2", "h3", "hr"}:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "head", "template", "noscript"} and self.hidden:
            self.hidden -= 1
        elif not self.hidden and tag in {"p", "div", "li", "tr", "blockquote", "h1", "h2", "h3"}:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.out.append(data)


def _html_text(value):
    parser = _PlainHTML()
    try:
        parser.feed(value)
        parser.close()
    except (ValueError, AssertionError):
        pass
    return re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", "".join(parser.out)).strip()


def _decoded_text(part):
    if part is None:
        return ""
    try:
        value = part.get_content()
    except (LookupError, UnicodeError, AttributeError, KeyError, ValueError):
        value = (part.get_payload(decode=True) or b"").decode("utf-8", errors="replace")
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    if not isinstance(value, str):
        return ""
    return value


def _part_text(part):
    value = _decoded_text(part)
    return _html_text(value) if part is not None and part.get_content_type() == "text/html" else value


def _bounded_html(value):
    value = value if isinstance(value, str) else ""
    # Rather than truncate inside a tag/attribute, fall back to plaintext for
    # unusually large messages. The viewer must sanitize before rendering it.
    return value if len(value.encode("utf-8", errors="replace")) <= MAX_HTML else ""


def normalize_cid(value):
    """Normalize a MIME Content-ID header or an HTML cid: URI for comparison."""
    value = unquote(str(value or "").strip())
    if value[:4].casefold() == "cid:":
        value = value[4:]
    return value.strip().strip("<>").strip().casefold()


class _InlineReferences(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.cids = set()

    def handle_starttag(self, tag, attrs):
        if tag != "img":
            return
        for name, value in attrs:
            if name == "src" and value and value.strip()[:4].casefold() == "cid:":
                cid = normalize_cid(value)
                if cid:
                    self.cids.add(cid)


def _inline_references(html):
    parser = _InlineReferences()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, AssertionError):
        pass
    return parser.cids


def _raster_type(ctype):
    return str(ctype or "").split(";", 1)[0].strip().lower()


def _raster_data_url(ctype, data):
    """Require a whitelisted raster MIME type and matching file signature."""
    ctype = _raster_type(ctype)
    if ctype not in RASTER_TYPES or not data or len(data) > MAX_INLINE_IMAGE:
        return None
    if ctype == "image/png":
        valid = len(data) >= 33 and data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
    elif ctype == "image/jpeg":
        valid = len(data) >= 4 and data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9")
    elif ctype == "image/gif":
        valid = len(data) >= 14 and data[:6] in (b"GIF87a", b"GIF89a") and data[-1:] == b";"
    else:
        valid = (len(data) >= 20 and data.startswith(b"RIFF") and data[8:12] == b"WEBP"
                 and data[12:16] in (b"VP8 ", b"VP8L", b"VP8X")
                 and int.from_bytes(data[4:8], "little") == len(data) - 8)
    if not valid:
        return None
    return "data:" + ctype + ";base64," + base64.b64encode(data).decode("ascii")


class _InlineImages:
    """Accumulate inline images within per-file, aggregate, and count limits."""
    def __init__(self, html):
        self.cids = _inline_references(html)
        self.images = {}
        self.total = 0

    def wants(self, cid, ctype, size=0):
        return (cid in self.cids and cid not in self.images and _raster_type(ctype) in RASTER_TYPES
                and len(self.images) < MAX_INLINE_COUNT and 0 <= size <= MAX_INLINE_IMAGE
                and self.total + size <= MAX_INLINE_TOTAL)

    def add(self, cid, ctype, data):
        if self.wants(cid, ctype, len(data)):
            uri = _raster_data_url(ctype, data)
            if uri:
                self.images[cid] = uri
                self.total += len(data)


def _mime_inline_images(msg, html):
    selected = _InlineImages(html)

    def visit(part):
        cid = normalize_cid(part.get("Content-ID"))
        ctype = part.get_content_type()
        if selected.wants(cid, ctype):
            selected.add(cid, ctype, _part_bytes(part))
        # Ignore descendants of attached .eml or other attached documents.
        elif part.get_content_disposition() != "attachment" and part.is_multipart() and part.get_content_maintype() == "multipart":
            for child in part.iter_parts():
                visit(child)

    if selected.cids:
        visit(msg)
    return selected.images


def _part_bytes(part):
    data = part.get_payload(decode=True)
    if data is not None:
        return data
    payload = part.get_payload()
    if isinstance(payload, list):
        return b"\r\n".join(p.as_bytes(policy=policy.SMTP) for p in payload)
    return str(payload or "").encode("utf-8", errors="replace")


def _attachments(msg):
    # Descend explicitly so an attached .eml's child parts aren't shown twice.
    result = []

    def visit(part, ident):
        if part.get_content_disposition() == "attachment" or part.get_filename():
            data = _part_bytes(part)
            name = _filename(part.get_filename() or ("message.eml" if part.get_content_type() == "message/rfc822" else "attachment"))
            result.append((ident, name, part.get_content_type(), data))
            return
        if part.is_multipart():
            for index, child in enumerate(part.iter_parts()):
                visit(child, f"{ident}.{index}")

    visit(msg, "0")
    return result


def _parse_full(raw):
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    body = _part_text(msg.get_body(preferencelist=("plain", "html")))
    html = _bounded_html(_decoded_text(msg.get_body(preferencelist=("html",))))
    attachments = _attachments(msg)
    return {
        "body": body, "attachments": [{"id": i, "name": n, "size": len(d), "type": t} for i, n, t, d in attachments],
        "html_raw": html, "inline_images": _mime_inline_images(msg, html),
        "message_id": _header(msg, "Message-ID"), "references": _header(msg, "References"),
        "reply_to": _header(msg, "Reply-To") or _header(msg, "From"),
    }, attachments


def _snippet(headers, body):
    if not headers or not body:
        return ""
    try:
        raw = headers.rstrip(b"\r\n") + b"\r\n\r\n" + body
        msg = BytesParser(policy=policy.default).parsebytes(raw)
        text = _part_text(msg.get_body(preferencelist=("plain", "html")))
        return re.sub(r"\s+", " ", text).strip()[:220]
    except (ValueError, LookupError, UnicodeError):
        return ""


def _folder_quote(name):
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _folder_list(rows):
    result = {"inbox": "INBOX"}
    candidates = []
    for row in rows or []:
        if not isinstance(row, bytes):
            continue
        match = re.match(rb'^\(([^)]*)\)\s+(?:"(?:[^"\\]|\\.)*"|NIL)\s+(.+)$', row, re.I)
        if not match:
            continue
        flags, raw = match.groups()
        if b"\\NOSELECT" in flags.upper():
            continue
        name = raw.decode("ascii", errors="surrogateescape")
        if name.startswith('"') and name.endswith('"'):
            name = re.sub(r'\\(["\\])', r'\1', name[1:-1])
        candidates.append((flags.upper(), name))
    special = {"sent": b"\\SENT", "archive": b"\\ARCHIVE", "trash": b"\\TRASH"}
    aliases = {
        "sent": {"sent", "sent items", "sent mail", "sent messages"},
        "archive": {"archive", "all mail", "all messages"},
        "trash": {"trash", "deleted messages", "deleted items", "bin", "deleted"},
    }
    for role, flag in special.items():
        found = next((n for f, n in candidates if flag in f.split()), None)
        if not found and role == "archive":
            found = next((n for f, n in candidates if b"\\ALL" in f.split()), None)
        if not found:
            found = next((n for f, n in candidates if re.split(r"[/\.]+", n)[-1].lower() in aliases[role]), None)
        if found:
            result[role] = found
    return result


def _fetch_records(rows):
    """Combine imaplib's tuple/literal/continuation fragments per FETCH result."""
    records = []
    current = None
    for row in rows or []:
        meta = row[0] if isinstance(row, tuple) else row
        if not isinstance(meta, bytes):
            continue
        if re.match(rb"^\d+\s+\(", meta) or current is None:
            current = {"meta": b"", "literals": []}
            records.append(current)
        current["meta"] += b" " + meta
        if isinstance(row, tuple):
            current["literals"].append((meta, row[1]))
    return records


def _find_literal(record, kind):
    for meta, literal in record["literals"]:
        if kind == "header" and b"BODY[HEADER.FIELDS" in meta.upper():
            return literal
        if kind == "text" and b"BODY[TEXT]" in meta.upper():
            return literal
        if kind == "full" and b"BODY[]" in meta.upper():
            return literal
    return b""


def _match_int(meta, name, default=0):
    match = re.search(rb"\b" + re.escape(name) + rb"\s+(\d+)", meta, re.I)
    return int(match.group(1)) if match else default


def _bridge_pin(value):
    value = str(value or "").strip()
    if "BEGIN CERTIFICATE" in value:
        pem = re.search(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", value, re.S)
        try:
            return hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem.group(0))).digest()
        except (ValueError, AttributeError, binascii.Error):
            pass
    if value.lower().startswith("sha256:"):
        value = value[7:]
    compact = re.sub(r"[:\s]", "", value)
    if re.fullmatch(r"[0-9a-fA-F]{64}", compact):
        return bytes.fromhex(compact)
    raise ProviderError("Paste Proton Bridge's exported TLS certificate (PEM) or its SHA-256 fingerprint.")


def _pin_socket(sock, pin):
    # Certificate pinning is the trust verification here. No authentication is
    # sent until the cert presented by the loopback listener matches the pin.
    cert = sock.getpeercert(binary_form=True)
    if not cert or not hmac.compare_digest(hashlib.sha256(cert).digest(), pin):
        raise ProviderError("Proton Bridge's TLS certificate does not match. Verify and update the saved certificate.")


def _require_ok(result, what):
    if result[0] != "OK":
        raise ProviderError(what)
    return result[1]


class IMAPAdapter:
    def __init__(self, account):
        self.account = account
        self.provider = account["provider"]
        self.email = account["email"]
        self.pin = None
        if self.provider == "gmail":
            self.imap_host, self.imap_port, self.imap_mode = "imap.gmail.com", 993, "ssl"
            self.smtp_host, self.smtp_port, self.smtp_mode = "smtp.gmail.com", 587, "starttls"
        elif self.provider == "icloud":
            self.imap_host, self.imap_port, self.imap_mode = "imap.mail.me.com", 993, "ssl"
            self.smtp_host, self.smtp_port, self.smtp_mode = "smtp.mail.me.com", 587, "starttls"
        elif self.provider == "proton":
            self.imap_host = self.smtp_host = "127.0.0.1"
            try:
                self.imap_port = int(account.get("imap_port") or 1143)
                self.smtp_port = int(account.get("smtp_port") or 1025)
                if not all(1 <= p <= 65535 for p in (self.imap_port, self.smtp_port)):
                    raise ValueError
            except (ValueError, TypeError):
                raise ProviderError("Enter valid Proton Bridge port numbers.") from None
            self.imap_mode = account.get("imap_mode") or account.get("bridge_mode") or "starttls"
            self.smtp_mode = account.get("smtp_mode") or account.get("bridge_mode") or "starttls"
            if self.imap_mode not in ("ssl", "starttls") or self.smtp_mode not in ("ssl", "starttls"):
                raise ProviderError("Proton Bridge requires SSL or STARTTLS.")
            self.pin = _bridge_pin(account.get("bridge_cert") or account.get("bridge_fingerprint"))
        else:
            raise ProviderError("Unsupported IMAP account.")

    def _context(self):
        if self.pin:
            # Self-signed loopback certificate is checked explicitly after TLS.
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            return ctx
        ctx = ssl.create_default_context()
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        return ctx

    def _password(self):
        pw = str(self.account.get("password") or "")
        if self.provider == "gmail":
            return normalize_gmail_app_password(pw)
        if not pw:
            raise ProviderAuthError("Enter an app-specific password or reconnect this account.")
        return pw

    def _token(self):
        token = str(self.account.get("access_token") or "")
        if not token:
            raise ProviderAuthError("Reconnect this account to obtain an access token.")
        return token

    def _oauth(self):
        return self.provider == "gmail" and self.account.get("auth") == "oauth"

    def _imap_login(self, conn):
        if self._oauth():
            token = f"user={self.email}\x01auth=Bearer {self._token()}\x01\x01".encode()
            replies = iter((token,))
            conn.authenticate("XOAUTH2", lambda _: next(replies, b""))
        elif self.provider == "gmail":
            # Prefer the server-advertised SASL mechanism over IMAP LOGIN. Both
            # run inside verified TLS; never retry a rejected password with a
            # second mechanism, as that creates additional failed sign-ins.
            password = self._password()
            capabilities = {str(cap).upper() for cap in conn.capabilities}
            if "AUTH=PLAIN" in capabilities:
                response = ("\x00" + self.email + "\x00" + password).encode("utf-8")
                replies = iter((response,))
                conn.authenticate("PLAIN", lambda _: next(replies, b""))
            elif "LOGINDISABLED" not in capabilities:
                conn.login(self.email, password)
            else:
                raise ProviderAuthError("Google has disabled password login for this connection. Select Google OAuth when reconnecting.")
        else:
            name = self.account.get("imap_username") or self.account.get("username")
            if name:
                try:
                    conn.login(str(name), self._password())
                except imaplib.IMAP4.error:
                    # Apple's IMAP endpoint can accept either the complete
                    # iCloud email or its local part, depending on the mailbox.
                    if self.provider != "icloud" or str(name) not in {self.email, self.email.split("@", 1)[0]}:
                        raise
                    fallback = self.email.split("@", 1)[0] if str(name) == self.email else self.email
                    conn.login(fallback, self._password())
            elif self.provider == "icloud":
                try:
                    conn.login(self.email.split("@", 1)[0], self._password())
                except imaplib.IMAP4.error:
                    conn.login(self.email, self._password())
            else:
                conn.login(self.email, self._password())

    @contextmanager
    def _imap(self):
        conn = None
        try:
            ctx = self._context()
            if self.imap_mode == "ssl":
                conn = imaplib.IMAP4_SSL(self.imap_host, self.imap_port, ssl_context=ctx, timeout=TIMEOUT)
            else:
                conn = imaplib.IMAP4(self.imap_host, self.imap_port, timeout=TIMEOUT)
                conn.starttls(ssl_context=ctx)
            if self.pin:
                _pin_socket(conn.sock, self.pin)
            try:
                self._imap_login(conn)
            except imaplib.IMAP4.abort:
                raise ProviderError("The IMAP connection closed during authentication. Check connectivity and refresh.") from None
            except imaplib.IMAP4.error as exc:
                if self.provider == "gmail":
                    raise gmail_auth_error(exc, self._oauth()) from None
                raise ProviderAuthError("Mail provider rejected the IMAP login. Check the account settings or reconnect.") from None
            # Some providers only advertise their extension capabilities after
            # authentication (e.g. UID MOVE and Gmail's label extensions).
            typ, rows = conn.capability()
            if typ == "OK" and rows and isinstance(rows[-1], bytes):
                conn.capabilities = tuple(rows[-1].decode("ascii", "ignore").upper().split())
            yield conn
        except ProviderError:
            raise
        except ssl.SSLError:
            raise ProviderError("The IMAP TLS connection failed certificate verification.") from None
        except (OSError, imaplib.IMAP4.error):
            raise ProviderError("Could not reach the IMAP server or complete the operation. Check connectivity and account settings.") from None
        finally:
            if conn:
                try:
                    conn.logout()
                except Exception:
                    try:
                        conn.shutdown()
                    except Exception:
                        pass

    @contextmanager
    def _smtp(self):
        conn = None
        try:
            ctx = self._context()
            if self.smtp_mode == "ssl":
                conn = smtplib.SMTP_SSL(self.smtp_host, self.smtp_port, context=ctx, timeout=TIMEOUT)
            else:
                conn = smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=TIMEOUT)
                conn.ehlo()
                conn.starttls(context=ctx)
                conn.ehlo()
            if self.pin:
                _pin_socket(conn.sock, self.pin)
            if self._oauth():
                data = f"user={self.email}\x01auth=Bearer {self._token()}\x01\x01".encode()
                code, _ = conn.docmd("AUTH", "XOAUTH2 " + base64.b64encode(data).decode("ascii"))
                if code == 334:
                    conn.docmd("")
                if code != 235:
                    raise ProviderAuthError("Gmail rejected the SMTP access token. Reconnect the account.")
            else:
                default_username = self.account.get("imap_username") if self.provider == "proton" else None
                conn.login(str(self.account.get("smtp_username") or self.account.get("username") or default_username or self.email), self._password())
            yield conn
        except ProviderError:
            raise
        except smtplib.SMTPAuthenticationError as exc:
            if self.provider == "gmail":
                raise gmail_auth_error(exc, self._oauth(), "SMTP") from None
            raise ProviderAuthError("Mail provider rejected the SMTP login. Check the account settings or reconnect.") from None
        except ssl.SSLError:
            raise ProviderError("The SMTP TLS connection failed certificate verification.") from None
        except (OSError, smtplib.SMTPException):
            raise ProviderError("SMTP could not complete the send. Check your provider's Sent folder before retrying.") from None
        finally:
            if conn:
                try:
                    conn.quit()
                except Exception:
                    conn.close()

    def _folders(self, conn):
        return _folder_list(_require_ok(conn.list(), "Could not list the provider's folders."))

    def _select(self, conn, mailbox, readonly=True):
        _require_ok(conn.select(_folder_quote(mailbox), readonly=readonly), "Could not open the mail folder.")
        _, data = conn.response("UIDVALIDITY")
        return data[0].decode("ascii", errors="ignore") if data and data[0] else ""

    def _select_message(self, conn, message, readonly=True):
        mailbox = message.get("_mailbox")
        uid = str(message.get("_uid", ""))
        if not mailbox or not uid.isdigit():
            raise ProviderError("This message no longer has a valid provider identifier. Refresh the inbox.")
        version = self._select(conn, mailbox, readonly)
        if str(message.get("_uidvalidity", "")) != version:
            raise ProviderError("The provider changed this folder. Refresh before accessing this message.")
        return uid

    def sync(self):
        result = []
        with self._imap() as conn:
            folders = self._folders(conn)
            gmail = self.provider == "gmail" and "X-GM-EXT-1" in conn.capabilities
            for role, mailbox in folders.items():
                version = self._select(conn, mailbox)
                if role == "archive" and gmail:
                    search = conn.uid("SEARCH", None, "X-GM-RAW", '"-in:inbox -in:sent -in:trash -in:spam -in:drafts"')
                else:
                    search = conn.uid("SEARCH", None, "NOT", "DELETED")
                data = _require_ok(search, "Could not search the mail folder.")
                uids = sorted((x for x in (data[0] or b"").split() if x.isdigit()), key=int)[-LIMITS[role]:] if data else []
                if not uids:
                    continue
                query = "(UID FLAGS INTERNALDATE RFC822.SIZE BODY.PEEK[HEADER.FIELDS (DATE FROM TO SUBJECT MESSAGE-ID REFERENCES REPLY-TO CONTENT-TYPE CONTENT-TRANSFER-ENCODING CONTENT-DISPOSITION IMPORTANCE X-PRIORITY PRIORITY LIST-ID LIST-UNSUBSCRIBE PRECEDENCE)] BODY.PEEK[TEXT]<0.1536>)"
                rows = _require_ok(conn.uid("FETCH", b",".join(uids), query), "Could not fetch message summaries.")
                for entry in _fetch_records(rows):
                    meta = entry["meta"]
                    uid = _match_int(meta, b"UID")
                    header = _find_literal(entry, "header")
                    if not uid or not header:
                        continue
                    parsed = BytesParser(policy=policy.default).parsebytes(header)
                    sender = _header(parsed, "From")
                    pairs = getaddresses([sender])
                    name, addr = pairs[0] if pairs else ("", "")
                    flags = re.search(rb"FLAGS\s*\(([^)]*)\)", meta, re.I)
                    flagset = flags.group(1).lower().split() if flags else []
                    if b"\\deleted" in flagset:
                        continue
                    date = _header(parsed, "Date")
                    if not date:
                        d = re.search(rb'INTERNALDATE\s+"([^"]+)"', meta, re.I)
                        date = d.group(1).decode("ascii", "ignore") if d else ""
                    content_type = parsed.get_content_type()
                    result.append({
                        "id": _stable(self.account["id"], mailbox, version, uid), "account_id": self.account["id"],
                        "folder": role, "sender": name or addr or sender or "Unknown sender", "sender_email": addr,
                        "to": _header(parsed, "To"), "subject": _header(parsed, "Subject") or "(No subject)",
                        "snippet": _snippet(header, _find_literal(entry, "text")), "date": _utc(date),
                        "read": b"\\seen" in flagset, "starred": b"\\flagged" in flagset,
                        "important": (_header(parsed, "Importance").lower().strip() == "high" or _header(parsed, "Priority").lower().strip() in {"urgent", "high"} or _header(parsed, "X-Priority").strip()[:1] in {"1", "2"}),
                        "bulk": bool(_header(parsed, "List-ID") or _header(parsed, "List-Unsubscribe") or _header(parsed, "Precedence").strip().lower() in {"bulk", "list", "junk"}),
                        "has_attachments": content_type in {"multipart/mixed", "multipart/related"} or parsed.get_content_disposition() == "attachment" or bool(parsed.get_filename()),
                        "_mailbox": mailbox, "_uid": str(uid), "_uidvalidity": version, "_size": _match_int(meta, b"RFC822.SIZE"),
                        "_message_id": _header(parsed, "Message-ID"), "_references": _header(parsed, "References"),
                        "_reply_to": _header(parsed, "Reply-To") or sender,
                    })
        return result

    def _raw(self, message):
        if int(message.get("_size") or 0) > MAX_MESSAGE:
            raise ProviderError("This message exceeds the 32 MB download limit. Open it in the provider's own mail client.")
        with self._imap() as conn:
            uid = self._select_message(conn, message)
            if not message.get("_size"):
                sizes = _require_ok(conn.uid("FETCH", uid, "(RFC822.SIZE)"), "Could not check message size.")
                if any(_match_int(x, b"RFC822.SIZE") > MAX_MESSAGE for x in sizes if isinstance(x, bytes)):
                    raise ProviderError("This message exceeds the 32 MB download limit.")
            rows = _require_ok(conn.uid("FETCH", uid, "(UID BODY.PEEK[])"), "Could not download the message.")
            for entry in _fetch_records(rows):
                raw = _find_literal(entry, "full")
                if raw:
                    if len(raw) > MAX_MESSAGE:
                        raise ProviderError("This message exceeds the 32 MB download limit.")
                    return raw
        raise ProviderError("The message was not found. Refresh the inbox.")

    def read(self, message):
        return _parse_full(self._raw(message))[0]

    def attachment(self, message, attachment_id):
        for ident, name, ctype, data in _parse_full(self._raw(message))[1]:
            if ident == str(attachment_id):
                return name, ctype, data
        raise ProviderError("The attachment was not found.")

    def mark(self, message, read=None, starred=None):
        with self._imap() as conn:
            uid = self._select_message(conn, message, readonly=False)
            for value, flag in ((read, "\\Seen"), (starred, "\\Flagged")):
                if value is not None:
                    _require_ok(conn.uid("STORE", uid, "+FLAGS.SILENT" if value else "-FLAGS.SILENT", f"({flag})"), "Could not update the message flag.")

    def move(self, message, destination):
        if destination not in ("archive", "trash", "inbox"):
            raise ProviderError("Unsupported destination folder.")
        with self._imap() as conn:
            folders = self._folders(conn)
            target = folders.get(destination)
            if not target:
                raise ProviderError("This provider did not expose that folder via IMAP.")
            if target == message.get("_mailbox"):
                return
            uid = self._select_message(conn, message, readonly=False)
            caps = set(conn.capabilities)
            if self.provider == "gmail" and "X-GM-EXT-1" in caps:
                if message.get("folder") == "inbox" and destination == "archive":
                    _require_ok(conn.uid("STORE", uid, "-X-GM-LABELS", "(\\Inbox)"), "Gmail could not archive the message.")
                    return
                if message.get("folder") == "archive" and destination == "inbox":
                    _require_ok(conn.uid("STORE", uid, "+X-GM-LABELS", "(\\Inbox)"), "Gmail could not move the message to the inbox.")
                    return
            if "MOVE" in caps:
                _require_ok(conn.uid("MOVE", uid, _folder_quote(target)), "Could not move the message.")
            else:
                _require_ok(conn.uid("COPY", uid, _folder_quote(target)), "Could not copy the message to the destination.")
                _require_ok(conn.uid("STORE", uid, "+FLAGS.SILENT", "(\\Deleted)"), "The message was copied, but the source could not be removed.")
                if "UIDPLUS" in caps:
                    # Never globally EXPUNGE: the user's other deleted messages
                    # must not be removed by this app.
                    _require_ok(conn.uid("EXPUNGE", uid), "The copied message is still marked as deleted in the source folder.")

    def send(self, payload, reply_to=None):
        to, cc, subject, body, attachments = _send_fields(payload)
        msg = EmailMessage(policy=policy.SMTP)
        msg["From"] = self.email
        msg["To"] = ", ".join(formataddr(x) for x in to)
        if cc:
            msg["Cc"] = ", ".join(formataddr(x) for x in cc)
        msg["Subject"] = subject
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid(domain=self.email.rsplit("@", 1)[-1])
        if reply_to:
            original = str(reply_to.get("_message_id") or reply_to.get("message_id") or "")
            refs = str(reply_to.get("_references") or reply_to.get("references") or "")
            if re.fullmatch(r"<[^<>\r\n]+>", original):
                msg["In-Reply-To"] = original
                msg["References"] = " ".join(re.findall(r"<[^<>\r\n]+>", refs) + [original])
        msg.set_content(body)
        for name, ctype, data in attachments:
            maintype, subtype = ctype.split("/", 1)
            msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
        recipients = list(dict.fromkeys(addr for _, addr in to + cc))
        with self._smtp() as conn:
            refused = conn.send_message(msg, from_addr=self.email, to_addrs=recipients)
        warning = "Some recipients were rejected. Check the sent message before retrying." if refused else None
        # Gmail and Proton Bridge save SMTP submissions to Sent on their own.
        # For iCloud, explicitly append only if the message is not already there.
        if self.provider == "icloud":
            try:
                with self._imap() as conn:
                    sent = self._folders(conn).get("sent")
                    if not sent:
                        raise ProviderError("Sent folder unavailable.")
                    self._select(conn, sent)
                    rows = _require_ok(conn.uid("SEARCH", None, "HEADER", "Message-ID", _folder_quote(str(msg["Message-ID"]))), "Could not verify the sent copy.")
                    if not rows or not rows[0]:
                        _require_ok(conn.append(_folder_quote(sent), "(\\Seen)", None, msg.as_bytes(policy=policy.SMTP)), "Could not save the sent copy.")
            except ProviderError:
                warning = (warning + " " if warning else "") + "Mail was sent, but saving its Sent copy could not be confirmed."
        return warning


def _graph_addr(value):
    pair = (value or {}).get("emailAddress") or {}
    return str(pair.get("name") or ""), str(pair.get("address") or "")


def _graph_recipients(pairs):
    return [{"emailAddress": {"name": n or a, "address": a}} for n, a in pairs]


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # A bearer-authenticated API call must not automatically follow
        # redirects and send the user's authorization header to a new origin.
        return None


class GraphAdapter:
    ENDPOINT = "https://graph.microsoft.com/v1.0"
    FOLDERS = {"inbox": "inbox", "sent": "sentitems", "archive": "archive", "trash": "deleteditems"}

    def __init__(self, account):
        self.account = account
        self.token = str(account.get("access_token") or "")
        if not self.token:
            raise ProviderAuthError("Reconnect Outlook to obtain an access token.")

    def _request(self, path, method="GET", payload=None, binary=False, body_type="text", timeout=TIMEOUT):
        # All paths passed here are relative to this fixed Graph origin; the app
        # never follows nextLink URLs or user-supplied URLs with a bearer token.
        if not path.startswith("/") or path.startswith("//"):
            raise ProviderError("Invalid Outlook request.")
        headers = {"Authorization": "Bearer " + self.token, "Prefer": 'IdType="ImmutableId", outlook.body-content-type="' + ("html" if body_type == "html" else "text") + '"'}
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif method in ("POST", "PATCH"):
            data = b""
        try:
            request = Request(self.ENDPOINT + path, data=data, headers=headers, method=method)
            with build_opener(_NoRedirect()).open(request, timeout=timeout) as response:
                raw = response.read(MAX_MESSAGE + 1)
            if len(raw) > MAX_MESSAGE:
                raise ProviderError("This Outlook download exceeds the 32 MB limit.")
            return raw if binary else (json.loads(raw) if raw else {})
        except HTTPError as error:
            if error.code == 401:
                raise ProviderAuthError("Outlook authorization expired. Reconnect or refresh this account.") from None
            if error.code == 403:
                raise ProviderError("Outlook did not grant the required mail permission. Verify the app's delegated permissions and reconnect.") from None
            if error.code == 404:
                raise ProviderError("Outlook could not find the message or folder. Refresh the inbox.") from None
            if error.code == 429:
                raise ProviderError("Outlook is temporarily rate limiting requests. Try again in a moment.") from None
            raise ProviderError(f"Outlook did not complete the request (HTTP {error.code}).") from None
        except (URLError, OSError, ValueError):
            raise ProviderError("Could not communicate with Outlook. Check connectivity and try again.") from None

    def _message_path(self, message):
        ident = str(message.get("_graph_id") or "")
        if not ident:
            raise ProviderError("Refresh the inbox: this message has no Outlook identifier.")
        return "/me/messages/" + quote(ident, safe="")

    def sync(self):
        result = []
        select = "id,from,toRecipients,subject,bodyPreview,receivedDateTime,sentDateTime,isRead,flag,hasAttachments,internetMessageId,replyTo,importance"
        for role, folder in self.FOLDERS.items():
            query = urlencode({"$top": LIMITS[role], "$orderby": "receivedDateTime desc", "$select": select})
            try:
                rows = self._request(f"/me/mailFolders/{folder}/messages?{query}").get("value", [])
            except ProviderError as error:
                # The well-known Archive folder isn't present in every Outlook
                # mailbox; a missing optional folder shouldn't hide the inbox.
                if role == "archive" and str(error).startswith("Outlook could not find"):
                    continue
                raise
            for msg in rows:
                g_id = msg.get("id")
                if not g_id:
                    continue
                name, addr = _graph_addr(msg.get("from"))
                to = ", ".join(formataddr(_graph_addr(x)) for x in msg.get("toRecipients", []))
                replies = ", ".join(formataddr(_graph_addr(x)) for x in msg.get("replyTo", []))
                result.append({
                    "id": _stable(self.account["id"], g_id), "account_id": self.account["id"], "folder": role,
                    "sender": name or addr or "Unknown sender", "sender_email": addr, "to": to,
                    "subject": msg.get("subject") or "(No subject)", "snippet": msg.get("bodyPreview") or "",
                    "date": msg.get("sentDateTime" if role == "sent" else "receivedDateTime") or msg.get("receivedDateTime") or "1970-01-01T00:00:00Z",
                    "read": bool(msg.get("isRead")), "starred": (msg.get("flag") or {}).get("flagStatus") == "flagged",
                    "important": msg.get("importance") == "high",
                    "bulk": False,
                    "has_attachments": bool(msg.get("hasAttachments")), "_graph_id": g_id,
                    "_message_id": msg.get("internetMessageId") or "", "_reply_to": replies or formataddr((name, addr)),
                })
        return result

    def _attachment_rows(self, path, include_cid=False, timeout=TIMEOUT):
        fields = "id,name,contentType,size,isInline"
        if include_cid:
            # Some Graph deployments reject selecting subclass-only fields.
            try:
                query = urlencode({"$top": 100, "$select": fields + ",contentId"})
                return self._request(path + "/attachments?" + query, timeout=timeout).get("value", [])
            except ProviderError as error:
                if "HTTP 400" not in str(error):
                    raise
        query = urlencode({"$top": 100, "$select": fields})
        return self._request(path + "/attachments?" + query, timeout=timeout).get("value", [])

    def read(self, message):
        path = self._message_path(message)
        query = urlencode({"$select": "body,internetMessageId,replyTo,from,hasAttachments"})
        msg = self._request(path + "?" + query, body_type="html")
        body = msg.get("body") or {}
        text = body.get("content") or ""
        html = ""
        if str(body.get("contentType", "")).lower() == "html":
            html = _bounded_html(text)
            text = _html_text(text)
        selected = _InlineImages(html)
        rows = []
        attachments_error = ""
        inline_deadline = time.monotonic() + 12
        if msg.get("hasAttachments") or selected.cids:
            try:
                rows = self._attachment_rows(path, include_cid=bool(selected.cids), timeout=6)
            except ProviderError:
                attachments_error = "Some attachments or embedded images could not load. Reopen the message to retry."
        for a in rows[:MAX_INLINE_COUNT]:
            if time.monotonic() >= inline_deadline:
                attachments_error = "Some embedded images could not load in time."
                break
            if not selected.cids or not a.get("id") or _raster_type(a.get("contentType")) not in RASTER_TYPES:
                continue
            size = a.get("size") or 0
            if not isinstance(size, int) or not 0 <= size <= MAX_INLINE_IMAGE:
                continue
            attachment_path = path + "/attachments/" + quote(a["id"], safe="")
            cid = normalize_cid(a.get("contentId"))
            try:
                if not cid and a.get("isInline"):
                    meta = self._request(attachment_path, timeout=max(0.5, min(5, inline_deadline-time.monotonic())))
                    cid = normalize_cid(meta.get("contentId"))
                if selected.wants(cid, a.get("contentType"), size):
                    data = self._request(attachment_path + "/$value", binary=True, timeout=max(0.5, min(5, inline_deadline-time.monotonic())))
                    selected.add(cid, a.get("contentType"), data)
            except ProviderError:
                # A missing inline image should not prevent reading the message.
                attachments_error = "Some embedded images could not load."
                continue
        return {"body": text, "attachments": [{"id": a.get("id", ""), "name": _filename(a.get("name")), "size": a.get("size") or 0, "type": a.get("contentType") or "application/octet-stream"} for a in rows],
                "html_raw": html, "inline_images": selected.images,
                "attachments_error": attachments_error,
                "message_id": msg.get("internetMessageId") or "", "references": "",
                "reply_to": ", ".join(formataddr(_graph_addr(x)) for x in msg.get("replyTo", [])) or formataddr(_graph_addr(msg.get("from")))}

    def attachment(self, message, attachment_id):
        path = self._message_path(message)
        rows = self._attachment_rows(path)
        item = next((a for a in rows if a.get("id") == attachment_id), None)
        if not item:
            raise ProviderError("The Outlook attachment was not found.")
        if (item.get("size") or 0) > MAX_MESSAGE:
            raise ProviderError("This attachment exceeds the 32 MB download limit.")
        data = self._request(path + "/attachments/" + quote(attachment_id, safe="") + "/$value", binary=True)
        return _filename(item.get("name")), item.get("contentType") or "application/octet-stream", data

    def mark(self, message, read=None, starred=None):
        values = {}
        if read is not None:
            values["isRead"] = bool(read)
        if starred is not None:
            values["flag"] = {"flagStatus": "flagged" if starred else "notFlagged"}
        if values:
            self._request(self._message_path(message), "PATCH", values)

    def move(self, message, destination):
        folder = self.FOLDERS.get(destination)
        if not folder or destination == "sent":
            raise ProviderError("Unsupported destination folder.")
        self._request(self._message_path(message) + "/move", "POST", {"destinationId": folder})

    def send(self, payload, reply_to=None):
        to, cc, subject, body, attachments = _send_fields(payload)
        # Graph's single-call fileAttachment API caps individual files at 3 MB.
        if any(len(data) > 3_000_000 for _, _, data in attachments):
            raise ProviderError("Outlook attachments are limited to 3 MB each in this version.")
        fields = {"subject": subject, "body": {"contentType": "text", "content": body}, "toRecipients": _graph_recipients(to), "ccRecipients": _graph_recipients(cc)}
        if reply_to:
            draft = self._request(self._message_path(reply_to) + "/createReply", "POST")
        else:
            draft = self._request("/me/messages", "POST", fields)
        ident = draft.get("id")
        if not ident:
            raise ProviderError("Outlook could not create the mail draft.")
        path = "/me/messages/" + quote(ident, safe="")
        try:
            if reply_to:
                self._request(path, "PATCH", fields)
            for name, ctype, data in attachments:
                self._request(path + "/attachments", "POST", {"@odata.type": "#microsoft.graph.fileAttachment", "name": name, "contentType": ctype, "contentBytes": base64.b64encode(data).decode("ascii")})
            self._request(path + "/send", "POST")
        except ProviderError:
            # Don't automatically delete/retry: the send might have succeeded
            # just before a timeout. The user's draft or sent message remains.
            raise ProviderError("Outlook could not confirm the send. Check Drafts and Sent before retrying.") from None
        return None


def create_adapter(account):
    """Construct the correct secure transport for a vault account record."""
    if account.get("provider") == "outlook":
        return GraphAdapter(account)
    if account.get("provider") in ("gmail", "icloud", "proton"):
        return IMAPAdapter(account)
    raise ProviderError("Unsupported mail provider.")
