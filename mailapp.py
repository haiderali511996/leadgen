#!/usr/bin/env python3
"""Local mail app for the outreach page.

Run on your own computer:   python3 mailapp.py
Then open:                  http://127.0.0.1:8765

To use it from your iPhone on the same Wi-Fi:  python3 mailapp.py --phone
(it prints the address to open in Safari and an access code).

On a server (see deploy/): set APP_HOST=your.domain and put an HTTPS
reverse proxy in front. Every visitor must then enter the access code.

Sends through your own SMTP account and reads your inbox over IMAP.
Settings (including the password) are stored only in mail.env next to
this file. Uses the Python standard library; nothing to install.
"""
import base64
import email
import hmac
import threading
import ipaddress
import secrets
import socket
import struct
import urllib.parse
import zlib
import email.policy
import html
import imaplib
import json
import os
import re
import smtplib
import ssl
import sys
import time
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid, parseaddr
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.environ.get("MAIL_ENV", os.path.join(HERE, "mail.env"))
PORT = int(os.environ.get("MAILAPP_PORT", "8765"))
PHONE = "--phone" in sys.argv
APP_HOST = os.environ.get("APP_HOST", "").strip().lower()   # set on a public server
AUTH = PHONE or bool(APP_HOST)
WATCH_CFG = os.path.join(os.environ.get("LEADWATCH_DIR", HERE), "leadwatch.json")
SESSIONS = set()
FAILS = {"n": 0, "until": 0.0}
KEYS = ["FROM_NAME", "FROM_EMAIL", "MAIL_USER", "MAIL_PASSWORD",
        "SMTP_HOST", "SMTP_PORT", "SMTP_SECURITY",
        "IMAP_HOST", "IMAP_PORT", "SENT_FOLDER"]
DATA = os.environ.get("LEADWATCH_DIR", HERE)
LEADS_PATH = os.path.join(DATA, "leads.json")
LEAD_STATUS_PATH = os.path.join(DATA, "lead_status.json")
SENT_LOG = os.path.join(DATA, "sent_log.json")
DEFAULTS = {"SMTP_PORT": "465", "SMTP_SECURITY": "ssl", "IMAP_PORT": "993"}


def load_cfg():
    cfg = dict(DEFAULTS)
    if os.path.exists(ENV_PATH):
        with open(ENV_PATH, encoding="utf-8") as f:
            for line in f:
                line = line.rstrip("\n")
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    if k.strip() in KEYS:
                        cfg[k.strip()] = v
    return cfg


