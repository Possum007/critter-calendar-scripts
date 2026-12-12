#!/usr/bin/env python3
"""Critter Calendar watch v0.1.1 (Crash Test patch): recall and outbreak lookups. Prints one JSON object; never a traceback.
  watch.py edcc --states MD,PA [--counties "Baltimore County, MD|Cecil County, MD"] [--days 14] [--weekly] [--feed FILE]
  watch.py fda PRODUCTS.json [--weekly] [--html FILE]
  watch.py text PRODUCTS.json FILE [--source "FDA email: <subject>, <date>"]
PRODUCTS.json: [{"id": "P1", "brand": "Acme Pet", "product": "chicken kibble", "animal": "Rosie"}]  (brand is required)
Sources (verified 2026-09-26): EDCC alerts RSS https://equinediseasecc.org/feeds/alerts/50 (last 50 alerts);
FDA CVM "Recalls & Withdrawals" page https://www.fda.gov/animal-veterinary/safety-health/recalls-withdrawals (HTML
table of recent recalls; fda.gov may refuse automated requests: HTTP 401 = Couldn't check).
Wording is fixed here on purpose: never "no recalls" / "all clear". Nothing found = "nothing found in the sources I could
reach"; any failure = "Couldn't check". --weekly reports only items not reported before and saves state only after a
complete check; 3 failed weekly checks in a row for one source -> alert (sent once)."""
import sys, os, json, re, html, datetime as dt, urllib.request, urllib.error
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
HOME = os.environ.get("CC_HOME", "/workspace/critter-calendar")
STATE = os.path.join(HOME, "state")
EDCC_URL = os.environ.get("CC_EDCC_URL", "https://equinediseasecc.org/feeds/alerts/50")
EDCC_PAGE = "https://equinediseasecc.org/alerts"
EDCC_ALERT = "https://equinediseasecc.org/alerts?alertId="
def edcc_link(guid):
    """per-alert link, built only from an all-digits (ASCII) alert id; anything else gets no link"""
    return EDCC_ALERT + guid if re.fullmatch(r"[0-9]{1,9}", guid or "") else None
FDA_URL = os.environ.get("CC_FDA_URL", "https://www.fda.gov/animal-veterinary/safety-health/recalls-withdrawals")
UA = "CritterCalendar/0.1 (Grok Bot template; weekly personal check)"
NOT_ALL_CLEAR = "That isn't an all-clear."
STATES = {"AL": "alabama", "AK": "alaska", "AZ": "arizona", "AR": "arkansas", "CA": "california", "CO": "colorado",
          "CT": "connecticut", "DE": "delaware", "DC": "district of columbia", "FL": "florida", "GA": "georgia", "HI": "hawaii",
          "ID": "idaho", "IL": "illinois", "IN": "indiana", "IA": "iowa", "KS": "kansas", "KY": "kentucky", "LA": "louisiana",
          "ME": "maine", "MD": "maryland", "MA": "massachusetts", "MI": "michigan", "MN": "minnesota", "MS": "mississippi",
          "MO": "missouri", "MT": "montana", "NE": "nebraska", "NV": "nevada", "NH": "new hampshire", "NJ": "new jersey",
          "NM": "new mexico", "NY": "new york", "NC": "north carolina", "ND": "north dakota", "OH": "ohio", "OK": "oklahoma",
          "OR": "oregon", "PA": "pennsylvania", "RI": "rhode island", "SC": "south carolina", "SD": "south dakota",
          "TN": "tennessee", "TX": "texas", "UT": "utah", "VT": "vermont", "VA": "virginia", "WA": "washington",
          "WV": "west virginia", "WI": "wisconsin", "WY": "wyoming"}
class Bad(Exception): pass
def today(): return dt.date.fromisoformat(os.environ["CC_TODAY"]) if os.environ.get("CC_TODAY") else dt.date.today()
def load(name, default):
    try:
        with open(os.path.join(STATE, name)) as f: return json.load(f)
    except (OSError, ValueError): return default
