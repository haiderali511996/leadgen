#!/usr/bin/env python3
"""
Business finder: local US businesses that have no website, or have one with SEO and marketing problems.

Where the list comes from: OpenStreetMap, the free public map (through its Nominatim and Overpass
services). It is NOT Google's own business list, which Google does not allow programs to copy.
So "no website listed" means the map has no website for the business. Each result has a
"Check on Google" link so you can confirm on the real Google Business Profile before you pitch.

For a business that does list a website, the finder opens the home page once and checks the basics
that cost a local business customers. Standard library only.
"""
import concurrent.futures
import hashlib
import html
import ipaddress
import json
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("LEADWATCH_DIR", HERE)
PROSPECTS_PATH = os.path.join(DATA, "prospects.json")
NOMINATIM = os.environ.get("BIZ_NOMINATIM_URL", "https://nominatim.openstreetmap.org/search")
OVERPASS = os.environ.get("BIZ_OVERPASS_URL", "https://overpass-api.de/api/interpreter")
UA = "leadgen-bizfinder/1.0 (local business research tool)"
MAX_RESULTS = 40
MAX_AUDITS = 15

# What to search for -> OpenStreetMap tags
CATEGORIES = {
    "dentist": ("Dentists", ["amenity=dentist"]),
    "doctor": ("Doctors and clinics", ["amenity=doctors", "amenity=clinic"]),
    "vet": ("Veterinarians", ["amenity=veterinary"]),
    "restaurant": ("Restaurants", ["amenity=restaurant"]),
    "cafe": ("Cafes and coffee shops", ["amenity=cafe"]),
    "bakery": ("Bakeries", ["shop=bakery"]),
    "salon": ("Hair salons and barbers", ["shop=hairdresser"]),
    "beauty": ("Beauty and nail salons", ["shop=beauty"]),
    "gym": ("Gyms and fitness", ["leisure=fitness_centre"]),
    "auto": ("Auto repair", ["shop=car_repair"]),
    "plumber": ("Plumbers", ["craft=plumber"]),
    "electrician": ("Electricians", ["craft=electrician"]),
    "hvac": ("Heating and air conditioning", ["craft=hvac"]),
    "roofer": ("Roofers", ["craft=roofer"]),
    "builder": ("Builders and contractors", ["craft=builder", "craft=carpenter", "office=construction_company"]),
    "lawyer": ("Lawyers", ["office=lawyer"]),
    "accountant": ("Accountants", ["office=accountant", "office=tax_advisor"]),
    "realestate": ("Real estate agents", ["office=estate_agent"]),
    "insurance": ("Insurance agents", ["office=insurance"]),
    "florist": ("Florists", ["shop=florist"]),
    "laundry": ("Laundry and dry cleaning", ["shop=laundry", "shop=dry_cleaning"]),
    "clothes": ("Clothing shops", ["shop=clothes"]),
}


def _read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)


def _get(url, data=None, timeout=40, limit=4_000_000):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(limit)


# ---------- finding businesses ----------

def find_area(place):
    """Turn "Austin, TX" into a bounding box (south, west, north, east) and a display name."""
    place = re.sub(r"\s+", " ", str(place or "")).strip()
    if not re.fullmatch(r"[A-Za-z0-9 .,'-]{2,80}", place):
        raise ValueError("Type a US city and state, for example: Austin, TX")
    q = urllib.parse.urlencode({"q": place, "format": "jsonv2", "limit": 1, "countrycodes": "us"})
    hits = json.loads(_get(NOMINATIM + "?" + q, timeout=20))
    if not hits:
        raise ValueError("Could not find \"%s\" in the United States. Try \"City, ST\"." % place)
    s, n, w, e = (float(x) for x in hits[0]["boundingbox"])
    if (n - s) * (e - w) > 1.2:
        raise ValueError("That area is too large. Search one city or town at a time, for example: Austin, TX")
    return (s, w, n, e), hits[0].get("display_name", place)