def save_cfg(new):
    cfg = load_cfg()
    for k in KEYS:
        if k in new:
            v = str(new[k]).replace("\n", "").replace("\r", "")
            if k == "MAIL_PASSWORD" and v == "":
                continue  # blank means "keep the saved password"
            cfg[k] = v.strip() if k != "MAIL_PASSWORD" else v
    fd = os.open(ENV_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        for k in KEYS:
            if cfg.get(k):
                f.write(f"{k}={cfg[k]}\n")
    return cfg


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write_json(path, obj):
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(obj, f)
    os.replace(path + ".tmp", path)


def list_leads():
    status = _read_json(LEAD_STATUS_PATH, {})
    leads = [dict(l, status=status.get(l["id"], "new")) for l in _read_json(LEADS_PATH, [])]
    leads = [l for l in leads if l["status"] == "new"]
    leads.sort(key=lambda l: (-l.get("score", 0), -l.get("found", 0)))
    return leads[:60]


def set_lead_status(lead_id, value):
    if value not in ("new", "done", "skipped"):
        raise ValueError("Bad status")
    status = _read_json(LEAD_STATUS_PATH, {})
    status[str(lead_id)[:32]] = value
    _write_json(LEAD_STATUS_PATH, status)
    return {"ok": True}


CHECK_LOCK = threading.Lock()


def check_now():
    """Run one watcher check right away (the background watcher keeps its own 5-minute rhythm)."""
    if not CHECK_LOCK.acquire(blocking=False):
        raise ValueError("A check is already running")
    try:
        import leadwatch
        leadwatch.run_once()
    finally:
        CHECK_LOCK.release()
    return get_watcher()


def get_watcher():
    c = _read_json(WATCH_CFG, {})
    state = _read_json(os.path.join(os.path.dirname(WATCH_CFG), "leadwatch_state.json"), {})
    return {"status": state.get("last_run"),"your_name": c.get("your_name", ""), "company_name": c.get("company_name", "Aliprogrammers LLC"),
            "booking_link": c.get("booking_link", ""),
            "feeds": [f.get("url", "") for f in c.get("feeds", []) if f.get("url")]}


def set_watcher(new):
    urls = [u.strip() for u in new.get("feeds", []) if isinstance(u, str) and u.strip()]
    if len(urls) > 30:
        raise ValueError("At most 30 feeds")
    for u in urls:
        if not re.fullmatch(r"https://[^\s\"<>]{4,600}", u):
            raise ValueError("Each feed must be an https:// address: %s" % u[:60])
    link = str(new.get("booking_link", "")).strip()
    if link and not re.fullmatch(r"https://[^\s\"<>]{4,300}", link):
        raise ValueError("Booking link must be an https:// address")
    c = _read_json(WATCH_CFG, {})
    c["your_name"] = str(new.get("your_name", "")).strip()[:80]
    c["company_name"] = str(new.get("company_name", "")).strip()[:80]
    c["booking_link"] = link
    c["feeds"] = [{"name": "Alert %d" % (i + 1), "type": "rss", "url": u} for i, u in enumerate(urls)]
    _write_json(WATCH_CFG, c)
    return get_watcher()


def public_cfg(cfg):
    out = {k: cfg.get(k, "") for k in KEYS if k != "MAIL_PASSWORD"}
    out["has_password"] = bool(cfg.get("MAIL_PASSWORD"))
    out["configured"] = all(cfg.get(k) for k in
                            ("FROM_EMAIL", "MAIL_USER", "MAIL_PASSWORD", "SMTP_HOST"))
    return out


def smtp_connect(cfg):
    host, port = cfg["SMTP_HOST"], int(cfg.get("SMTP_PORT") or 465)
    mode = (cfg.get("SMTP_SECURITY") or "ssl").lower()
    ctx = ssl.create_default_context()
    if mode == "ssl":
        s = smtplib.SMTP_SSL(host, port, timeout=30, context=ctx)
    else:
        s = smtplib.SMTP(host, port, timeout=30)
        if mode == "starttls":
            s.ehlo()
            s.starttls(context=ctx)
    s.ehlo()   # must come before asking what the server supports
    # On an encrypted connection always sign in, so a wrong password is reported here.
    # Only the unencrypted "none" mode may skip it, and only if the server offers no sign-in.
    if mode != "none" or s.has_extn("auth"):
        s.login(cfg["MAIL_USER"], cfg["MAIL_PASSWORD"])
    return s


def imap_connect(cfg):
    if not cfg.get("IMAP_HOST"):
        raise ValueError("IMAP host is not set")
    m = imaplib.IMAP4_SSL(cfg["IMAP_HOST"], int(cfg.get("IMAP_PORT") or 993),
                          ssl_context=ssl.create_default_context(), timeout=30)
    user, pw = cfg["MAIL_USER"], cfg["MAIL_PASSWORD"]
    # Prefer AUTH PLAIN: it sends the password exactly as typed, with no quoting rules,
    # so symbols and non-English characters cannot be mangled. Fall back to LOGIN.
    if any(c.upper() == "AUTH=PLAIN" for c in m.capabilities):
        try:
            m.authenticate("PLAIN", lambda _: ("\0%s\0%s" % (user, pw)).encode("utf-8"))
            return m
        except imaplib.IMAP4.error as first:
            if m.state != "NONAUTH":
                raise
            try:
                m.login(user, pw)
                return m
            except (imaplib.IMAP4.error, UnicodeEncodeError):
                raise first
    m.login(user, pw)
    return m


def send_mail(cfg, to, subject, body, allow_braces=False, in_reply_to=""):
    name, addr = parseaddr(to)
    if not re.fullmatch(r"[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+", addr or ""):
        raise ValueError("Recipient address is not valid")
    if not subject.strip() or not body.strip():
        raise ValueError("Subject and message are required")
    if not allow_braces and re.search(r"\{[^}]+\}", body):
        raise ValueError("The message still has unfilled {placeholders}")
    msg = EmailMessage()
    msg["From"] = formataddr((cfg.get("FROM_NAME", ""), cfg["FROM_EMAIL"]))
    msg["To"] = addr
    msg["Subject"] = subject.strip().replace("\n", " ")
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=cfg["FROM_EMAIL"].split("@")[-1])
    # Threads the reply under the original in the recipient's mail app.
    if re.fullmatch(r"<[^<>\s]{3,900}>", in_reply_to or ""):
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.set_content(body)
    s = smtp_connect(cfg)
    try:
        s.send_message(msg)
    finally:
        try:
            s.quit()
        except Exception:
            pass
    if addr.lower() != cfg["FROM_EMAIL"].lower():
        log = _read_json(SENT_LOG, [])
        if addr.lower() not in log:
            _write_json(SENT_LOG, log + [addr.lower()])
    saved = False
    if cfg.get("SENT_FOLDER") and cfg.get("IMAP_HOST"):
        try:
            m = imap_connect(cfg)
            m.append('"%s"' % cfg["SENT_FOLDER"].replace('"', ""), "\\Seen",
                     imaplib.Time2Internaldate(time.time()), msg.as_bytes())
            m.logout()
            saved = True
        except Exception:
            pass
    return {"ok": True, "to": addr, "saved_to_sent": saved}