def save(name, obj):
    os.makedirs(STATE, exist_ok=True)
    tmp = os.path.join(STATE, name + ".tmp")
    with open(tmp, "w") as f: json.dump(obj, f, indent=1)
    os.replace(tmp, os.path.join(STATE, name))
def fetch(url):
    """-> (bytes, None) or (None, reason)"""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
        with urllib.request.urlopen(req, timeout=25) as r: return r.read(), None
    except urllib.error.HTTPError as e:
        why = {401: "the site refused this computer's request", 403: "the site refused this computer's request",
               404: "the page wasn't found", 429: "the site asked me to slow down"}.get(e.code, "the site returned an error")
        return None, "%s (HTTP %d)" % (why, e.code)
    except Exception as e:
        return None, "the site couldn't be reached (%s)" % type(e).__name__
def health(source, ok, weekly):
    """consecutive weekly failures per source; alert exactly once, on the 3rd"""
    if not weekly: return None
    h = load("health.json", {})
    n = 0 if ok else h.get(source, 0) + 1
    h[source] = n; save("health.json", h)
    return n == 3
def norm(s):
    s = html.unescape(s or "").lower().replace("\u2019", "'").replace("\u2018", "'").replace("&", " and ")
    s = re.sub(r"[^a-z0-9']+", " ", s).replace("'", "")
    return " " + re.sub(r"\s+", " ", s).strip() + " "
def has_phrase(hay, phrase):
    p = norm(phrase).strip()
    return len(p) >= 2 and (" " + p + " ") in norm(hay)
def products_from(path):
    try:
        with open(path) as f: items = json.load(f)
    except (OSError, ValueError) as e: raise Bad("can't read products file: %s" % type(e).__name__)
    if not isinstance(items, list): raise Bad("products file must be a JSON list")
    out = [p for p in items if isinstance(p, dict) and (p.get("brand") or "").strip()]
    if not out: raise Bad("no product with a brand in the products file; ask the user for the brand on the bag or box")
    return out
def opt(a, name, flag=False):
    if name not in a: return a, (False if flag else None)
    i = a.index(name)
    if flag: return a[:i] + a[i + 1:], True
    if i + 1 >= len(a): raise Bad("%s needs a value" % name)
    return a[:i] + a[i + 2:], a[i + 1]
# ---------------- EDCC ----------------
def item_states(county, title):
    got = set()
    m = re.search(r",\s*([A-Z]{2})\s*$", county or "")
    if m: got.add(m[1])
    if not got:
        low = " %s %s " % ((county or "").lower(), (title or "").lower())
        for code, name in STATES.items():
            if re.search(r"[\s,]%s[\s,]" % re.escape(name), low) or re.search(r",\s*%s\b" % code, (county or "") + " " + (title or "")):
                got.add(code)
    return got
