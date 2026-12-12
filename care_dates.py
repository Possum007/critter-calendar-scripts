#!/usr/bin/env python3
"""Critter Calendar care dates v0.1.1 (Crash Test patch). Always prints one JSON line; never a traceback.
  care_dates.py interval LAST EVERY [--today D] [--noted D,D]   next due = LAST + EVERY
  care_dates.py due DATE [--today D] [--noted D,D]              a due/appointment date given on a paper, email or text
  care_dates.py expiry (--expires D | --issued D --valid LENGTH) [--event D] [--today D] [--noted D,D]
Dates: 2026-09-12 | 9/12/2026 or 9/12/26 (U.S. M/D/Y) | "Sept 12, 2026" | "12 Sept 2026".
  A LAST date with no year ("Sept 12", "9/12") = the most recent such day on or before today; year_assumed=true (confirm it).
  Month-only ("March 2026") = approximate: no reminder. A due or expiry date must carry a year.
EVERY / LENGTH: "6 weeks", "every 6 weeks", "28 days", "3 months", "1 year", "yearly", "monthly", "every 6-8 weeks" (uses 6).
--noted: dates this item was already put in a note (care.csv noted_on). send_now:
  interval/due: "due_soon" (0-7 days left, nothing noted yet) | "overdue" (past due, once: only if no note went out after
  the due date; if the first note happens when already overdue, it is the only one) | null.
  expiry: "first" (8-30 days left, nothing noted) | "final" (0-7 days left: the only note if none was sent before the
  final window, else the second) | "expired" (once, only if no note went out inside the final window) | null.
  Record today's date in noted_on after sending. v0.1.1: a noted date after --today is an error; notes from an
  earlier cycle (before this due date's 7-day window / this paper's 30-day window) are ignored, not counted."""
import sys, json, re, calendar, datetime as dt
MON = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
MON.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}); MON["sept"] = 9
WINDOW_DUE, WINDOW_FIRST, WINDOW_FINAL = 7, 30, 7
class Bad(Exception): pass
def _mon(w):
    w = w.lower().rstrip(".")
    if w not in MON: raise Bad("unreadable date")
    return MON[w]
def parse(s, today, need_year):
    """-> (date, approximate, year_assumed)"""
    s0 = (s or "").strip(); s = s0.lower().replace(",", " ").strip(); s = re.sub(r"\s+", " ", s)
    if not s: raise Bad("missing date")
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m: return dt.date(int(m[1]), int(m[2]), int(m[3])), False, False
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})", s)
    if m: return dt.date(int(m[3]) if len(m[3]) == 4 else 2000 + int(m[3]), int(m[1]), int(m[2])), False, False
    m = re.fullmatch(r"([a-z]+\.?) (\d{1,2})(?:st|nd|rd|th)? (\d{4})", s)
    if m: return dt.date(int(m[3]), _mon(m[1]), int(m[2])), False, False
    m = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)? ([a-z]+\.?) (\d{4})", s)
    if m: return dt.date(int(m[3]), _mon(m[2]), int(m[1])), False, False
    m = re.fullmatch(r"([a-z]+\.?) (\d{4})", s) or re.fullmatch(r"(\d{4})-(\d{1,2})", s)
    if m:
        if m[1].isdigit(): return dt.date(int(m[1]), int(m[2]), 1), True, False
        return dt.date(int(m[2]), _mon(m[1]), 1), True, False
    md = re.fullmatch(r"([a-z]+\.?) (\d{1,2})(?:st|nd|rd|th)?", s) or re.fullmatch(r"(\d{1,2})/(\d{1,2})", s)
    if md:
        if need_year: raise Bad("this date needs a year")
        mo, d = (_mon(md[1]), int(md[2])) if not md[1].isdigit() else (int(md[1]), int(md[2]))
        for y in (today.year, today.year - 1, today.year - 2):
            try: c = dt.date(y, mo, d)
            except ValueError: continue  # Feb 29 in a non-leap year
            if c <= today: return c, False, True
        raise Bad("impossible date")
    raise Bad("unreadable date")