def list_inbox(cfg, limit=25):
    m = imap_connect(cfg)
    try:
        m.select("INBOX", readonly=True)
        _, data = m.uid("search", None, "ALL")
        uids = data[0].split()[-limit:]
        _, un = m.uid("search", None, "UNSEEN")
        unseen = set(un[0].split())
        out = []
        if uids:
            _, parts = m.uid("fetch", b",".join(uids),
                             "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
            for p in parts:
                if not isinstance(p, tuple):
                    continue
                mu = re.search(rb"UID (\d+)", p[0])
                if not mu:
                    continue
                h = email.message_from_bytes(p[1], policy=email.policy.default)
                out.append({"uid": mu.group(1).decode(),
                            "from": str(h.get("From", "")),
                            "subject": str(h.get("Subject", "(no subject)")),
                            "date": str(h.get("Date", "")),
                            "unread": mu.group(1) in unseen})
        out.sort(key=lambda r: int(r["uid"]), reverse=True)
        return out
    finally:
        try:
            m.logout()
        except Exception:
            pass


def _inline_cid_images(msg, body):
    """Swap cid: references for data: URIs so embedded pictures show.

    The reader frame blocks everything but images, and it cannot fetch a
    cid: URL, so pictures attached to the message itself would otherwise
    be broken while remote ones load.
    """
    for part in msg.walk():
        cid = (part.get("Content-ID") or "").strip().strip("<>")
        if not cid or part.get_content_maintype() != "image":
            continue
        data = part.get_payload(decode=True) or b""
        if not data or len(data) > 3_000_000:
            continue
        uri = "data:%s;base64,%s" % (part.get_content_type(), base64.b64encode(data).decode())
        body = body.replace("cid:" + cid, uri)
    return body


def _part_text(part):
    try:
        return part.get_content() if part else ""
    except Exception:
        raw = part.get_payload(decode=True) or b""
        return raw.decode(part.get_content_charset() or "utf-8", "replace")


def read_message(cfg, uid):
    if not uid.isdigit():
        raise ValueError("Bad message id")
    m = imap_connect(cfg)
    try:
        m.select("INBOX")
        _, parts = m.uid("fetch", uid, "(BODY.PEEK[])")
        raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
        if raw is None:
            raise ValueError("Message not found")
        # Opening an email marks it read on the server, as any mail app does,
        # so it shows as read in every client, not only here.
        try:
            m.uid("STORE", uid, "+FLAGS.SILENT", "(\\Seen)")
        except imaplib.IMAP4.error:
            pass
        msg = email.message_from_bytes(raw, policy=email.policy.default)
        html_body = _part_text(msg.get_body(preferencelist=("html",)))
        text = _part_text(msg.get_body(preferencelist=("plain",)))
        if html_body:
            # Scripts never run in the reader (its frame is sandboxed); they
            # are removed as well so nothing executable leaves this server.
            html_body = re.sub(r"(?is)<script\b.*?</script\s*>", "", html_body)
            html_body = _inline_cid_images(msg, html_body)[:4_000_000]
            if not text.strip():
                t = re.sub(r"(?is)<(script|style|head).*?</\1>", "", html_body)
                t = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</h\d>", "\n", t)
                text = html.unescape(re.sub(r"<[^>]+>", "", t))
                text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
        return {"uid": uid, "from": str(msg.get("From", "")),
                "reply_to": parseaddr(str(msg.get("Reply-To") or msg.get("From", "")))[1],
                "subject": str(msg.get("Subject", "")), "date": str(msg.get("Date", "")),
                "message_id": str(msg.get("Message-ID", "")).strip(),
                "body": text.strip()[:20000], "html": html_body}
    finally:
        try:
            m.logout()
        except Exception:
            pass


TRASH_NAMES = ("Trash", "INBOX.Trash", "Deleted Items", "Deleted Messages", "[Gmail]/Trash")


def _trash_folder(m):
    """The server's Trash folder: the one flagged \\Trash, else a usual name."""
    _, rows = m.list()
    names = []
    for row in rows or []:
        if not isinstance(row, bytes):
            continue
        mt = re.match(rb'\((?P<flags>[^)]*)\) (?:"[^"]*"|NIL) (?P<name>.+)$', row)
        if not mt:
            continue
        name = mt.group("name").decode("utf-8", "replace").strip()
        if name.startswith('"') and name.endswith('"'):
            name = name[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        if b"\\trash" in mt.group("flags").lower():
            return name
        names.append(name)
    lower = {n.lower(): n for n in names}
    return next((lower[t.lower()] for t in TRASH_NAMES if t.lower() in lower), None)


def delete_messages(cfg, uids):
    """Take messages out of the inbox: into Trash where the server has one,
    so a mistake can be undone there, otherwise deleted outright."""
    uids = [str(u) for u in uids or [] if str(u).isdigit()][:500]
    if not uids:
        raise ValueError("No messages selected")
    uidset = ",".join(uids)
    m = imap_connect(cfg)
    try:
        trash = _trash_folder(m)
        m.select("INBOX")
        caps = {c.upper() for c in m.capabilities}
        quoted = '"%s"' % trash.replace("\\", "\\\\").replace('"', '\\"') if trash else None
        if trash and trash.upper() != "INBOX":
            if "MOVE" in caps:
                try:
                    typ, _ = m.uid("MOVE", uidset, quoted)
                except imaplib.IMAP4.error:
                    typ = "NO"
                if typ == "OK":
                    return {"deleted": len(uids), "trash": trash}
            typ, _ = m.uid("COPY", uidset, quoted)
            if typ != "OK":
                raise ValueError("Could not move the messages to " + trash)
        m.uid("STORE", uidset, "+FLAGS.SILENT", "(\\Deleted)")
        if "UIDPLUS" in caps:
            m.uid("EXPUNGE", uidset)
        else:
            m.expunge()
        return {"deleted": len(uids), "trash": trash}
    finally:
        try:
            m.logout()
        except Exception:
            pass


def test_connection(cfg):
    res = {}
    try:
        smtp_connect(cfg).quit()
        res["smtp"] = "OK"
    except Exception as e:
        res["smtp"] = "Failed: %s" % e
    if cfg.get("IMAP_HOST"):
        try:
            imap_connect(cfg).logout()
            res["imap"] = "OK"
        except Exception as e:
            res["imap"] = "Failed: %s" % e
    else:
        res["imap"] = "Not set (inbox will be unavailable)"
    return res


def access_code():
    """Code the phone must enter once. Stored next to the settings file."""
    path = os.path.join(os.path.dirname(ENV_PATH), "app_code.txt")
    try:
        with open(path, encoding="utf-8") as f:
            code = f.read().strip()
        if len(code) >= 8:
            return code
    except OSError:
        pass
    code = "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(10))
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(code + "\n")
    return code


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


_ICON = None


def icon_png(size=180):
    """Home-screen icon: dark square with an orange disc. Built once, no image library."""
    global _ICON
    if _ICON is None:
        c, r, rows = size / 2, size * 0.27, bytearray()
        for y in range(size):
            rows.append(0)
            for x in range(size):
                rows += b"\xb4\x53\x0a" if (x - c) ** 2 + (y - c) ** 2 < r * r else b"\x1c\x1b\x19"
        def chunk(t, d):
            return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
        _ICON = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
                 + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b""))
    return _ICON


