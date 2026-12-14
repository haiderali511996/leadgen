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
    "website": "",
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
    "feeds": [],
    "auto_email_leads": False,      # email the draft to new leads whose post gives an email address
    "auto_email_businesses": False, # email the pitch to businesses from the Find businesses page
    "auto_daily_cap": 15,           # most automatic emails in one day
    "auto_min_score": 8,
    "postal_address": "",           # shown under every automatic email (US law requires it)
    "sources": []          # names from SOURCES below, switched on in the app's Lead watcher page
}

# Free public feeds the watcher can read without an account. "every" is the shortest gap, in
# seconds, between two reads of the same source, so the sites are not asked more often than is polite.
_REDDIT_ASK = ('"looking for a developer" OR "need a website" OR "need a developer" OR "recommend a web developer" '
               'OR "hire a developer" OR "looking for an SEO" OR "need help with SEO" OR "looking for a marketing agency"')
SOURCES = {
    "reddit_hiring": {"label": "Reddit: [Hiring] posts (r/forhire, r/jobbit, r/freelance_forhire)", "every": 1800, "feeds": [
        {"name": "Reddit hiring posts", "must_contain": ["[hiring]"],
         "url": "https://www.reddit.com/r/forhire+jobbit+freelance_forhire/new.rss?limit=100"}]},
    "reddit_owners": {"label": "Reddit: business owners asking for a developer or marketer", "every": 1800, "feeds": [
        {"name": "Reddit business owners", "url": "https://www.reddit.com/r/smallbusiness+Entrepreneur+startups+ecommerce+"
         "shopify+Wordpress+SaaS/search.rss?restrict_sr=1&sort=new&limit=50&q=" + urllib.parse.quote(_REDDIT_ASK)}]},
    "hn": {"label": "Hacker News: people seeking a freelancer", "every": 1800, "feeds": [
        {"name": "Hacker News", "type": "hn", "query": "SEEKING FREELANCER"}]},
    "wwr": {"label": "We Work Remotely: programming and marketing jobs", "every": 3600, "feeds": [
        {"name": "We Work Remotely programming", "jobboard": True, "url": "https://weworkremotely.com/categories/remote-programming-jobs.rss"},
        {"name": "We Work Remotely full-stack", "jobboard": True, "url": "https://weworkremotely.com/categories/remote-full-stack-programming-jobs.rss"},
        {"name": "We Work Remotely marketing", "jobboard": True, "url": "https://weworkremotely.com/categories/remote-sales-and-marketing-jobs.rss"}]},
    "remoteok": {"label": "Remote OK: remote developer and marketing jobs", "every": 3600, "feeds": [
        {"name": "Remote OK", "jobboard": True, "type": "remoteok"}]},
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
    req = urllib.request.Request(url, headers={"User-Agent": "web:leadwatch-feed-reader:v1.1 (personal feed reader, one request per feed)"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read(12_000_000)       # some job-board feeds are several MB


def clean(text):
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text or "")
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return _fix_text(re.sub(r"\s+", " ", html.unescape(text)).strip())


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


def parse_remoteok(data):
    items = []
    for j in json.loads(data):
        if not isinstance(j, dict) or not j.get("position"):
            continue                                  # first entry is the site's legal notice
        items.append({
            "title": "%s: %s" % (j.get("company", ""), j.get("position", "")),
            "text": clean("Location: %s. Tags: %s. %s" % (j.get("location") or "Remote", ", ".join(j.get("tags") or []),
                                                          j.get("description", "")))[:1500],
            "link": j.get("url") or "https://remoteok.com/remote-jobs/%s" % j.get("id"),
            "key": "remoteok-%s" % j.get("id"), "published": j.get("date", "")})
    return items


def all_feeds(cfg):
    """The user's own feeds plus the built-in sources they switched on."""
    feeds = list(cfg.get("feeds") or [])
    for key in cfg.get("sources") or []:
        for f in SOURCES.get(key, {}).get("feeds", []):
            feeds.append(dict(f, every=SOURCES[key]["every"]))
    return feeds


def get_items(feed):
    if feed.get("type") == "remoteok":
        return parse_remoteok(fetch("https://remoteok.com/api"))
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


JOB_ROLE_RE = re.compile(r"\b(developer|engineer|programmer|full[- ]?stack|front[- ]?end|back[- ]?end|web ?master|wordpress|shopify|"
                         r"python|django|react|next\.?js|node|php|laravel|javascript|typescript|ai|llm|ml|seo|sem|ppc|"
                         r"digital marketing|marketing specialist|growth marketer|content marketer|web designer)\b", re.I)
JOB_CONTRACT_RE = re.compile(r"\b(contract|contractor|freelance|freelancer|part[- ]time|hourly|per hour|/hr|project[- ]based|"
                             r"short[- ]term|temporary|consultant|1099|c2c|corp[- ]to[- ]corp)\b", re.I)
JOB_MANAGER_RE = re.compile(r"\b(manager|director|head of|vp|vice president|chief|lead recruiter|account executive|sales|"
                            r"recruiter|customer success|support|analyst|designer(?! /)|product marketing)\b", re.I)


def score_job(item, skills, mkt, loc):
    """Job-board listings are mostly employee roles, so they score below real client requests
    unless the listing is for contract or freelance work in a role you actually do."""
    title, blob = item["title"], (item["title"] + " " + item["text"]).lower()
    reasons, n = ["job listing"], 4
    if loc == "us":
        n += 1; reasons.append("US")
    if JOB_ROLE_RE.search(title):
        n += 1; reasons.append("role fits your work")
    else:
        n -= 1; reasons.append("role is outside your work")
    if JOB_MANAGER_RE.search(title):
        n -= 1; reasons.append("staff or management role")
    if JOB_CONTRACT_RE.search(blob):
        n += 2; reasons.append("contract or freelance")
    else:
        reasons.append("looks like an employee role")
    if skills:
        n += 1; reasons.append("matches: " + ", ".join(skills[:4]))
    elif mkt:
        reasons.append("marketing: " + ", ".join(mkt[:3]))
    return max(1, min(8, n)), reasons


def _fix_text(text):
    """Repair text that was saved in the wrong encoding (shows up as "â€™" instead of an apostrophe)."""
    if "â€" in text or "Ã" in text:
        try:
            return text.encode("cp1252").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return (text.replace("â€™", "'").replace("â€œ", '"').replace("â€\x9d", '"').replace("â€“", "-")
                    .replace("â€”", "-").replace("â€¦", "...").replace("â€", '"'))
    return text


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
    if item.get("jobboard"):
        n, reasons = score_job(item, skills, mkt, loc)
        return n, reasons, skills, emails, phones, mkt, loc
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
        it = {"title": lead["title"], "text": lead["text"], "jobboard": bool(lead.get("jobboard"))}
        n, reasons, skills, emails, phones, mkt, loc = score(it, cfg)
        if loc == "seller" or (cfg.get("us_only") and loc == "foreign") or (it["jobboard"] and n < 5):
            continue
        lead = dict(lead, title=_fix_text(lead["title"]), text=_fix_text(lead["text"]))
        kept.append(dict(lead, score=n, reasons=reasons, emails=emails[:3], phones=phones[:3],
                         draft=draft(it, skills, mkt, cfg), reply=reply_draft(it, cfg)))
    return kept


# What the post is asking for -> (label, what I would do, question for the email, short line for a public reply)
NEEDS = [
    ("store", r"\b(shopify|woocommerce|e-?commerce|online store|online shop|etsy|sell(ing)? online)\b",
     "your online store",
     "With stores the money is usually lost in three places: slow product pages, a checkout with too many steps, and no follow-up for abandoned carts. I'd check those first before changing anything else.",
     "Is the store already live, and is the main goal more visitors or more of the current visitors buying?",
     "I'd start with product-page speed, the checkout steps and abandoned-cart follow-up."),
    ("app", r"\b(mobile app|ios app|android app|iphone app|app developer|react native|flutter|build an app|an app for)\b",
     "the app",
     "Before any code I'd write down the three or four screens a user really needs for a first version. That keeps the first release small, cheaper, and in people's hands sooner.",
     "Is this for iPhone, Android or both, and do you already have designs or just the idea?",
     "I'd begin by cutting it down to the few screens a first version really needs."),
    ("ai", r"\b(chatbot|chat bot|ai agent|ai assistant|\bai\b|llm|chatgpt|openai|gpt|automation|automate|zapier|workflow)\b",
     "the AI and automation work",
     "The automations that pay off are the ones that take over a task someone repeats every day: answering the same questions, copying data between systems, or sorting incoming requests. I'd pick the one task that eats the most hours and automate that first.",
     "Which task is taking the most time right now, and which tools does it touch (email, CRM, spreadsheets)?",
     "I'd find the one repeated task that costs the most hours and automate that first."),
    ("crm", r"\b(crm|custom software|web app|web application|dashboard|portal|saas|database|booking system|inventory|internal tool|api integration|integration)\b",
     "the custom system",
     "Custom systems go wrong when they try to do everything at once. I'd map how the work is done today, build the one part that saves the most time, and add the rest in short steps you can test each week.",
     "What are you using today (spreadsheets, another tool), and what is the one thing it can't do for you?",
     "I'd map how you work today and build the part that saves the most time first."),
    ("wordpress", r"\b(wordpress|elementor|wix|squarespace|webflow|divi)\b",
     "your website",
     "Most problems on these sites come from a heavy theme, too many plugins and missing basics for Google. I'd keep what works, fix speed and mobile layout, and make the contact or booking step obvious.",
     "Is this a new site or fixing an existing one? If it exists, could you share the link?",
     "I'd keep what works and fix speed, mobile layout and the contact step."),
    ("fix", r"\b(bug|broken|not working|fix (my|our|the)|error|hacked|malware|slow (site|website)|site is down|maintenance|update (my|our) (site|website))\b",
     "the website problem",
     "I'd look at the problem first and tell you what is causing it before quoting anything, so you know whether it's a quick fix or something bigger.",
     "Could you send the link and say what happens when it goes wrong?",
     "I'd look at what is causing it first and tell you before quoting."),
    ("website", r"\b(website|web site|web ?dev|web ?design|landing page|web developer|web designer|redesign|\bsite\b)\b",
     "your website",
     "A good small-business site does one job: turn a visitor into a call, booking or order. I'd build it around that one action, make it fast on phones, and set it up so Google can find it for your area.",
     "Is this a brand-new site or a rebuild of an existing one, and what should a visitor do on it (call, book, buy)?",
     "I'd build it around one action (call, book or buy), fast on phones and easy for Google to find."),
    ("seo", r"\b(seo|search engine|google ranking|rank(ing)? (on|in) google|google business|google maps|local search|organic traffic)\b",
     "SEO",
     "For local businesses the fastest wins are usually the Google Business Profile, reviews, and a proper page for each service and area, well before any link building. I'd check where you rank today for the searches that bring paying customers.",
     "Which service and which area matter most to you? I'll check where you show up for those now.",
     "I'd start with your Google Business Profile, reviews and a page per service and area."),
    ("ads", r"\b(google ads|facebook ads|meta ads|instagram ads|ppc|paid ads|ad campaign|advertising|run(ning)? ads)\b",
     "your ads",
     "Ads usually lose money in the targeting and on the page people land on, more than in the ad itself. I'd check what a lead costs you now, tighten who sees the ads, and send them to a page with one clear action.",
     "Are you running ads now? If so, roughly what do you spend a month and what does a lead cost you?",
     "I'd check what a lead costs you now, tighten the targeting and fix the landing page."),
    ("leads", r"\b(lead gen|lead generation|more leads|more customers|more clients|more calls|more bookings|more sales|grow (my|our) (business|sales))\b",
     "getting more leads",
     "Before spending on anything new I'd find where leads are being lost today: people who search and don't find you, visitors who don't call, and enquiries nobody follows up. Fixing the biggest leak is usually cheaper than buying more traffic.",
     "Where do most of your customers come from today, and how many enquiries do you get in a normal week?",
     "I'd first find where leads are being lost today, since fixing that is cheaper than buying traffic."),
    ("social", r"\b(social media|instagram|facebook page|tiktok|content creat|social posts|linkedin page)\b",
     "your social media",
     "Posting more rarely fixes it. What works is a small set of post types that show the work and the results, a steady schedule, and a clear way for people to contact you from the profile.",
     "Which platforms are you on now, and is the goal more followers or more enquiries?",
     "I'd set up a few post types that show your work, a steady schedule and a clear way to contact you."),
    ("email", r"\b(email marketing|newsletter|mailchimp|klaviyo|email campaign|email list)\b",
     "email marketing",
     "The best return usually comes from a few automatic emails (welcome, follow-up after an enquiry, win-back) more than from regular newsletters. I'd set those up first.",
     "How big is your list today, and which tool are you sending from?",
     "I'd set up the few automatic emails (welcome, follow-up, win-back) first."),
    ("marketing", r"\b(marketing|marketer|branding|promot)\w*",
     "your marketing",
     "I'd start by looking at how people find you now and where they drop off, then fix the weakest step first so you're not paying for traffic that doesn't convert.",
     "What result matters most to you right now: more calls, more bookings or more online sales?",
     "I'd look at how people find you now and fix the weakest step first."),
]
BUSINESS_RE = re.compile(
    r"\b(?:my|our)\s+((?:[a-z&'-]+\s){0,2}?(?:business|company|shop|store|office|practice|restaurant|bakery|salon|firm|"
    r"clinic|startup|start-up|nonprofit|non-profit|church|brand|studio|gym|boutique|cafe|agency|team|school|daycare))\b", re.I)
PLACE_RE = re.compile(r"\b(?:in|near|around|based in)\s+([A-Z][a-zA-Z.]+(?:\s[A-Z][a-zA-Z]+)?(?:,\s?(?:[A-Z]{2}\b|[A-Z][a-z]+))?)")
NOT_PLACES = {"need", "search", "the", "my", "our", "a", "an", "general", "addition", "house", "google", "facebook",
              "linkedin", "instagram", "python", "react", "wordpress", "shopify", "php", "january", "february",
              "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"}


def read_post(item):
    """Pull out what the writer needs, their business, place, budget and urgency."""
    raw = item["title"] + ". " + item["text"]
    raw = re.sub(r"\s[-|·]\s(Facebook|LinkedIn|Instagram|X|Twitter)\b.*$", "", item["title"]) + ". " + item["text"]
    low = raw.lower()
    needs = []
    for need in NEEDS:
        if re.search(need[1], low) and need[2] not in [n[2] for n in needs]:
            needs.append(need)
    biz = BUSINESS_RE.search(raw)
    place = next((p for p in PLACE_RE.findall(raw) if p.split()[0].lower().strip(",.") not in NOT_PLACES), "")
    budget = re.search(r"[$€£]\s?\d[\d,]*(?:\.\d+)?\s?k?(?:\s?(?:-|to)\s?[$€£]?\s?\d[\d,]*k?)?", raw)
    business = biz.group(1).lower() if biz else ""
    if needs and business in ("online store", "store", "team") and needs[0][0] == "store" or business == "team":
        business = ""
    return {"needs": needs[:2], "business": business, "place": place.rstrip(".,"),
            "budget": budget.group(0).strip() if budget else "",
            "urgent": bool(re.search(r"\b(asap|urgent|urgently|right away|immediately|this week|as soon as possible)\b", low))}


def _sign(cfg):
    out = [cfg.get("your_name") or "{your name}"]
    if cfg.get("company_name"):
        out.append(cfg["company_name"])
    if cfg.get("website"):
        out.append(cfg["website"])
    return out


def draft(item, skills, mkt, cfg):
    """Private message (WhatsApp or email) written around what this post asks for."""
    p = read_post(item)
    needs = p["needs"]
    what = " and ".join(n[2] for n in needs) if needs else "the work you described"
    if len(needs) == 2 and needs[0][2] == needs[1][2]:
        what = needs[0][2]
    whose = (" for your " + p["business"]) if p["business"] else ""
    where = (" in " + p["place"]) if p["place"] else ""
    role = re.sub(r"\s+", " ", item["title"]).strip()[:90]
    lines = (["Hi, I saw your opening \"%s\" and I'd like to be considered, as a contractor if that suits you." % role, ""]
             if item.get("jobboard") else
             ["Hi, I saw your post asking for help with %s%s%s." % (what, whose, where), ""])
    if needs:
        lines += [needs[0][3], ""]
        if len(needs) == 2:
            lines += ["On %s: %s" % (needs[1][2], needs[1][5]), ""]
    else:
        lines += ["I'd rather understand the problem before suggesting anything, so I can tell you honestly "
                  "what it needs and what it doesn't.", ""]
    extra = []
    if p["budget"]:
        extra.append("Thanks for sharing the budget (%s), it helps me suggest something that fits it." % p["budget"])
    if p["urgent"]:
        extra.append("I can start this week.")
    if extra:
        lines += [" ".join(extra), ""]
    tech = ("python", "django", "fastapi", "flask", "javascript", "typescript", "react", "next.js", "node", "vue",
            "angular", "php", "laravel", "wordpress", "shopify", "woocommerce", "openai", "llm", "react native", "flutter")
    stack = ", ".join(s if s in ("next.js",) else s.title().replace("Php", "PHP").replace("Llm", "LLM").replace("Openai", "OpenAI")
                      for s in skills if s in tech)
    stack = ", ".join(stack.split(", ")[:3])
    mkt_first = bool(needs) and needs[0][0] in ("seo", "ads", "leads", "social", "email", "marketing")
    lines += ["I'm a senior software engineer at %s%s. %s I'll reply with what I'd do first and a clear estimate."
              % (cfg.get("company_name") or "my own studio",
                 ", and I also run SEO and marketing for small businesses" if mkt_first
                 else (" and work with " + stack + " every day") if stack else "",
                 needs[0][4] if needs else "Could you tell me a bit more about what you need and by when?")]
    if cfg.get("booking_link"):
        lines += ["", "If a quick call is easier, pick a time here: %s" % cfg["booking_link"]]
    return "\n".join(lines + [""] + _sign(cfg))


def reply_draft(item, cfg):
    """Short public comment to post under the post itself when it gives no phone or email."""
    if item.get("jobboard"):
        return ""                # job listings are answered on the listing itself, not in a comment
    p = read_post(item)
    needs = p["needs"]
    what = " and ".join(dict.fromkeys(n[2] for n in needs)) if needs else "this"
    whose = (" for your " + p["business"]) if p["business"] else ""
    out = "Hi, I can help with %s%s. " % (what, whose)
    out += (needs[0][5] if needs else "I'd want to understand the problem first so I can tell you honestly what it needs.")
    out += " " + (needs[0][4].split("?")[0] + "?" if needs else "What are you trying to get done, and by when?")
    out += " Happy to send details by message. %s" % ", ".join(_sign(cfg))
    return out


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
    last = state.setdefault("last_fetch", {})
    for feed in all_feeds(cfg):
        name = feed.get("name") or feed.get("url") or "feed"
        if feed.get("every") and time.time() - last.get(name, 0) < feed["every"] - 30:
            prev = next((f for f in (state.get("last_run") or {}).get("feeds", []) if f.get("name") == name), None)
            report.append(dict(prev or {"name": name, "posts": 0, "new": 0}, waiting=True))
            continue
        last[name] = int(time.time())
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
            it["jobboard"] = bool(feed.get("jobboard"))
            n, reasons, skills, emails, phones, mkt, loc = score(it, cfg)
            if loc == "seller" or (cfg.get("us_only") and loc == "foreign") or (it["jobboard"] and n < 5):
                skipped += 1
                continue
            can_alert = not first_time and (loc == "us" or not cfg.get("us_only")
                                            or cfg.get("alert_unknown_location"))
            lead = {"id": lid, "source": name, "title": it["title"][:200], "text": it["text"][:1500],
                    "link": it["link"], "published": it["published"], "found": int(time.time()),
                    "score": n, "reasons": reasons, "emails": emails[:3],
                    "phones": phones[:3], "location": loc,
                    "draft": draft(it, skills, mkt, cfg), "reply": reply_draft(it, cfg), "alert": can_alert,
                    "jobboard": it["jobboard"]}
            known.add(lid); fresh.append(lead); added += 1
        print("  %s: %d posts in feed, %d new" % (name, len(items), added))
        report.append({"name": name, "posts": len(items), "new": added})
        if first_time:
            baselined.add(name)
    if skipped:
        print("  skipped %d adverts, non-US posts or unrelated jobs" % skipped)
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


LEAD_STATUS_PATH = os.path.join(DATA, "lead_status.json")
PROSPECTS_PATH = os.path.join(DATA, "prospects.json")
AUTO_MAX_AGE = 3 * 86400       # never auto-email about a post or search result older than this
AUTO_PER_RUN = 3               # spread the day's emails out instead of sending them in one burst


def auto_send(cfg, mailcfg, state):
    """Send the drafted email, once, to new leads and businesses that published an email address.
    Each address gets one email ever; there are no automatic follow-ups."""
    if not (cfg.get("auto_email_leads") or cfg.get("auto_email_businesses")):
        return 0
    why = ("email account is not set up" if not mailapp.public_cfg(mailcfg)["configured"] else
           "your name is missing in Lead watcher" if not cfg.get("your_name") else
           "postal address is missing in Lead watcher" if not cfg.get("postal_address") else "")
    auto = state.setdefault("auto", {"day": "", "count": 0, "log": []})
    auto["blocked"] = why
    if why:
        print("  automatic email is on but not sending: %s" % why)
        return 0
    today = time.strftime("%Y-%m-%d")
    if auto.get("day") != today:
        auto["day"], auto["count"] = today, 0
    cap = max(1, min(50, int(cfg.get("auto_daily_cap") or 15)))
    already = {a.lower() for a in read_json(SENT_LOG, [])}
    footer = ("\n\n--\n%s\n%s\nThis is a one-time message. If you'd rather not hear from me, reply \"stop\" "
              "and I won't write again." % (cfg.get("company_name") or cfg["your_name"], cfg["postal_address"]))
    queue, now = [], time.time()
    if cfg.get("auto_email_leads"):
        status = read_json(LEAD_STATUS_PATH, {})
        for lead in read_json(LEADS_PATH, []):
            ok_place = lead.get("location") == "us" or not cfg.get("us_only")
            if (lead.get("emails") and not lead.get("jobboard") and status.get(lead["id"], "new") == "new" and ok_place
                    and lead.get("score", 0) >= int(cfg.get("auto_min_score") or 8) and now - lead.get("found", 0) < AUTO_MAX_AGE):
                queue.append(("lead", lead["id"], lead["emails"][0], "Your post: " + lead["title"][:60], lead["draft"], lead["title"]))
    if cfg.get("auto_email_businesses"):
        for p in read_json(PROSPECTS_PATH, []):
            if p.get("email") and p.get("status", "new") == "new" and now - p.get("found", 0) < AUTO_MAX_AGE:
                subject = ("A website for " + p["name"]) if p.get("kind") == "nosite" else "Something I noticed on the %s website" % p["name"]
                queue.append(("biz", p["id"], p["email"], subject, p["message"], p["name"]))
    sent = 0
    for kind, ident, to, subject, body, title in queue:
        if auto["count"] >= cap or sent >= AUTO_PER_RUN:
            break
        if to.lower() in already or "{" in body:
            continue
        try:
            mailapp.send_mail(mailcfg, to, subject, body.replace("{your name}", cfg["your_name"]) + footer)
        except Exception as e:
            print("  automatic email to %s failed: %s" % (to, e))
            auto["log"] = ([{"at": int(now), "to": to, "title": title[:80], "error": str(e)[:120]}] + auto["log"])[:60]
            break                      # a failing mail account fails for everyone; try again next run
        already.add(to.lower()); sent += 1; auto["count"] += 1
        auto["log"] = ([{"at": int(now), "to": to, "title": title[:80]}] + auto["log"])[:60]
        if kind == "lead":             # it is handled, so it leaves the New leads list
            status = read_json(LEAD_STATUS_PATH, {}); status[ident] = "done"; write_json(LEAD_STATUS_PATH, status)
        else:
            rows = read_json(PROSPECTS_PATH, [])
            for p in rows:
                if p["id"] == ident:
                    p["status"] = "done"
            write_json(PROSPECTS_PATH, rows)
        time.sleep(float(os.environ.get("AUTO_GAP_SECONDS", "20")))
    if sent:
        print("  automatic email: %d sent (%d of %d today)" % (sent, auto["count"], cap))
    return sent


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
    print(time.strftime("%Y-%m-%d %H:%M:%S"), "checking %d feeds" % len(all_feeds(cfg)))
    if not all_feeds(cfg):
        print("  No feeds yet. Create Google Alerts (google.com/alerts, Region: United States,\n"
              "  How often: As-it-happens, Deliver to: RSS feed) for searches like these, then\n"
              "  add each feed URL to \"feeds\" in leadwatch.json:")
        for q in ALERT_QUERIES:
            print("    " + q)
    new, alerts = check_feeds(cfg, mailcfg, state)
    try:
        auto_send(cfg, mailcfg, state)
    except Exception as e:
        print("  automatic email failed: %s" % e)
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