def length(s):
    """-> (unit, n, range_note) with unit in days/weeks/months"""
    t = (s or "").strip().lower().replace("\u2013", "-").replace("\u2014", "-").replace("every ", "").replace("each ", "").strip()
    words = {"yearly": ("months", 12), "annually": ("months", 12), "annual": ("months", 12), "monthly": ("months", 1),
             "weekly": ("weeks", 1), "daily": ("days", 1), "a year": ("months", 12), "year": ("months", 12),
             "month": ("months", 1), "week": ("weeks", 1)}
    if t in words: return words[t] + (None,)
    m = re.fullmatch(r"(\d{1,3})(?:\s*(?:-|to|or)\s*(\d{1,3}))?\s*(days?|d|weeks?|wks?|w|months?|mos?|years?|yrs?|y)", t)
    if not m: return None
    n = int(m[1]); u = m[3]
    unit = "days" if u.startswith("d") else "weeks" if u.startswith("w") else "months" if u.startswith("mo") else "years"
    note = None
    if m[2]:
        if int(m[2]) < n: return None
        note = "range %s-%s %s given; used the earlier end (%s)" % (m[1], m[2], unit, m[1])
    if unit == "years": unit, n = "months", n * 12
    if n == 0: return None
    return unit, n, note
def add(d, unit, n):
    if unit == "days": return d + dt.timedelta(days=n)
    if unit == "weeks": return d + dt.timedelta(weeks=n)
    y, mo = divmod(d.month - 1 + n, 12); y += d.year; mo += 1
    return dt.date(y, mo, min(d.day, calendar.monthrange(y, mo)[1]))
def noted_dates(raw):
    out = []
    for x in (raw or "").split(","):
        x = x.strip()
        if not x: continue
        try: out.append(dt.date.fromisoformat(x))
        except ValueError: raise Bad("noted_on has a date that isn't YYYY-MM-DD: '%s'" % x)
    return out
def due_send(due, today, noted):
    left = (due - today).days
    noted = [x for x in noted if x >= due - dt.timedelta(days=WINDOW_DUE)]  # older notes belong to an earlier cycle
    if left > WINDOW_DUE: return None, "upcoming", left
    if left >= 0: return (None if noted else "due_soon"), "due_soon", left
    # overdue: one note, unless a note already went out on/after the due date
    late = [x for x in noted if x > due]
    return (None if late else "overdue"), "overdue", left
def expiry_send(exp, today, noted):
    left = (exp - today).days
    noted = [x for x in noted if x >= exp - dt.timedelta(days=WINDOW_FIRST)]  # older notes belong to an earlier paper
    final_start = exp - dt.timedelta(days=WINDOW_FINAL)
    in_final = [x for x in noted if x >= final_start]
    if left > WINDOW_FIRST: return None, "active", left
    if left > WINDOW_FINAL: return (None if noted else "first"), "expiring", left
    if left >= 0: return (None if in_final else "final"), "expiring", left
    return (None if in_final else "expired"), "expired", left
def opt(a, name, flag=False):
    if name not in a: return a, (False if flag else None)
    i = a.index(name)
    if flag: return a[:i] + a[i + 1:], True
    if i + 1 >= len(a): raise Bad("%s needs a value" % name)
    return a[:i] + a[i + 2:], a[i + 1]
