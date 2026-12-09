#!/usr/bin/env python3
"""Lead watcher: checks public feeds every 5 minutes for people asking for
development, AI or SEO help, scores each post, writes a draft reply, and
emails you an alert for the good ones. It also alerts you when a prospect
you emailed replies, so you can take over.

Run on your own computer, next to mailapp.py:

    python3 leadwatch.py           # keeps running, checks every 5 minutes
    python3 leadwatch.py --once    # one check, then exit (for cron)

It never contacts anyone by itself. Drafts wait in the outreach page
(http://127.0.0.1:8765) for you to review and send.

Sources are RSS/Atom feeds and the Hacker News search API, set in
leadwatch.json (created on first run). To cover LinkedIn, X, Facebook and
Instagram posts, create Google Alerts with "Deliver to: RSS feed" and add
each feed URL to the "feeds" list.
"""
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parseaddr

import mailapp

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("LEADWATCH_DIR", HERE)
CONFIG_PATH = os.path.join(DATA, "leadwatch.json")
LEADS_PATH = os.path.join(DATA, "leads.json")
STATE_PATH = os.path.join(DATA, "leadwatch_state.json")
SENT_LOG = os.path.join(DATA, "sent_log.json")
MAX_ALERTS_PER_RUN = 5
MAX_LEADS_KEPT = 500

DEFAULT_CONFIG = {
    "poll_seconds": 300,
    "your_name": "",
    "booking_link": "",
    "alert_min_score": 7,
    "skills": ["python", "django", "fastapi", "flask", "javascript", "typescript", "react",
               "next.js", "nextjs", "node", "vue", "php", "laravel", "wordpress",
               "llm", "openai", "claude", "chatbot", "ai agent", "generative ai", "rag",
               "automation", "scraping", "api", "seo", "digital marketing", "mvp", "saas"],
    "feeds": [
        {"name": "Reddit r/forhire", "type": "rss",
         "url": "https://www.reddit.com/r/forhire/new/.rss", "must_contain": ["[hiring]"]},
        {"name": "Reddit r/jobbit", "type": "rss",
         "url": "https://www.reddit.com/r/jobbit/new/.rss", "must_contain": ["[hiring]"]},
        {"name": "Hacker News", "type": "hn", "query": "SEEKING FREELANCER"}
    ]
}

HIRING = ["[hiring]", "looking for a developer", "looking for a freelance", "need a developer",
          "seeking freelancer", "hire a developer", "looking to hire", "need someone to build",
          "need help building", "looking for someone to", "recommend a developer", "contractor"]
URGENT = ["asap", "urgent", "this week", "deadline", "immediately", "start now", "right away"]
OFFERING = ["[for hire]", "seeking work", "i am available for", "available for hire", "hire me"]
NO_PAY = ["equity only", "unpaid", "for free", "no budget", "volunteer", "rev share", "revenue share"]
NOT_FREELANCE = ["onsite only", "on-site only", "full-time only", "no freelancers", "no contractors"]
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)


def load_config():
    if not os.path.exists(CONFIG_PATH):
        write_json(CONFIG_PATH, DEFAULT_CONFIG)
        print("Created leadwatch.json. Edit it to add your name, booking link and feeds.")
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(read_json(CONFIG_PATH, {}))
    cfg["poll_seconds"] = max(300, int(cfg.get("poll_seconds") or 300))
    return cfg