def find_businesses(bbox, category):
    if category not in CATEGORIES:
        raise ValueError("Unknown business type")
    box = "(%.5f,%.5f,%.5f,%.5f)" % bbox
    parts = "".join('nwr["%s"="%s"]["name"]%s;' % (*t.split("="), box) for t in CATEGORIES[category][1])
    query = "[out:json][timeout:30];(%s);out center tags 400;" % parts
    data = json.loads(_get(OVERPASS, data=urllib.parse.urlencode({"data": query}).encode(), timeout=45))
    out = []
    for el in data.get("elements", []):
        t = el.get("tags") or {}
        name = (t.get("name") or "").strip()
        phone = (t.get("phone") or t.get("contact:phone") or "").split(";")[0].strip()
        email = (t.get("email") or t.get("contact:email") or "").split(";")[0].strip()
        site = (t.get("website") or t.get("contact:website") or t.get("url") or "").split(";")[0].strip()
        if not name or not (phone or email or site):
            continue                                   # nothing to contact them with
        if site and not re.match(r"https?://", site, re.I):
            site = "http://" + site
        digits = re.sub(r"\D", "", phone)
        if len(digits) == 10:
            digits = "1" + digits
        street = " ".join(x for x in (t.get("addr:housenumber"), t.get("addr:street")) if x)
        address = ", ".join(x for x in (street, t.get("addr:city"), t.get("addr:state")) if x)
        out.append({"id": hashlib.sha1(("%s/%s" % (el.get("type"), el.get("id"))).encode()).hexdigest()[:16],
                    "name": name[:120], "phone": ("+" + digits) if 10 < len(digits) <= 13 else "",
                    "email": email if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) else "",
                    "website": site[:300], "address": address[:160],
                    "facebook": (t.get("contact:facebook") or t.get("facebook") or "")[:200]})
    return out


# ---------- checking a website ----------

def _public_host(host):
    """True only for hosts that resolve to public internet addresses (never the server's own network)."""
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_multicast:
            return False
    return bool(infos)