def edcc(a):
    a, st = opt(a, "--states"); a, co = opt(a, "--counties"); a, days = opt(a, "--days")
    a, weekly = opt(a, "--weekly", True); a, feed = opt(a, "--feed")
    if a: raise Bad("unexpected argument '%s'" % a[0])
    states = sorted({s.strip().upper() for s in (st or "").split(",") if s.strip()})
    bad = [s for s in states if s not in STATES]
    if not states or bad: raise Bad("--states needs 2-letter U.S. codes like MD,PA%s" % (" (not recognized: %s)" % ",".join(bad) if bad else ""))
    counties = [c.strip() for c in (co or "").split("|") if c.strip()]
    try: days = int(days or 14)
    except ValueError: raise Bad("--days needs a whole number from 1 to 60")
    if not 1 <= days <= 60: raise Bad("--days needs a whole number from 1 to 60")
    t = today(); start = t - dt.timedelta(days=days)
    base = {"source": "EDCC alerts feed", "url": EDCC_URL, "page": EDCC_PAGE, "checked": str(t), "states": states,
            "window": "%s to %s" % (start, t)}
    if feed:
        try:
            with open(feed, "rb") as f: raw, err = f.read(), None
        except OSError as e: raw, err = None, "couldn't read the saved feed (%s)" % type(e).__name__
    else: raw, err = fetch(EDCC_URL)
    items = None
    if raw is not None:
        try:
            root = ET.fromstring(raw)
            if root.tag != "rss" or root.find("channel") is None: err = "the feed came back in a format I can't read"
            else:
                items = root.findall("./channel/item")
                if not items: err = "the feed came back empty"
        except ET.ParseError: err = "the feed came back in a format I can't read"
    if err:
        al = health("edcc", False, weekly)
        r = dict(base, status="couldnt_check", reason=err, alerts=[],
                 message="Couldn't check EDCC: %s. I'll try again next week." % err)
        if al: r["alert"] = True; r["alert_message"] = "I haven't been able to reach EDCC's alerts feed for 3 weekly checks in a row. You can look at %s yourself." % EDCC_PAGE
        return r
    rows, oldest = [], None
    for it in items:
        g = lambda k: (it.findtext(k) or "").strip()
        ds = g("date")[:10]
        try: d = dt.date.fromisoformat(ds)
        except ValueError: d = None
        if d and (oldest is None or d < oldest): oldest = d
        sts = item_states(g("county"), g("title"))
        if not d or d < start or d > t + dt.timedelta(days=1): continue
        hit_state = bool(sts & set(states)); hit_county = any(c.lower() == g("county").lower() for c in counties)
        if not (hit_state or hit_county): continue
        rows.append({"id": g("guid"), "date": str(d), "disease": g("virus"), "location": g("county"), "status": g("quarantinestatus"),
                     "title_verbatim": g("title"), "details_verbatim": g("description"), "alert_page": EDCC_PAGE + " (search Alert ID " + g("guid") + ")",
                     "link_in_feed": g("link"), "link": edcc_link(g("guid")),
                     "line": "EDCC alert %s (%s, %s): \"%s\" %s" % (g("guid"), str(d), g("county"), g("title"), edcc_link(g("guid")) or "(no link: the alert id isn't a plain number; see " + EDCC_PAGE + ")"),
                     "in_your_county": hit_county})
    seen = load("edcc_reported.json", []) if weekly else []
    new = [r for r in rows if r["id"] not in seen]
    shown = new if weekly else rows
    for r in shown: r["new"] = r["id"] not in seen
    cov = None
    if oldest and oldest > start:
        cov = "The EDCC feed I read only goes back to %s, so alerts from %s to %s weren't checked." % (oldest, start, oldest - dt.timedelta(days=1))
    al = health("edcc", True, weekly)
    if weekly: save("edcc_reported.json", sorted(set(seen) | {r["id"] for r in rows}))
    where = ", ".join(states) + ((" and " + "; ".join(counties)) if counties else "")
    if shown:
        msg = "EDCC: %d alert(s) for %s since %s. Each one is quoted from EDCC with its link; follow your vet's advice.\n%s" % (len(shown), where, start, "\n".join(r["line"] for r in shown))
        status = "found"
    elif rows:
        msg = ("EDCC: nothing new for %s since my last report. The %d alert(s) I already sent you (Alert ID %s) are still in EDCC's feed "
               "for %s to %s, checked %s. %s Not every case is reported to EDCC." % (where, len(rows), ", ".join(r["id"] for r in rows), start, t, t, NOT_ALL_CLEAR))
        status = "nothing_new"
    else:
        msg = ("EDCC: nothing found in the sources I could reach for %s (EDCC alerts feed, alerts dated %s to %s, checked %s). "
               "%s Not every case is reported to EDCC." % (where, start, t, t, NOT_ALL_CLEAR))
        status = "nothing_found"
    r = dict(base, status=status, message=msg, alerts=shown, coverage_note=cov, already_reported=len(rows) - len(new) if weekly else None)
    return r