def main(a):
    if not a: return {"error": "usage: care_dates.py interval LAST EVERY | due DATE | expiry (--expires D | --issued D --valid LENGTH) [--event D] [--today D] [--noted D,D]"}
    mode, a = a[0], a[1:]
    a, today_s = opt(a, "--today"); a, noted_s = opt(a, "--noted")
    today = dt.date.fromisoformat(today_s) if today_s else dt.date.today()
    noted = noted_dates(noted_s)
    if any(x > today for x in noted): raise Bad("noted_on has a date after today (%s); check the record and ask the user" % max(noted))
    base = {"mode": mode, "today": str(today), "notes_sent": len(noted)}
    if mode == "interval":
        if len(a) != 2: raise Bad("interval needs LAST and EVERY")
        L = length(a[1])
        if not L: return dict(base, error="interval '%s' isn't a number of days/weeks/months/years; ask the user" % a[1])
        last, approx, ya = parse(a[0], today, need_year=False)
        if last > today: return dict(base, error="last date %s is in the future; ask the user" % last)
        due = add(last, L[0], L[1])
        r = dict(base, last=str(last), every=a[1], every_used="%d %s" % (L[1], L[0]), range_note=L[2], year_assumed=ya,
                 approximate=approx, due=str(due), basis="computed: last date + interval")
        if approx: return dict(r, status="Unconfirmed: exact last date needed for a reminder", send_now=None, days_left=None)
        s, st, left = due_send(due, today, noted)
        return dict(r, status=st, send_now=s, days_left=left)
    if mode == "due":
        if len(a) != 1: raise Bad("due needs one DATE")
        due, approx, _ = parse(a[0], today, need_year=True)
        r = dict(base, due=str(due), approximate=approx, basis="date given in the source")
        if approx: return dict(r, status="Unconfirmed: exact due date needed for a reminder", send_now=None, days_left=None)
        s, st, left = due_send(due, today, noted)
        return dict(r, status=st, send_now=s, days_left=left)
    if mode == "expiry":
        a, exp_s = opt(a, "--expires"); a, iss_s = opt(a, "--issued"); a, val_s = opt(a, "--valid"); a, ev_s = opt(a, "--event")
        if a: raise Bad("unexpected argument '%s'" % a[0])
        if exp_s:
            exp, approx, _ = parse(exp_s, today, need_year=True); r = dict(base, expires=str(exp), basis="expiry date given in the source")
        elif iss_s and val_s:
            L = length(val_s)
            if not L or L[2]: return dict(base, error="validity '%s' must be one length like '12 months' or '30 days'; ask the user" % val_s)
            iss, approx, _ = parse(iss_s, today, need_year=True)
            exp = add(iss, L[0], L[1])
            r = dict(base, issued=str(iss), valid=val_s, expires=str(exp),
                     basis="computed: issue date + validity you gave; a date printed on the paper wins")
        elif iss_s:
            return dict(base, error="no validity given: ask the user for the expiry printed on the paper or the validity that applies (don't assume one)")
        else: raise Bad("expiry needs --expires, or --issued and --valid")
        r["approximate"] = approx
        if ev_s:
            ev, ev_approx, _ = parse(ev_s, today, need_year=True)
            if not ev_approx and not approx:
                r.update(event=str(ev), expires_before_event=exp < ev, days_short=(ev - exp).days if exp < ev else 0)
            else: r["event_note"] = "event date isn't exact, so I didn't compare it; ask the user for the exact date"
        if approx: return dict(r, status="Unconfirmed: exact date needed for a reminder", send_now=None, days_left=None)
        s, st, left = expiry_send(exp, today, noted)
        return dict(r, status=st, send_now=s, days_left=left, first_note_on=str(exp - dt.timedelta(days=WINDOW_FIRST)),
                    final_note_on=str(exp - dt.timedelta(days=WINDOW_FINAL)))
    return {"error": "unknown mode '%s' (interval, due, expiry)" % mode}
try: print(json.dumps(main(sys.argv[1:])))
except Bad as e: print(json.dumps({"error": str(e)}))
except ValueError as e: print(json.dumps({"error": "impossible or unreadable date (%s)" % e}))
except Exception as e: print(json.dumps({"error": "couldn't compute: %s" % type(e).__name__}))