def _safe_url(url):
    p = urllib.parse.urlparse(url)
    return (p.scheme in ("http", "https") and p.hostname and p.port in (None, 80, 443)
            and not p.username and _public_host(p.hostname))


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _safe_url(newurl):
            raise urllib.error.URLError("redirect to a blocked address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


# (key, short label, what it costs the business, how I would fix it)
ISSUE_TEXT = {
    "down": ("Website did not open when checked", "anyone who clicks through from Google and gets an error calls a competitor",
             "get the site back online, or replace it with a fast one-page site"),
    "nohttps": ("No secure connection (https)", "browsers show a \"Not secure\" warning and Google ranks the site lower",
                "install a free security certificate and redirect every page to https"),
    "notitle": ("Page title missing or too short", "Google has little to show in results, so fewer people click",
                "write a title with the service and the city in it"),
    "nodesc": ("No description for Google", "Google picks random text for the search result, so fewer people click",
               "add a two-line description that says what you do, where, and why to call"),
    "noh1": ("No main heading", "Google cannot tell what the page is about",
             "add one clear heading with the main service and the area served"),
    "nomobile": ("Not set up for phones", "most local searches are on a phone, and the page is hard to read there",
                 "make the layout fit phone screens"),
    "slow": ("Slow to load", "people leave before the page shows, and Google ranks slow pages lower",
             "compress images and remove heavy scripts so it opens in under two seconds"),
    "noschema": ("No business details for Google", "Google cannot match the site to your map listing, hours and reviews",
                 "add the business name, address, phone and hours in the format Google reads"),
    "nophone": ("No tap-to-call number", "phone visitors cannot call with one tap, so some never call",
                "put a tap-to-call button at the top of every page"),
    "notrack": ("No visitor tracking", "you cannot see which marketing brings calls, so money gets spent blind",
                "add free Google Analytics and call tracking"),
    "noalt": ("Images have no descriptions", "Google cannot read the images, and the site misses image searches",
              "describe each image in a few words"),
    "old": ("Looks out of date", "an old copyright year makes visitors wonder if the business is still open",
            "refresh the content and the year, and add recent work or reviews"),
    "thin": ("Very little text", "Google has almost nothing to rank the page for",
             "add a short section for each service and each area served"),
}


def audit(url):
    """Open the home page once. Returns a list of issue keys, or None when the site could not be
    checked fairly (it refuses automated visits, or the address is not a public one)."""
    if not _safe_url(url):
        return None
    opener = urllib.request.build_opener(_Redirects)
    started = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; " + UA + ")"})
        with opener.open(req, timeout=10) as r:
            final, raw = r.geturl(), r.read(600_000)
    except urllib.error.HTTPError as e:
        return ["down"] if e.code in (404, 410) or e.code >= 500 and e.code != 503 else None
    except Exception as e:
        return None if "blocked address" in str(e) else ["down"]
    took = time.time() - started
    page = raw.decode("utf-8", "replace")
    low = page.lower()
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"(?is)<(script|style).*?</\1>|<[^>]+>", " ", page)))
    issues = []
    if not final.lower().startswith("https://"):
        issues.append("nohttps")
    title = re.search(r"(?is)<title[^>]*>(.*?)</title>", page)
    if not title or len(title.group(1).strip()) < 15:
        issues.append("notitle")
    if not re.search(r'(?is)<meta[^>]+name=["\']description["\'][^>]+content=["\'][^"\']{20,}', page) and \
       not re.search(r'(?is)<meta[^>]+content=["\'][^"\']{20,}["\'][^>]+name=["\']description["\']', page):
        issues.append("nodesc")
    if "<h1" not in low:
        issues.append("noh1")
    if 'name="viewport"' not in low and "name='viewport'" not in low:
        issues.append("nomobile")
    if took > 3.5:
        issues.append("slow")
    if "schema.org" not in low:
        issues.append("noschema")
    if "href=\"tel:" not in low and "href='tel:" not in low:
        issues.append("nophone")
    if not re.search(r"googletagmanager|google-analytics|gtag\(|fbq\(|plausible|matomo", low):
        issues.append("notrack")
    imgs = re.findall(r"(?is)<img\b[^>]*>", page)
    if len(imgs) >= 4 and sum(1 for i in imgs if not re.search(r'alt=["\'][^"\']+', i)) > len(imgs) / 2:
        issues.append("noalt")
    years = [int(y) for y in re.findall(r"(?:©|&copy;|copyright)\D{0,12}(20\d\d)", low)]
    if years and max(years) <= time.localtime().tm_year - 3:
        issues.append("old")
    if len(text) < 600:
        issues.append("thin")
    return issues


# ---------- writing the pitch ----------

def _sign(cfg):
    out = [cfg.get("your_name") or "{your name}"]
    if cfg.get("company_name"):
        out.append(cfg["company_name"])
    if cfg.get("website"):
        out.append(cfg["website"])
    return out