# ---------------- FDA ----------------
class FdaTable(HTMLParser):
    def __init__(self):
        super().__init__(); self.rows = []; self.row = None; self.cell = None; self.href = None; self.dt = None; self.in_table = False; self.head = []
        self.in_th = False
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table" and "datatable" in (a.get("id") or "") + " " + (a.get("class") or ""): self.in_table = True
        if not self.in_table: return
        if tag == "tr": self.row = []
        elif tag == "th": self.in_th = True; self.cell = []
        elif tag == "td": self.cell = []; self.href = None; self.dt = None
        elif tag == "a" and self.cell is not None and self.href is None: self.href = a.get("href")
        elif tag == "time" and self.cell is not None: self.dt = a.get("datetime")
    def handle_endtag(self, tag):
        if not self.in_table: return
        if tag == "th" and self.cell is not None: self.head.append(re.sub(r"\s+", " ", "".join(self.cell)).strip()); self.cell = None; self.in_th = False
        elif tag == "td" and self.cell is not None and self.row is not None:
            self.row.append((re.sub(r"\s+", " ", "".join(self.cell)).strip(), self.href, self.dt)); self.cell = None
        elif tag == "tr" and self.row is not None:
            if self.row: self.rows.append(self.row)
            self.row = None
        elif tag == "table": self.in_table = False
    def handle_data(self, d):
        if self.cell is not None: self.cell.append(d)
def fda_rows(raw):
    p = FdaTable(); p.feed(raw.decode("utf-8", "replace"))
    want = ["Date", "Brand Name(s)", "Product Description", "Recall Reason Description", "Company Name"]
    if [h for h in p.head[:5]] != want: return None
    out = []
    for r in p.rows:
        if len(r) < 5: continue
        link = next((c[1] for c in r if c[1]), None)
        if link and link.startswith("/"): link = "https://www.fda.gov" + link
        d = r[0][2][:10] if r[0][2] else None
        if not d:
            m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", r[0][0])
            d = "%s-%s-%s" % (m[3], m[1], m[2]) if m else None
        out.append({"date": d, "date_as_shown": r[0][0], "brands": r[1][0], "product_description": r[2][0], "reason": r[3][0],
                    "company": r[4][0], "terminated": (r[5][0] if len(r) > 5 else ""), "url": link})
    return out
def fda(a):
    a, weekly = opt(a, "--weekly", True); a, hfile = opt(a, "--html")
    if len(a) != 1: raise Bad("fda needs PRODUCTS.json")
    prods = products_from(a[0]); t = today(); brands = sorted({p["brand"].strip() for p in prods})
    base = {"source": "FDA Animal & Veterinary Recalls & Withdrawals page", "url": FDA_URL, "checked": str(t)}
    if hfile:
        try:
            with open(hfile, "rb") as f: raw, err = f.read(), None
        except OSError as e: raw, err = None, "couldn't read the saved page (%s)" % type(e).__name__
    else: raw, err = fetch(FDA_URL)
    rows = None
    if raw is not None:
        rows = fda_rows(raw)
        if rows is None: err = "FDA's page came back in a format I can't read"
        elif not rows: err = "FDA's page showed an empty recall list, which isn't normal"
    if err:
        al = health("fda", False, weekly)
        r = dict(base, status="couldnt_check", reason=err, products=[{"id": p.get("id"), "brand": p["brand"], "status": "couldnt_check"} for p in prods],
                 message="Couldn't check FDA: %s. If FDA's recall emails come to your Gmail, I can read those instead." % err)
        if al: r["alert"] = True; r["alert_message"] = "I haven't been able to reach FDA's animal recall page for 3 weekly checks in a row. You can look at %s yourself." % FDA_URL
        return r
    dates = sorted(x["date"] for x in rows if x["date"])
    cover = "FDA's page listed %d recalls dated %s to %s" % (len(rows), dates[0] if dates else "?", dates[-1] if dates else "?")
    seen = set(load("fda_reported.json", [])) if weekly else set()
    key = lambda x: "|".join([x["date"] or "", x["brands"], x["product_description"]])
    out, hits_all = [], 0
    for p in prods:
        m = [x for x in rows if has_phrase(x["brands"], p["brand"]) or has_phrase(x["company"], p["brand"]) or has_phrase(x["product_description"], p["brand"])]
        hits_all += len(m)
        shown = [dict(x, new=key(x) not in seen, matched_in=[f for f in ("brands", "company", "product_description") if has_phrase(x[f], p["brand"])])
                 for x in m if not weekly or key(x) not in seen]
        out.append({"id": p.get("id"), "brand": p["brand"], "product": p.get("product"), "animal": p.get("animal"),
                    "status": "match_found" if shown else ("already_reported" if m else "nothing_found"), "matches": shown,
                    "still_listed": [{"date": x["date"], "product_description": x["product_description"], "url": x["url"]} for x in m if weekly and key(x) in seen],
                    "already_reported": (len(m) - len(shown)) if weekly else None})
    al = health("fda", True, weekly)
    if weekly: save("fda_reported.json", sorted(seen | {key(x) for x in rows}))
    found = [o for o in out if o["status"] == "match_found"]
    rest = sorted({o["brand"] for o in out if o["status"] == "nothing_found"})
    again = [o for o in out if o["status"] == "already_reported"]
    none_line = ("FDA (animal and veterinary recalls): nothing found in the sources I could reach for %s (%s, checked %s). %s "
                 "FDA's page doesn't list every recall, and a notice can name a parent company instead of the brand." % (", ".join(rest), cover, t, NOT_ALL_CLEAR))
    msg = ""
    if found:
        msg = ("FDA: a recall on FDA's page names a brand you use (%s). FDA's notice is quoted as written; compare the product, "
               "size and lot on your package with the notice." % ", ".join(o["brand"] for o in found))
    if again:
        msg = (msg + " FDA's page still lists the recall(s) I already told you about for %s (%s)." % (
            ", ".join(o["brand"] for o in again), "; ".join("%s, %s" % (s["date"], s["product_description"]) for o in again for s in o["still_listed"]))).strip()
    if rest: msg = (msg + " " + none_line).strip()
    return dict(base, status="match_found" if found else ("already_reported" if again else "nothing_found"), coverage=cover, message=msg, products=out)
