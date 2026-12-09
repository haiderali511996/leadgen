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

It looks for United States business owners on LinkedIn and Facebook asking
for development or marketing help. Sources are Google Alerts RSS feeds:
create alerts with Region "United States" and "Deliver to: RSS feed", then
add each feed URL to "feeds" in leadwatch.json (created on first run).
Run it once with no feeds to see suggested alert searches.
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
    "company_name": "Aliprogrammers LLC",
    "app_url": "http://127.0.0.1:8765",
    "booking_link": "",
    "alert_min_score": 7,
    "us_only": True,
    "alert_unknown_location": False,
    "skills": ["python", "django", "fastapi", "javascript", "typescript", "react", "next.js",
               "nextjs", "node", "php", "laravel", "wordpress", "shopify", "website", "web app",
               "web developer", "web design", "mobile app", "software", "e-commerce", "ecommerce",
               "llm", "openai", "chatbot", "ai agent", "generative ai", "automation", "api",
               "mvp", "saas", "crm"],
    "marketing": ["seo", "digital marketing", "marketing", "social media", "google ads",
                  "facebook ads", "ppc", "lead generation", "email marketing",
                  "content marketing", "google business profile", "local seo"],
    "feeds": []
}

ALERT_QUERIES = [
    'site:linkedin.com/posts "looking for a web developer"',
    'site:linkedin.com/posts "looking for a developer" "my business"',
    'site:linkedin.com/posts "need a website" OR "need a new website"',
    'site:linkedin.com/posts "looking for a marketing agency" OR "looking for a marketer"',
    'site:linkedin.com/posts "recommend" "SEO" OR "web developer" OR "marketing agency"',
    'site:facebook.com "looking for a web developer" OR "need a website"',
    'site:facebook.com "looking for someone" "marketing" OR "SEO" OR "social media"',
    'site:facebook.com "can anyone recommend" "web developer" OR "marketing"',
]
US_STATES = ("alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|"
             "georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|"
             "massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|"
             "new hampshire|new jersey|new mexico|new york|north carolina|north dakota|ohio|"
             "oklahoma|oregon|pennsylvania|rhode island|south carolina|south dakota|tennessee|"
             "texas|utah|vermont|virginia|washington|west virginia|wisconsin|wyoming")
US_CITIES = ("los angeles|chicago|houston|phoenix|philadelphia|san antonio|san diego|dallas|"
             "austin|san jose|san francisco|seattle|denver|boston|atlanta|miami|las vegas|"
             "portland|nashville|detroit|charlotte|orlando|tampa|minneapolis|brooklyn|nyc")
US_RE = re.compile(r"\b(usa|u\.s\.a?\.?|united states|us[- ]based|us only|stateside|"
                   r"(?:e|c|m|p)[sd]t|eastern time|pacific time|central time|%s|%s)\b"
                   % (US_STATES, US_CITIES), re.I)
US_ST_RE = re.compile(r",\s?(AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|"
                      r"MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|"
                      r"WV|WI|WY|DC)\b")
FOREIGN_RE = re.compile(r"(£|€|₹|\+44|\+91|\+92|\+61|\+971|\b(uk|united kingdom|london|india|"
                        r"pakistan|australia|canada|toronto|dubai|uae|nigeria|germany|europe|"
                        r"philippines|bangladesh|singapore|ireland)\b)", re.I)
PHONE_RE = re.compile(r"(?<![\d.])(?:\+?1[\s.-]?)?\(?([2-9]\d{2})\)?[\s.-]?([2-9]\d{2})[\s.-]?(\d{4})(?!\d|\.\d)")


def location(text):
    """Return 'us', 'foreign' or 'unknown' from signals in the post text."""
    if PHONE_RE.search(text) or US_RE.search(text) or US_ST_RE.search(text):
        return "us"
    return "foreign" if FOREIGN_RE.search(text) else "unknown"


