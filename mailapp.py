#!/usr/bin/env python3
"""Local mail app for the outreach page.

Run on your own computer:   python3 mailapp.py
Then open:                  http://127.0.0.1:8765

Sends through your own SMTP account and reads your inbox over IMAP.
Settings (including the password) are stored only in mail.env next to
this file. Uses the Python standard library; nothing to install.
"""
import email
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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.environ.get("MAIL_ENV", os.path.join(HERE, "mail.env"))
PORT = int(os.environ.get("MAILAPP_PORT", "8765"))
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
        s.ehlo()
        if mode == "starttls":
            s.starttls(context=ctx)
            s.ehlo()
    if mode != "none" or cfg.get("MAIL_PASSWORD"):
        if s.has_extn("auth"):
            s.login(cfg["MAIL_USER"], cfg["MAIL_PASSWORD"])
    return s


def imap_connect(cfg):
    if not cfg.get("IMAP_HOST"):
        raise ValueError("IMAP host is not set")
    m = imaplib.IMAP4_SSL(cfg["IMAP_HOST"], int(cfg.get("IMAP_PORT") or 993),
                          ssl_context=ssl.create_default_context(), timeout=30)
    m.login(cfg["MAIL_USER"], cfg["MAIL_PASSWORD"])
    return m


def send_mail(cfg, to, subject, body, allow_braces=False):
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


def read_message(cfg, uid):
    if not uid.isdigit():
        raise ValueError("Bad message id")
    m = imap_connect(cfg)
    try:
        m.select("INBOX", readonly=True)
        _, parts = m.uid("fetch", uid, "(BODY.PEEK[])")
        raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
        if raw is None:
            raise ValueError("Message not found")
        msg = email.message_from_bytes(raw, policy=email.policy.default)
        part = msg.get_body(preferencelist=("plain", "html"))
        text = part.get_content() if part else ""
        if part and part.get_content_type() == "text/html":
            text = re.sub(r"(?is)<(script|style).*?</\1>", "", text)
            text = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", text)
            text = html.unescape(re.sub(r"<[^>]+>", "", text))
        return {"uid": uid, "from": str(msg.get("From", "")),
                "reply_to": parseaddr(str(msg.get("Reply-To") or msg.get("From", "")))[1],
                "subject": str(msg.get("Subject", "")), "date": str(msg.get("Date", "")),
                "body": text.strip()[:20000]}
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


class Handler(BaseHTTPRequestHandler):
    server_version = "mailapp"

    def log_message(self, fmt, *args):
        pass

    def _allowed(self):
        """Only this computer's own page may call the API."""
        ok_hosts = {"127.0.0.1:%d" % PORT, "localhost:%d" % PORT}
        if self.headers.get("Host") not in ok_hosts:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in {"http://" + h for h in ok_hosts}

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
        try:
            if path in ("/", "/outreach.html"):
                with open(os.path.join(HERE, "outreach.html"), "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif path == "/api/status":
                self._json(200, public_cfg(load_cfg()))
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
        if not self._allowed() or "application/json" not in (self.headers.get("Content-Type") or ""):
            return self._json(403, {"error": "Forbidden"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 200000:
                return self._json(413, {"error": "Too large"})
            body = json.loads(self.rfile.read(n) or b"{}")
            if self.path == "/api/settings":
                self._json(200, public_cfg(save_cfg(body)))
            elif self.path == "/api/lead":
                self._json(200, set_lead_status(body.get("id", ""), body.get("status", "")))
            elif self.path == "/api/test":
                self._json(200, test_connection(load_cfg()))
            elif self.path == "/api/send":
                cfg = load_cfg()
                if not public_cfg(cfg)["configured"]:
                    return self._json(400, {"error": "Email account is not set up yet"})
                self._json(200, send_mail(cfg, body.get("to", ""), body.get("subject", ""),
                                          body.get("body", "")))
            else:
                self._json(404, {"error": "Not found"})
        except Exception as e:
            self._json(500, {"error": str(e)})


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print("Mail app running. Open http://127.0.0.1:%d in your browser. Ctrl+C to stop." % PORT)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)