def fetch(url):
    if not url.lower().startswith(("https://", "http://")):
        raise ValueError("Feed URL must start with http:// or https://")
    req = urllib.request.Request(url, headers={"User-Agent": "leadwatch/1.0 (personal feed reader)"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read(2_000_000)


def clean(text):
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text or "")
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def real_link(link):
    """Google Alerts wraps links in a redirect; return the real target."""
    p = urllib.parse.urlparse(link)
    if p.netloc.endswith("google.com") and p.path == "/url":
        q = urllib.parse.parse_qs(p.query)
        return (q.get("url") or q.get("q") or [link])[0]
    return link


def parse_feed(data):
    if b"<!DOCTYPE" in data[:2000] or b"<!ENTITY" in data:
        raise ValueError("Feed contains a DOCTYPE; refused")
    root = ET.fromstring(data)
    items = []
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if tag not in ("item", "entry"):
            continue
        f = {}
        for c in el:
            t = c.tag.split("}")[-1]
            if t == "link":
                f.setdefault("link", c.get("href") or (c.text or "").strip())
            elif t in ("title", "description", "summary", "content", "guid", "id",
                       "pubDate", "updated", "published"):
                f.setdefault(t, c.text or "")
        items.append({
            "title": clean(f.get("title", "")),
            "text": clean(f.get("content") or f.get("description") or f.get("summary") or ""),
            "link": real_link(f.get("link", "")),
            "key": f.get("guid") or f.get("id") or f.get("link", ""),
            "published": f.get("pubDate") or f.get("published") or f.get("updated") or "",
        })
    return items


def parse_hn(data):
    items = []
    for h in json.loads(data).get("hits", []):
        text = clean(h.get("comment_text") or h.get("story_text") or "")
        items.append({
            "title": h.get("title") or text[:90],
            "text": text,
            "link": "https://news.ycombinator.com/item?id=%s" % h.get("objectID"),
            "key": "hn-%s" % h.get("objectID"),
            "published": h.get("created_at", ""),
        })
    return items


def get_items(feed):
    if feed.get("type") == "hn":
        url = ("https://hn.algolia.com/api/v1/search_by_date?tags=comment&hitsPerPage=40&query="
               + urllib.parse.quote('"%s"' % feed.get("query", "SEEKING FREELANCER")))
        return parse_hn(fetch(url))
    return parse_feed(fetch(feed["url"]))


def score(item, cfg):
    blob = (item["title"] + " " + item["text"]).lower()
    has = lambda words: [w for w in words if w in blob]
    skills = []
    for s in cfg["skills"]:
        if re.search(r"(?<![a-z0-9])" + re.escape(s.lower()) + r"(?![a-z0-9])", blob):
            skills.append(s)
    emails = [e for e in dict.fromkeys(EMAIL_RE.findall(item["title"] + " " + item["text"]))
              if not e.lower().endswith((".png", ".jpg", ".gif"))]
    reasons, n = [], 5
    if has(HIRING):
        n += 1; reasons.append("asks for help")
    if skills:
        n += 2 if len(skills) >= 2 else 1; reasons.append("matches: " + ", ".join(skills[:5]))
    if re.search(r"[$€£]\s?\d|\bbudget\b|\bper hour\b|/hr\b", blob):
        n += 1; reasons.append("mentions budget")
    if has(URGENT):
        n += 1; reasons.append("urgent")
    if emails:
        n += 1; reasons.append("contact email in post")
    if has(OFFERING):
        n -= 4; reasons.append("is offering services, not hiring")
    if has(NO_PAY):
        n -= 2; reasons.append("no pay")
    if has(NOT_FREELANCE):
        n -= 2; reasons.append("not open to freelancers")
    if not skills:
        n -= 1; reasons.append("no skill match")
    return max(1, min(10, n)), reasons, skills, emails


def draft(item, skills, cfg):
    topic = item["title"][:80].rstrip(" .") or "your post"
    stack = ", ".join(skills[:3]) if skills else "web development and AI"
    lines = ['Hi, I saw your post "%s".' % topic,
             "",
             "I'm a software engineer and I work with %s day to day. "
             "I can start this week, and I share progress in short weekly demos so you always "
             "see where things stand." % stack,
             "",
             "Could you tell me a bit more about what you need built and by when? "
             "I can then send you examples of similar work and a clear estimate."]
    if cfg.get("booking_link"):
        lines += ["", "If a quick call is easier, you can pick a time here: %s" % cfg["booking_link"]]
    lines += ["", cfg.get("your_name") or "{your name}"]
    return "\n".join(lines)


def alert(mailcfg, subject, body):
    if not mailapp.public_cfg(mailcfg)["configured"]:
        print("  (no email alert: set up your email account in the outreach page first)")
        return False
    try:
        mailapp.send_mail(mailcfg, mailcfg["FROM_EMAIL"], subject, body, allow_braces=True)
        return True
    except Exception as e:
        print("  alert email failed: %s" % e)
        return False


def check_feeds(cfg, mailcfg, state):
    leads = read_json(LEADS_PATH, [])
    known = {l["id"] for l in leads}
    baselined = set(state.setdefault("baselined", []))
    fresh, alerts = [], 0
    for feed in cfg["feeds"]:
        name = feed.get("name") or feed.get("url") or "feed"
        try:
            items = get_items(feed)
        except Exception as e:
            print("  %s: could not fetch (%s)" % (name, e))
            continue
        first_time = name not in baselined
        added = 0
        for it in items:
            lid = hashlib.sha1((it["key"] or it["link"] or it["title"]).encode()).hexdigest()[:16]
            if lid in known:
                continue
            blob = (it["title"] + " " + it["text"]).lower()
            if feed.get("must_contain") and not any(w.lower() in blob for w in feed["must_contain"]):
                continue
            n, reasons, skills, emails = score(it, cfg)
            lead = {"id": lid, "source": name, "title": it["title"][:200], "text": it["text"][:1500],
                    "link": it["link"], "published": it["published"], "found": int(time.time()),
                    "score": n, "reasons": reasons, "emails": emails[:3],
                    "draft": draft(it, skills, cfg), "alert": not first_time}
            known.add(lid); fresh.append(lead); added += 1
        print("  %s: %d new" % (name, added))
        if first_time:
            baselined.add(name)
    for lead in sorted(fresh, key=lambda l: -l["score"]):
        if lead.pop("alert") and lead["score"] >= cfg["alert_min_score"] and alerts < MAX_ALERTS_PER_RUN:
            body = ("New lead, score %d/10 (%s)\nSource: %s\nPost: %s\n\n%s\n\n%s\n\n--- Draft reply ---\n%s\n\n"
                    "Open http://127.0.0.1:8765 to review and send."
                    % (lead["score"], "; ".join(lead["reasons"]), lead["source"], lead["link"],
                       lead["title"], lead["text"][:600], lead["draft"]))
            if alert(mailcfg, "New lead (%d/10): %s" % (lead["score"], lead["title"][:70]), body):
                alerts += 1
    if fresh:
        write_json(LEADS_PATH, (fresh + leads)[:MAX_LEADS_KEPT])
    state["baselined"] = sorted(baselined)
    return len(fresh), alerts


def check_replies(mailcfg, state):
    """Alert when someone you emailed from the outreach page writes back."""
    sent = {a.lower() for a in read_json(SENT_LOG, [])}
    if not sent or not mailcfg.get("IMAP_HOST") or not mailapp.public_cfg(mailcfg)["configured"]:
        return 0
    seen = set(state.setdefault("reply_uids", []))
    count = 0
    try:
        for m in mailapp.list_inbox(mailcfg, limit=40):
            addr = parseaddr(m["from"])[1].lower()
            if m["uid"] in seen or addr not in sent:
                continue
            seen.add(m["uid"])
            if alert(mailcfg, "REPLY from a lead: %s" % m["from"][:80],
                     "%s replied to your outreach.\nSubject: %s\nDate: %s\n\n"
                     "Open http://127.0.0.1:8765, read it in the Inbox and take over from here."
                     % (m["from"], m["subject"], m["date"])):
                count += 1
    except Exception as e:
        print("  reply check failed: %s" % e)
    state["reply_uids"] = sorted(seen)[-500:]
    return count


def run_once():
    cfg, mailcfg = load_config(), mailapp.load_cfg()
    state = read_json(STATE_PATH, {})
    print(time.strftime("%Y-%m-%d %H:%M:%S"), "checking %d feeds" % len(cfg["feeds"]))
    new, alerts = check_feeds(cfg, mailcfg, state)
    replies = check_replies(mailcfg, state)
    write_json(STATE_PATH, state)
    print("  done: %d new leads, %d lead alerts, %d reply alerts" % (new, alerts, replies))
    return cfg["poll_seconds"]


if __name__ == "__main__":
    if "--once" in sys.argv:
        run_once()
        sys.exit(0)
    print("Lead watcher running. Ctrl+C to stop.")
    while True:
        try:
            wait = run_once()
        except KeyboardInterrupt:
            sys.exit(0)
        except Exception as e:
            print("  run failed: %s" % e)
            wait = 300
        try:
            time.sleep(wait)
        except KeyboardInterrupt:
            sys.exit(0)