HIRING = ["looking for a web developer", "looking for a marketer", "looking for a marketing",
          "looking for an agency", "need a website", "need a new website", "need a marketing",
          "need help with my website", "need help with marketing", "can anyone recommend",
          "any recommendations for", "does anyone know a", "looking for someone who can",
          "looking for an seo", "need an seo", "need someone to manage", "[hiring]", "looking for a developer", "looking for a freelance", "need a developer",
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
    if os.environ.get("APP_URL"):
        cfg["app_url"] = os.environ["APP_URL"]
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


# A post is an advert when the writer offers a service, and a lead when they ask for one.
SELLER_RE = re.compile(
    r"\b(if|do|does|did) (you|u|your (business|company|brand)|anyone|any one)\b[^.!?]{0,60}\b(need|needs|want|wants|looking)\b"
    r"|\b(need|want|looking for|searching for)\b[^.!?]{0,70}\?"          # "Need a website?"
    r"|\b(we|i|our team|our agency) (can |will |also )?(build|create|design|develop|make|offer|provide|deliver|specialize|specialise|help (you|businesses|brands|companies|clients))\b"
    r"|\b(we|i) (are|am|'m|'re) (a |an )?(web|website|software|app|seo|freelance|full[- ]stack|digital|marketing|wordpress|shopify)\b"
    r"|\b(i'?ll|we'?ll|i will|we will) (build|create|design|develop|make|run|manage|handle|get you)\b"
    r"|\b(our|my) (services|agency|team|portfolio|packages|pricing|clients|work speaks)\b"
    r"|\b(dm|inbox|message|text|call|contact|whatsapp|email) (me|us)\b[^.!?]{0,40}\b(for (a|an|your|more|details|info|pricing|quote)|to get|today|now)\b"
    r"|\b(ran|run|done|built|managed|handled) for you\b"
    r"|\b(hire (me|us)|available for (hire|work|projects|new)|open for (work|projects)|taking (on )?(new )?clients|accepting (new )?clients)\b"
    r"|\b(free (quote|consultation|audit|demo|mockup)|get (a|your) (free|custom) |starting (at|from) [$€£]|affordable|packages? (start|from)|limited slots|special offer|discount)\b"
    r"|\b(grow|scale|boost|skyrocket|transform) your (business|brand|sales|revenue|online presence)\b"
    r"|\b(years?|yrs) of experience\b|\bcheck (out )?(my|our) (portfolio|work|website)\b", re.I)
BUYER_RE = re.compile(
    r"\b(i|we|my (company|business|boss|client|friend|wife|husband|brother|sister|mom|dad|team|nonprofit|church)|our (company|business|team|nonprofit|church))"
    r"( am| are|'m|'re|’m|’re| is)?( currently| really| urgently| also| still| just)? (need|needs|looking for|in need of|searching for|seeking|hiring|want to hire|wants to hire|trying to find|on the hunt for)\b"
    r"|\b(can|could|does|do|will) (anyone|any one|anybody|someone|somebody|y'?all|you guys) (recommend|know|suggest|refer|help me find)\b"
    r"|\b(any|looking for|need|seeking) (recommendations?|referrals?|suggestions?)\b"
    r"|\b(who|whom) (do|would|can) (you|y'?all) (recommend|use|suggest)\b"
    r"|\b(need|needed|looking for|seeking|want)\b[^.!?]{0,60}\bfor (my|our)\b"
    r"|\b(dm|message|text|call|email) me if you (build|do|can|are|have|offer|know)\b"
    r"|\biso\b|\bin search of\b|\bplease recommend\b|\bwho (built|made|designed|does) your\b", re.I)


def post_kind(text):
    """'seller' = someone advertising their services, 'buyer' = someone asking, 'mixed', or 'unclear'."""
    sells, buys = bool(SELLER_RE.search(text)), bool(BUYER_RE.search(text))
    return "mixed" if sells and buys else "seller" if sells else "buyer" if buys else "unclear"


def score(item, cfg):
    blob = (item["title"] + " " + item["text"]).lower()
    has = lambda words: [w for w in words if w in blob]
    skills = []
    for s in cfg["skills"]:
        if re.search(r"(?<![a-z0-9])" + re.escape(s.lower()) + r"(?![a-z0-9])", blob):
            skills.append(s)
    mkt = [m for m in cfg.get("marketing", [])
           if re.search(r"(?<![a-z0-9])" + re.escape(m.lower()) + r"(?![a-z0-9])", blob)]
    raw = item["title"] + " " + item["text"]
    emails = [e for e in dict.fromkeys(EMAIL_RE.findall(raw))
              if not e.lower().endswith((".png", ".jpg", ".gif"))]
    phones = list(dict.fromkeys("+1" + "".join(m) for m in PHONE_RE.findall(raw)))
    loc = location(raw)
    reasons, n = [], 5
    if loc == "us":
        n += 1; reasons.append("US")
    elif loc == "unknown":
        reasons.append("location unknown")
    if mkt:
        n += 1; reasons.append("marketing: " + ", ".join(mkt[:3]))
    if phones:
        n += 1; reasons.append("phone in post")
    kind = post_kind(raw)
    if kind == "buyer":
        n += 2; reasons.append("is asking for help")
    elif kind == "unclear" and has(HIRING):
        n += 1; reasons.append("may be asking for help")
    elif kind == "mixed":
        n -= 2; reasons.append("may be an advert")
    elif kind == "seller":
        n -= 5; reasons.append("advert: the writer is offering services")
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
    if not skills and not mkt:
        n -= 1; reasons.append("no skill match")
    if kind == "seller":
        loc = "seller"          # callers drop these, like posts from outside the US
    return max(1, min(10, n)), reasons, skills, emails, phones, mkt, loc


def rescore_stored(leads, cfg):
    """Apply the current rules to leads already saved, so rule fixes clean up the list."""
    kept = []
    for lead in leads:
        n, reasons, _, emails, phones, _, loc = score({"title": lead["title"], "text": lead["text"]}, cfg)
        if loc == "seller" or (cfg.get("us_only") and loc == "foreign"):
            continue
        kept.append(dict(lead, score=n, reasons=reasons, emails=emails[:3], phones=phones[:3]))
    return kept


def draft(item, skills, mkt, cfg):
    topic = item["title"][:80].rstrip(" .") or "your post"
    if mkt and not skills:
        who = ("I'm a senior software engineer who also runs SEO and digital marketing for "
               "small businesses, so I handle both the technical side and the campaigns "
               "(%s)." % ", ".join(mkt[:3]))
        ask = ("Could you tell me what result you're after (more calls, more bookings, more "
               "online sales) and what you've tried so far? I'll reply with what I'd change "
               "first and what it would cost.")
    else:
        stack = ", ".join((skills + mkt)[:3]) if skills else "web development"
        who = ("I'm a senior software engineer and this is the kind of work I do every day "
               "(%s). I run %s. I can start this week, and I share progress in short weekly demos so "
               "you always see where things stand."
               % (stack, cfg.get("company_name") or "my own development studio"))
        ask = ("Could you tell me a bit more about what you need built and by when? "
               "I'll reply with examples of similar work and a clear estimate.")
    lines = ['Hi, I saw your post: "%s".' % topic, "", who, "", ask]
    if cfg.get("booking_link"):
        lines += ["", "If a quick call is easier, you can pick a time here: %s" % cfg["booking_link"]]
    lines += ["", cfg.get("your_name") or "{your name}"]
    if cfg.get("company_name"):
        lines.append(cfg["company_name"])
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
    before = read_json(LEADS_PATH, [])
    leads = rescore_stored(before, cfg)
    skipped = 0
    known = {l["id"] for l in leads}
    baselined = set(state.setdefault("baselined", []))
    fresh, alerts, report = [], 0, []
    for feed in cfg["feeds"]:
        name = feed.get("name") or feed.get("url") or "feed"
        try:
            items = get_items(feed)
        except Exception as e:
            print("  %s: could not fetch (%s)" % (name, e))
            report.append({"name": name, "error": str(e)[:160]})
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
            n, reasons, skills, emails, phones, mkt, loc = score(it, cfg)
            if loc == "seller" or (cfg.get("us_only") and loc == "foreign"):
                skipped += 1
                continue
            can_alert = not first_time and (loc == "us" or not cfg.get("us_only")
                                            or cfg.get("alert_unknown_location"))
            lead = {"id": lid, "source": name, "title": it["title"][:200], "text": it["text"][:1500],
                    "link": it["link"], "published": it["published"], "found": int(time.time()),
                    "score": n, "reasons": reasons, "emails": emails[:3],
                    "phones": phones[:3], "location": loc,
                    "draft": draft(it, skills, mkt, cfg), "alert": can_alert}
            known.add(lid); fresh.append(lead); added += 1
        print("  %s: %d posts in feed, %d new" % (name, len(items), added))
        report.append({"name": name, "posts": len(items), "new": added})
        if first_time:
            baselined.add(name)
    if skipped:
        print("  skipped %d adverts or non-US posts" % skipped)
    for lead in sorted(fresh, key=lambda l: -l["score"]):
        if lead.pop("alert") and lead["score"] >= cfg["alert_min_score"] and alerts < MAX_ALERTS_PER_RUN:
            contact = ", ".join(lead["phones"] + lead["emails"]) or "none in post, reply on the post"
            body = ("New lead, score %d/10 (%s)\nContact: %s\nSource: %s\nPost: %s\n\n%s\n\n%s\n\n--- Draft reply ---\n%s\n\n"
                    "Open %s to review and send."
                    % (lead["score"], "; ".join(lead["reasons"]), contact, lead["source"], lead["link"],
                       lead["title"], lead["text"][:600], lead["draft"], cfg["app_url"]))
            if alert(mailcfg, "New lead (%d/10): %s" % (lead["score"], lead["title"][:70]), body):
                alerts += 1
    if fresh or leads != before:
        write_json(LEADS_PATH, (fresh + leads)[:MAX_LEADS_KEPT])
    state["baselined"] = sorted(baselined)
    state["last_run"] = {"at": int(time.time()), "feeds": report}
    return len(fresh), alerts


def check_replies(mailcfg, state, app_url):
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
                     "Open %s, read it in the Inbox and take over from here."
                     % (m["from"], m["subject"], m["date"], app_url)):
                count += 1
    except Exception as e:
        print("  reply check failed: %s" % e)
    state["reply_uids"] = sorted(seen)[-500:]
    return count


def run_once():
    cfg, mailcfg = load_config(), mailapp.load_cfg()
    state = read_json(STATE_PATH, {})
    print(time.strftime("%Y-%m-%d %H:%M:%S"), "checking %d feeds" % len(cfg["feeds"]))
    if not cfg["feeds"]:
        print("  No feeds yet. Create Google Alerts (google.com/alerts, Region: United States,\n"
              "  How often: As-it-happens, Deliver to: RSS feed) for searches like these, then\n"
              "  add each feed URL to \"feeds\" in leadwatch.json:")
        for q in ALERT_QUERIES:
            print("    " + q)
    new, alerts = check_feeds(cfg, mailcfg, state)
    replies = check_replies(mailcfg, state, cfg["app_url"])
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