# ---------------- pasted or emailed notice ----------------
def text(a):
    a, src = opt(a, "--source")
    if len(a) != 2: raise Bad("text needs PRODUCTS.json and FILE")
    prods = products_from(a[0])
    try:
        with open(a[1], encoding="utf-8", errors="replace") as f: lines = f.read().splitlines()
    except OSError as e: raise Bad("can't read the notice file: %s" % type(e).__name__)
    if not any(l.strip() for l in lines): raise Bad("the notice file is empty")
    out = []
    for p in prods:
        hits = []
        for n, l in enumerate(lines, 1):
            if has_phrase(l, p["brand"]):
                q = l.strip(); hits.append({"line": n, "quote_verbatim": q if len(q) <= 600 else q[:600] + " ...[line continues]"})
        out.append({"id": p.get("id"), "brand": p["brand"], "status": "brand_named" if hits else "nothing_found", "hits": hits})
    named = [o["brand"] for o in out if o["hits"]]
    s = src or "this notice"
    rest = sorted({o["brand"] for o in out if not o["hits"]})
    msg = ("%s names %s. Quoted lines below; compare the product, size and lot on your package with the notice." % (s, ", ".join(named))) if named else ""
    if rest: msg = (msg + " Nothing found in the sources I could reach (this notice only: %s) for %s. %s" % (s, ", ".join(rest), NOT_ALL_CLEAR)).strip()
    return {"source": s, "status": "brand_named" if named else "nothing_found", "message": msg, "products": out}
def main(a):
    if not a: raise Bad("usage: watch.py edcc --states XX[,YY] ... | fda PRODUCTS.json ... | text PRODUCTS.json FILE")
    cmd, a = a[0], a[1:]
    if cmd == "edcc": return edcc(a)
    if cmd == "fda": return fda(a)
    if cmd == "text": return text(a)
    raise Bad("unknown command '%s' (edcc, fda, text)" % cmd)
try: out = main(sys.argv[1:])
except Bad as e: out = {"error": str(e)}
except Exception as e: out = {"error": "couldn't run the check: %s" % type(e).__name__, "status": "couldnt_check",
                              "message": "Couldn't check: my lookup tool isn't working here."}
json.dump(out, sys.stdout, indent=1); sys.stdout.write("\n")