def pitch(b, cfg, kind_label):
    """Message and a very short call script, written around what was found for this business."""
    name, me = b["name"], (cfg.get("your_name") or "{your name}")
    company = cfg.get("company_name") or "my studio"
    what = kind_label.lower().rstrip("s") if kind_label else "business"
    if not b["website"]:
        msg = ["Hi, I was looking for a %s%s and found %s on the map, but I could not find a website for you."
               % (what, (" in " + b["city"]) if b.get("city") else "", name), "",
               "That matters because people who search on Google usually pick from the businesses they can check "
               "first: services, prices, photos, reviews. Without a site those calls go to whoever has one.", "",
               "I build simple, fast sites for local businesses: one clear page with your services, a tap-to-call "
               "button, your reviews, and the details Google needs to show you for searches in your area.", "",
               "Would it help if I sent you a free sample of how a page for %s could look? No cost and no commitment." % name]
        call = ["Hi, is this the owner of %s?" % name,
                "My name is %s, I'm a web developer. I'll take 20 seconds." % me,
                "I searched for you on Google and could not find a website.",
                "People who can't find one usually call the next business.",
                "I can send you a free sample page for %s. What's the best email or WhatsApp number to send it to?" % name]
    else:
        top = [ISSUE_TEXT[i] for i in b["issues"][:3]]
        msg = ["Hi, I took a look at the %s website and noticed %s that %s probably costing you calls:"
               % (name, "one thing" if len(top) == 1 else "a few things", "is" if len(top) == 1 else "are"), ""]
        for n, (label, cost, fix) in enumerate(top, 1):
            msg.append("%d. %s: %s. Fix: %s." % (n, label, cost, fix))
        msg += ["", "None of this is hard to fix. I'm a senior software engineer at %s and I also do SEO for local "
                "businesses, so I can handle both the site and how it shows on Google." % company, "",
                "Would you like me to send a short free note with exactly what I'd change first?"]
        first = top[0]
        call = ["Hi, is this the owner of %s?" % name,
                "My name is %s, I'm a web developer. I'll take 20 seconds." % me,
                ("I tried to open your website and it did not load." if b["issues"][0] == "down"
                 else "I looked at your website and found a problem: %s." % first[0].lower()),
                "It means %s." % first[1],
                "I can email you a free note with the fix. What's the best email to send it to?"]
    if cfg.get("booking_link"):
        msg += ["", "If a quick call is easier, pick a time here: %s" % cfg["booking_link"]]
    return "\n".join(msg + [""] + _sign(cfg)), call


# ---------- the search the app calls ----------

def search(place, category, cfg):
    bbox, where = find_area(place)
    found = find_businesses(bbox, category)
    city = where.split(",")[0].strip()
    without = [b for b in found if not b["website"] and (b["phone"] or b["email"])]
    with_site = [b for b in found if b["website"]]
    picked = without[:MAX_RESULTS - min(len(with_site), MAX_AUDITS)] + with_site[:MAX_AUDITS]
    to_audit = [b for b in picked if b["website"]]
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for b, issues in zip(to_audit, pool.map(lambda x: audit(x["website"]), to_audit)):
            b["issues"] = issues
    old = {p["id"]: p for p in _read(PROSPECTS_PATH, [])}
    results = []
    for b in picked:
        if b["website"] and not b.get("issues"):
            continue                 # site passed every check, or could not be checked: nothing honest to pitch
        b.setdefault("issues", [])
        b["city"], b["category"] = city, category
        b["kind"] = "nosite" if not b["website"] else "issues"
        b["issue_labels"] = [ISSUE_TEXT[i][0] for i in b["issues"]]
        b["message"], b["call"] = pitch(b, cfg, CATEGORIES[category][0])
        b["status"] = old.get(b["id"], {}).get("status", "new")
        b["found"] = int(time.time())
        results.append(b)
    keep = [p for p in old.values() if p["id"] not in {b["id"] for b in results}]
    _write(PROSPECTS_PATH, (results + keep)[:600])
    return {"place": where, "total_on_map": len(found), "checked_sites": len(to_audit),
            "no_website": sum(1 for b in results if b["kind"] == "nosite"),
            "with_issues": sum(1 for b in results if b["kind"] == "issues")}


def list_prospects():
    rows = [p for p in _read(PROSPECTS_PATH, []) if p.get("status", "new") == "new"]
    rows.sort(key=lambda p: (p["kind"] != "nosite", -len(p.get("issues", []))))
    return rows


def set_status(pid, value):
    if value not in ("new", "done", "skipped"):
        raise ValueError("Bad status")
    rows = _read(PROSPECTS_PATH, [])
    for p in rows:
        if p["id"] == pid:
            p["status"] = value
    _write(PROSPECTS_PATH, rows)
    return {"ok": True}


def categories():
    return [{"key": k, "label": v[0]} for k, v in CATEGORIES.items()]