MANIFEST = json.dumps({
    "name": "Aliprogrammers Leads", "short_name": "Leads", "start_url": "/",
    "display": "standalone", "background_color": "#f6f3ec", "theme_color": "#1c1b19",
    "icons": [{"src": "/icon.png", "sizes": "180x180", "type": "image/png"}]}).encode()

LOGIN_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Leads: sign in</title>
<link rel="apple-touch-icon" href="/icon.png">
<style>body{margin:0;font:17px/1.5 system-ui,sans-serif;background:#f6f3ec;color:#1c1b19}
main{max-width:360px;margin:18vh auto 0;padding:0 24px}h1{font:700 26px Georgia,serif;margin:0 0 6px}
p{color:#6b675f;margin:0 0 18px}input,button{width:100%;font:17px system-ui,sans-serif;padding:12px;box-sizing:border-box}
input{border:1px solid #d9d4c8;margin-bottom:10px}button{background:#1c1b19;color:#fff;border:0;font-weight:600}
.e{color:#a3331f}</style></head><body><main><h1>Aliprogrammers Leads</h1>
<p>Enter the access code shown in the terminal where mailapp.py is running.</p>__MSG__
<form method="post" action="/login"><input name="code" autocomplete="off" autocapitalize="none"
autocorrect="off" spellcheck="false" placeholder="Access code" required><button>Open</button></form>
</main></body></html>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "mailapp"

    def log_message(self, fmt, *args):
        pass

    def _allowed(self):
        """Only this computer, or in --phone mode a device on the local network, may connect.
        The Host must be a literal local address, which blocks DNS-rebinding web pages."""
        host = self.headers.get("Host") or ""
        if APP_HOST:
            origin = self.headers.get("Origin")
            return host.lower() == APP_HOST and (origin is None or origin == "https://" + APP_HOST)
        name, _, port = host.rpartition(":")
        if port != str(PORT):
            return False
        if name not in ("127.0.0.1", "localhost"):
            if not PHONE:
                return False
            try:
                ip = ipaddress.ip_address(name)
            except ValueError:
                return False
            if not (ip.is_private or ip.is_loopback):
                return False
        origin = self.headers.get("Origin")
        return origin is None or origin == "http://" + host

    def _authed(self):
        if not AUTH or (not APP_HOST and self.client_address[0] in ("127.0.0.1", "::1")):
            return True
        cookie = SimpleCookie(self.headers.get("Cookie") or "")
        return "sid" in cookie and cookie["sid"].value in SESSIONS

    def _raw(self, code, ctype, data, extra=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _login(self):
        n = min(int(self.headers.get("Content-Length") or 0), 500)
        code = urllib.parse.parse_qs(self.rfile.read(n).decode("utf-8", "replace")).get("code", [""])[0]
        now = time.time()
        if now >= FAILS["until"] and hmac.compare_digest(code.strip().lower().encode(), access_code().encode()):
            FAILS["n"] = 0
            sid = secrets.token_urlsafe(32)
            SESSIONS.add(sid)
            return self._raw(303, "text/plain", b"", [
                ("Location", "/"),
                ("Set-Cookie", "sid=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=2592000%s"
                 % (sid, "; Secure" if APP_HOST else ""))])
        if now >= FAILS["until"]:
            FAILS["n"] += 1
            if FAILS["n"] >= 8:
                FAILS["n"], FAILS["until"] = 0, now + 600
        self._raw(303, "text/plain", b"", [("Location", "/?bad=1")])

    def _json(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self._allowed():
            return self._json(403, {"error": "Forbidden"})
        path, _, query = self.path.partition("?")
        if path == "/icon.png":
            return self._raw(200, "image/png", icon_png())
        if path == "/manifest.json":
            return self._raw(200, "application/manifest+json", MANIFEST)
        if not self._authed():
            if path.startswith("/api/"):
                return self._json(401, {"error": "Sign in first"})
            msg = ('<p class="e">Too many wrong codes. Wait 10 minutes.</p>' if time.time() < FAILS["until"]
                   else '<p class="e">That code is not right.</p>' if "bad=1" in query else "")
            return self._raw(200, "text/html; charset=utf-8", LOGIN_PAGE.replace("__MSG__", msg).encode())
        try:
            if path in ("/", "/outreach.html"):
                with open(os.path.join(HERE, "outreach.html"), "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif path in ("/tracker", "/tracker.html"):
                with open(os.path.join(HERE, "tracker.html"), "rb") as f:
                    self._raw(200, "text/html; charset=utf-8", f.read())
            elif path == "/api/status":
                self._json(200, public_cfg(load_cfg()))
            elif path == "/api/watcher":
                self._json(200, get_watcher())
            elif path == "/api/leads":
                self._json(200, {"leads": list_leads()})
            elif path == "/api/inbox":
                self._json(200, {"messages": list_inbox(load_cfg())})
            elif path == "/api/message":
                uid = dict(q.split("=", 1) for q in query.split("&") if "=" in q).get("uid", "")
                self._json(200, read_message(load_cfg(), uid))
            else:
                self._json(404, {"error": "Not found"})
        except Exception as e:
            self._json(500, {"error": str(e)})

    def do_POST(self):
        if not self._allowed():
            return self._json(403, {"error": "Forbidden"})
        if self.path == "/login" and AUTH:
            return self._login()
        if not self._authed():
            return self._json(401, {"error": "Sign in first"})
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            return self._json(403, {"error": "Forbidden"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 200000:
                return self._json(413, {"error": "Too large"})
            body = json.loads(self.rfile.read(n) or b"{}")
            if self.path == "/api/settings":
                self._json(200, public_cfg(save_cfg(body)))
            elif self.path == "/api/watcher":
                self._json(200, set_watcher(body))
            elif self.path == "/api/check":
                self._json(200, check_now())
            elif self.path == "/api/lead":
                self._json(200, set_lead_status(body.get("id", ""), body.get("status", "")))
            elif self.path == "/api/test":
                self._json(200, test_connection(load_cfg()))
            elif self.path == "/api/send":
                cfg = load_cfg()
                if not public_cfg(cfg)["configured"]:
                    return self._json(400, {"error": "Email account is not set up yet"})
                # A message typed in the inbox composer is free text, so braces
                # are allowed there; the outreach templates still check them.
                self._json(200, send_mail(cfg, body.get("to", ""), body.get("subject", ""),
                                          body.get("body", ""), allow_braces=bool(body.get("free")),
                                          in_reply_to=str(body.get("in_reply_to", ""))))
            elif self.path == "/api/delete":
                self._json(200, delete_messages(load_cfg(), body.get("uids", [])))
            else:
                self._json(404, {"error": "Not found"})
        except Exception as e:
            self._json(500, {"error": str(e)})


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("0.0.0.0" if PHONE else "127.0.0.1", PORT), Handler)
    print("Mail app running. On this computer open http://127.0.0.1:%d  (Ctrl+C to stop)" % PORT)
    if APP_HOST:
        access_code()
        print("Server mode for https://%s (access code is in app_code.txt next to mail.env)" % APP_HOST)
    if PHONE:
        print("On your iPhone (same Wi-Fi) open  http://%s:%d  in Safari" % (lan_ip(), PORT))
        print("Access code: %s" % access_code())
        print("Then tap Share > Add to Home Screen to install it as an app.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)
