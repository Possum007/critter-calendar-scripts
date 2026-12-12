#!/usr/bin/env python3
"""Critter Calendar pet roster and costs v0.3.1-ct3 (Crash Test patch; ct2: hand-written roster rows get the same name rules;
ct3: pet names match ignoring case and runs of whitespace everywhere, and new names are stored with single spaces). Prints one JSON object; never a traceback.
Data in $CC_HOME (default /workspace/critter-calendar): animals.csv (the roster) and costs.csv.
Money is integer cents only (no floats). One currency: US dollars.
EVEN-SPLIT RULE: amount_cents // n to each pet; the leftover cents (0 to n-1) go one cent each to the
pets with the lowest roster IDs first (P-001 before P-002). Refunds (negative amounts) use the same rule on
the absolute value. So every split adds up exactly to the amount.
Commands:
  pet add --name N --species S [--breed B] [--birthdate YYYY[-MM[-DD]]] [--confirmed yes]
  pet edit --pet NAME|ID [--species S] [--breed B] [--birthdate D] [--confirmed yes]
  pet rename --pet NAME|ID --to NEW        (also renames the animal in care.csv; old name kept)
  pet remove --pet NAME|ID --why retired|removed   (history is kept)
  pet restore --pet NAME|ID
  pet list [--all]
  pet sync                                 (adds animals named in care.csv that aren't on the roster)
  add --date D --amount A|none --category C --desc TEXT --pets "A,B"|shared --source-type T --quote TEXT [--order REF] [--confirmed yes] [--allow-duplicate]
  add-order FILE.json                      (assigned lines; see ORDER below)
  confirm --id EX-0001
  report [--by week|month|year] [--from D] [--to D]
  export                                   (care, contacts, costs and roster CSVs into exports/, all through one guarded writer)
ORDER file: {"date": D, "order": REF, "source_type": T, "total": "45.67" or null,
             "lines": [{"desc": T, "amount": "12.00" or null, "pets": "A,B" or "shared", "category": C, "quote": T}]}
"""
import sys, os, csv, json, re, datetime as dt
HOME = os.environ.get("CC_HOME", "/workspace/critter-calendar")
CATS = ["vet", "medicine", "food", "treats", "hay", "bedding", "supplies", "grooming", "farrier", "boarding", "insurance", "papers", "other"]
PET_COLS = ["id", "animal", "species", "breed", "birthdate", "status", "status_on", "former_names", "confirmed", "confirmed_on", "added_on"]
COST_COLS = ["id", "date", "category", "description", "amount_cents", "currency", "pets", "split", "allocations", "order", "source_type", "source_quote", "confirmed", "confirmed_on", "added_on"]
ROUNDING = "Even splits are in whole cents; any extra cent goes to whichever of those pets was added to the roster first."
class Bad(Exception): pass
def today():
    try: return dt.date.fromisoformat(os.environ.get("CC_TODAY", ""))
    except ValueError: return dt.date.today()
def path(n): return os.path.join(HOME, n)
def read(n):
    if not os.path.exists(path(n)): return [], []
    with open(path(n), newline="", encoding="utf-8") as f:
        r = csv.DictReader(f); rows = list(r); return rows, list(r.fieldnames or [])
def write(n, rows, cols):
    os.makedirs(HOME, exist_ok=True)
    extra = [c for r in rows for c in r if c not in cols]
    cols = cols + sorted(set(extra), key=extra.index)
    tmp = path(n) + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols); w.writeheader()
        for r in rows: w.writerow({c: r.get(c, "") for c in cols})
    os.replace(tmp, path(n))
def opts(a, names, flags=()):
    out, rest, i = {}, [], 0
    while i < len(a):
        k = a[i]
        if k in flags: out[k] = True; i += 1
        elif k in names:
            if i + 1 >= len(a): raise Bad("%s needs a value" % k)
            out[k] = a[i + 1]; i += 2
        else: rest.append(k); i += 1
    if rest: raise Bad("unexpected argument '%s'" % rest[0])
    return out
AMOUNT = re.compile(r"(-?)\s*\$?\s*(-?)\s*([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.([0-9]{1,2}))?")
MAX_CENTS = 100000000  # $1,000,000.00: anything bigger is refused as a likely misread
def cents(s):
    """'12.34', '$1,234.5', '-3', '-$3', '$-3', '12' -> integer cents. None/'none'/'' -> None (no amount).
    Strict: ASCII digits only; commas only as thousands separators (12,50 and 1,2,3 are refused, never read as
    1250 or 123); no spaces inside the number; at most one minus sign; no plus sign; no other currency."""
    if s is None: return None
    t = str(s).strip()
    if t.lower() in ("", "none", "no amount", "null"): return None
    if re.search(r"[\u00a2-\u00a5\u20a0-\u20cf]", t) or re.search(r"\b(CAD|AUD|EUR|GBP|MXN|USD|US)\b|[A-Z]\$", t, re.I):
        raise Bad("I track US dollars only; '%s' isn't a plain dollar amount" % t)
    m = AMOUNT.fullmatch(t)
    if not m or (m.group(1) and m.group(2)):
        raise Bad("'%s' isn't an amount I can read (use dollars and cents, like 12.34 or 1,234.50)" % t)
    c = int(m.group(3).replace(",", "")) * 100 + int((m.group(4) or "0").ljust(2, "0"))
    if c > MAX_CENTS: raise Bad("'%s' is over $1,000,000; check the amount" % t)
    return -c if (m.group(1) or m.group(2)) else c
def cell(v):
    """CSV-injection guard for text cells: a cell starting with = + - @ tab or CR gets a leading apostrophe."""
    v = "" if v is None else str(v)
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v
MONEY_CELL = re.compile(r"-?[0-9]+\.[0-9]{2}")
def write_csv(fp, header, rows, money=()):
    """v0.3.5: THE one writer behind every CSV export (care, contacts, costs, roster). Every cell goes through cell(), so
    nothing that starts with = + - @ tab or CR reaches a spreadsheet as a formula. Only a column listed in `money` whose
    cell is a plain amount like 120.00 or -58.00 stays as it is (a correcting minus entry must remain a number)."""
    with open(fp, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh); w.writerow([cell(h) for h in header])
        for r in rows:
            w.writerow([v if (i in money and MONEY_CELL.fullmatch(str(v))) else cell(v) for i, v in enumerate(r)])
RESERVED = {"shared", "household", "shared/household"}
def tidy(s):
    """ct3: display form of a pet name: trimmed, every run of whitespace (tabs, non-breaking spaces too) made one space"""
    return re.sub(r"\s+", " ", (s or "").strip())
def key(s):
    """ct3: comparison form: tidy + case-insensitive, so 'Barn cats', 'Barn  cats' and 'barn cats' are one pet"""
    return tidy(s).lower()
def name_problem(name, rows, me=None):
    """ct2: one rule set for pet add/rename, pet sync and rows written straight into animals.csv.
    v0.3.4 (builder): refuse spreadsheet-formula names (=+-@) so export stays safe to open."""
    n = tidy(name)
    if not n: return "it has no name"
    if n[:1] in ("=", "+", "-", "@"): return "a pet name can't start with = + - or @ (spreadsheets treat those as formulas)"
    if re.search(r"[,;:|]", n): return "a pet name can't contain , ; : or | (they separate names in my files)"
    if key(n) in RESERVED or re.fullmatch(r"(?i)P-\d+", n): return "'%s' is reserved" % n
    if any(x is not me and key(x.get("animal")) == key(n) for x in rows):
        return "'%s' is already on the roster (retired and removed pets keep their names)" % n
    return ""
def check_name(name, rows, me=None):
    why = name_problem(name, rows, me)
    if why: raise Bad(why + ("; pick another name" if "reserved" in why else "; use a different name or rename the other pet" if "already" in why else ""))
def roster_problems(pets):
    return ["%s '%s': %s" % (r.get("id"), (r.get("animal") or "").strip(), name_problem(r.get("animal"), pets, me=r)) for r in pets if name_problem(r.get("animal"), pets, me=r)]
def money(c):
    if c is None: return "no amount"
    s = "-" if c < 0 else ""; c = abs(c)
    return "%s$%s.%02d" % (s, "{:,}".format(c // 100), c % 100)
def plain(c): return "" if c is None else money(c).replace("$", "").replace(",", "")
def even_split(total, ids):
    """Deterministic: base = |total| // n; leftover cents one each to the lowest roster IDs first."""
    ids = sorted(ids, key=lambda x: int(x.split("-")[1]))
    n = len(ids); sign = -1 if total < 0 else 1; t = abs(total)
    base, left = divmod(t, n)
    return [(pid, sign * (base + (1 if i < left else 0))) for i, pid in enumerate(ids)]
def pdate(s, what="date", partial=False):
    t = (s or "").strip()
    pats = [r"\d{4}-\d{2}-\d{2}"] + ([r"\d{4}-\d{2}", r"\d{4}"] if partial else [])
    if not any(re.fullmatch(p, t) for p in pats): raise Bad("%s must look like YYYY-MM-DD%s" % (what, " (or YYYY-MM or YYYY)" if partial else ""))
    try: d = dt.date.fromisoformat(t + ("-01-01" if len(t) == 4 else "-01" if len(t) == 7 else ""))
    except ValueError: raise Bad("%s '%s' isn't a real date" % (what, t))
    if d > today(): raise Bad("%s '%s' is in the future" % (what, t))
    return t
def load_pets():
    rows, cols = read("animals.csv"); cols = cols or PET_COLS[:]
    for c in PET_COLS:
        if c not in cols: cols.append(c)
    fixed = False
    for r in rows:
        if not r.get("id"): r["id"] = next_id(rows, "P", 3); fixed = True
        if not r.get("status"): r["status"] = "active"; fixed = True
    if fixed: write("animals.csv", rows, cols)
    return rows, cols
def roster(): return load_pets()[0]
def find(rows, wanted):
    k = key(wanted)
    for r in rows:
        if r.get("id", "").lower() == k or key(r.get("animal")) == k: return r
    raise Bad("'%s' isn't on the roster. Add it first (pet add)." % tidy(wanted))
def next_id(rows, prefix, width):
    n = max([int(r["id"].split("-")[1]) for r in rows if re.fullmatch(prefix + r"-\d+", r.get("id", ""))] or [0]) + 1
    return "%s-%0*d" % (prefix, width, n)
def pet_view(r): return {k: r.get(k, "") for k in ("id", "animal", "species", "breed", "birthdate", "status", "former_names", "confirmed")}
def pet(a):
    if not a: raise Bad("pet needs add, edit, rename, remove, restore, list or sync")
    cmd, a = a[0], a[1:]
    rows, cols = load_pets()
    t = str(today())
    if cmd == "add":
        o = opts(a, ["--name", "--species", "--breed", "--birthdate", "--confirmed"])
        name, sp = tidy(o.get("--name")), (o.get("--species") or "").strip()
        if not name or not sp: raise Bad("a pet needs a name and a species")
        check_name(name, rows)
        r = {"id": next_id(rows, "P", 3), "animal": name, "species": sp, "breed": (o.get("--breed") or "").strip(),
             "birthdate": pdate(o["--birthdate"], "birthdate", True) if o.get("--birthdate") else "", "status": "active", "added_on": t}
        if o.get("--confirmed") == "yes": r.update(confirmed="yes", confirmed_on=t)
        else: r["confirmed"] = "no"
        rows.append(r); write("animals.csv", rows, cols); return {"status": "added", "pet": pet_view(r)}
    if cmd == "edit":
        o = opts(a, ["--pet", "--species", "--breed", "--birthdate", "--confirmed"]); r = find(rows, o.get("--pet"))
        changed = []
        for k, col in (("--species", "species"), ("--breed", "breed")):
            if k in o: r[col] = o[k].strip(); changed.append(col)
        if "--birthdate" in o: r["birthdate"] = pdate(o["--birthdate"], "birthdate", True) if o["--birthdate"].strip() else ""; changed.append("birthdate")
        if o.get("--confirmed") == "yes": r.update(confirmed="yes", confirmed_on=t); changed.append("confirmed")
        if not changed: raise Bad("nothing to change")
        write("animals.csv", rows, cols); return {"status": "edited", "changed": changed, "pet": pet_view(r)}
    if cmd == "rename":
        o = opts(a, ["--pet", "--to"]); r = find(rows, o.get("--pet")); new = tidy(o.get("--to"))
        if not new: raise Bad("rename needs --to NEW")
        check_name(new, rows, me=r)
        old = r["animal"]; r["former_names"] = ";".join([x for x in (r.get("former_names") or "").split(";") if x] + [old]); r["animal"] = new
        write("animals.csv", rows, cols)
        care, ccols = read("care.csv"); n = 0
        for c in care:
            if key(c.get("animal")) == key(old): c["animal"] = new; n += 1
        if n: write("care.csv", care, ccols)
        return {"status": "renamed", "from": old, "to": new, "care_rows_renamed": n, "pet": pet_view(r), "note": "Costs are linked by pet ID, so their history follows the new name."}
    if cmd in ("remove", "restore"):
        o = opts(a, ["--pet", "--why"]); r = find(rows, o.get("--pet"))
        if cmd == "remove":
            why = (o.get("--why") or "").strip().lower()
            if why not in ("retired", "removed"): raise Bad("--why must be retired or removed")
            r["status"], r["status_on"] = why, t
        else: r["status"], r["status_on"] = "active", t
        write("animals.csv", rows, cols)
        return {"status": r["status"], "pet": pet_view(r), "note": "History (care and costs) is kept." if cmd == "remove" else "Back on the active roster."}
    if cmd == "list":
        o = opts(a, [], ["--all"])
        return {"status": "ok", "pets": [pet_view(r) for r in rows if o.get("--all") or r.get("status") == "active"],
                "not_active": len([r for r in rows if r.get("status") != "active"])}
    if cmd == "sync":
        care, _ = read("care.csv"); have = {key(r.get("animal")) for r in rows}; added = []; skipped = []
        for c in care:
            nm = tidy(c.get("animal"))
            if nm and key(nm) not in have:
                why = name_problem(nm, rows)
                if why:
                    if key(nm) not in {key(x) for x in skipped}: skipped.append(nm)
                    continue
                conf = any(key(x.get("animal")) == key(nm) and (x.get("confirmed") or "").lower() == "yes" for x in care)
                r = {"id": next_id(rows, "P", 3), "animal": nm, "species": (c.get("species") or "").strip(), "status": "active", "added_on": t,
                     "confirmed": "yes" if conf else "no", "confirmed_on": t if conf else ""}
                rows.append(r); have.add(key(nm)); added.append(pet_view(r))
        write("animals.csv", rows, cols)
        out = {"status": "synced", "added": added}
        if skipped: out["not_added"] = ["%s: %s; ask the user for another name, then pet add" % (n, name_problem(n, rows)) for n in skipped]
        return out
    raise Bad("unknown pet command '%s'" % cmd)
def resolve_pets(spec, pets):
    bad = roster_problems(pets)
    if bad: raise Bad("I can't file costs until these roster names are fixed (nothing saved): %s. Rename with: pet rename --pet P-00N --to NEW" % "; ".join(bad))
    s = (spec or "").strip()
    if not s: raise Bad("say which pet(s) this is for, or 'shared'")
    if key(s) in ("shared", "household", "shared/household"): return "shared", []
    ids = []
    for part in [x for x in s.split(",") if x.strip()]:
        r = find(pets, part)
        if r.get("status", "active") != "active": raise Bad("%s is %s. Restore it first to add new costs." % (r["animal"], r["status"]))
        if r["id"] not in ids: ids.append(r["id"])
    if not ids: raise Bad("say which pet(s) this is for, or 'shared'")
    return "pets", ids
def make_cost(rows, pets, d, amount, cat, desc, spec, stype, quote, order, confirmed):
    cat = (cat or "").strip().lower()  # v0.3.2 (builder change, approved by Crash Test): 'Hay' and ' hay ' are read as 'hay'
    if cat not in CATS: raise Bad("category must be one of: %s" % ", ".join(CATS))
    if not (quote or "").strip(): raise Bad("every cost needs its source line quoted (or the user's own words)")
    if not (stype or "").strip(): raise Bad("--source-type is required (receipt photo, email, pasted text, typed)")
    kind, ids = resolve_pets(spec, pets)
    c = cents(amount)
    if kind == "shared": split, alloc, who = "shared", "", "shared"
    elif len(ids) == 1: split, alloc, who = "single", ("%s:%d" % (ids[0], c) if c is not None else ""), ids[0]
    else:
        split, who = "even", ";".join(ids)
        alloc = ";".join("%s:%d" % p for p in even_split(c, ids)) if c is not None else ""
    t = str(today())
    r = {"id": next_id(rows, "EX", 4), "date": pdate(d), "category": cat, "description": (desc or "").strip(),
         "amount_cents": "" if c is None else str(c), "currency": "USD", "pets": who, "split": split, "allocations": alloc,
         "order": (order or "").strip(), "source_type": stype.strip(), "source_quote": quote.strip(),
         "confirmed": "yes" if confirmed == "yes" else "no", "confirmed_on": t if confirmed == "yes" else "", "added_on": t}
    rows.append(r); return r
def cost_view(r, names):
    c = int(r["amount_cents"]) if r.get("amount_cents") else None
    al = [(p.split(":")[0], int(p.split(":")[1])) for p in r.get("allocations", "").split(";") if p]
    return {"id": r["id"], "date": r["date"], "category": r["category"], "description": r["description"], "amount": money(c),
            "for": "shared/household" if r["pets"] == "shared" else ", ".join(names.get(p, p) for p in r["pets"].split(";")),
            "split": [{"pet": names.get(p, p), "amount": money(v)} for p, v in al], "source": "%s: \"%s\"" % (r["source_type"], r["source_quote"]),
            "confirmed": r["confirmed"]}
def names_of(pets): return {r["id"]: r["animal"] for r in pets}
def dup_of(rows, order, d, amount_cents, quote):
    """-> id of an existing cost that this one duplicates, or None"""
    for r in rows:
        if order and (r.get("order") or "").strip().lower() == order.strip().lower(): return r["id"]
        if (not order and r.get("date") == d and r.get("amount_cents") == ("" if amount_cents is None else str(amount_cents))
                and (r.get("source_quote") or "").strip() == (quote or "").strip()): return r["id"]
    return None
def add(a):
    o = opts(a, ["--date", "--amount", "--category", "--desc", "--pets", "--source-type", "--quote", "--order", "--confirmed"], ["--allow-duplicate"])
    if "--amount" not in o: raise Bad("--amount is required: a number from the receipt or the user, or 'none' (never a guess)")
    pets = roster(); rows, _ = read("costs.csv")
    dup = None if o.get("--allow-duplicate") else dup_of(rows, o.get("--order"), (o.get("--date") or "").strip(), cents(o["--amount"]), o.get("--quote"))
    if dup: raise Bad("this looks like %s again (same %s). Nothing saved. If it really is a second purchase, say so and I'll save it with --allow-duplicate." % (dup, "order" if o.get("--order") else "date, amount and quote"))
    r = make_cost(rows, pets, o.get("--date"), o["--amount"], o.get("--category"), o.get("--desc"), o.get("--pets"), o.get("--source-type"), o.get("--quote"), o.get("--order"), o.get("--confirmed"))
    write("costs.csv", rows, COST_COLS)
    v = cost_view(r, names_of(pets))
    return {"status": "saved" if r["confirmed"] == "yes" else "saved_unconfirmed", "cost": v,
            "ask": None if r["confirmed"] == "yes" else "Is that right? (%s for %s, from %s)" % (v["amount"], v["for"], v["source"])}
def add_order(a):
    if len(a) != 1: raise Bad("add-order needs one FILE.json")
    try:
        with open(a[0], encoding="utf-8") as f: o = json.load(f)
    except (OSError, ValueError): raise Bad("couldn't read the order file")
    if not isinstance(o, dict) or not isinstance(o.get("lines"), list): raise Bad("the order file must be an object with a 'lines' list")
    lines = o.get("lines") or []
    if not lines: raise Bad("the order has no lines")
    total = cents(o.get("total"))
    amts = [cents(l.get("amount")) for l in lines]
    known = sum(x for x in amts if x is not None)
    if total is not None and None not in amts and known != total:
        raise Bad("the lines add up to %s but the receipt total is %s (difference %s). Ask which line is missing, like tax or shipping, and who it's for." % (money(known), money(total), money(total - known)))
    if total is not None and None in amts and known > total:
        raise Bad("the lines with amounts already add up to %s, more than the receipt total %s" % (money(known), money(total)))
    pets = roster(); rows, _ = read("costs.csv"); made = []
    ref = (str(o.get("order") or "")).strip()
    if not ref: raise Bad("an order needs its order number or receipt reference ('order'), so I can tell if it was already saved")
    dup = dup_of(rows, ref, None, None, None)
    if dup: raise Bad("order %s is already saved (%s). Nothing saved. An order-shipped email repeats the order-placed one; if this is a different order, use its own number." % (ref, dup))
    trial = [dict(r) for r in rows]
    for l in lines:
        made.append(make_cost(trial, pets, o.get("date"), l.get("amount"), l.get("category"), l.get("desc"), l.get("pets"), o.get("source_type"), l.get("quote"), o.get("order"), o.get("confirmed")))
    write("costs.csv", trial, COST_COLS)
    nm = names_of(pets)
    note = None
    if total is not None and None in amts: note = "%d line(s) have no amount, so I can't check them against the %s total. They're saved as 'no amount'." % (amts.count(None), money(total))
    return {"status": "saved_unconfirmed" if o.get("confirmed") != "yes" else "saved", "order": o.get("order"), "total": money(total),
            "lines_total": money(known), "costs": [cost_view(r, nm) for r in made], "note": note}
def confirm(a):
    o = opts(a, ["--id"]); rows, _ = read("costs.csv")
    if not o.get("--id"): raise Bad("confirm needs --id EX-0001")
    for r in rows:
        if r["id"] == o.get("--id"):
            if r["confirmed"] == "yes": return {"status": "already_confirmed", "id": r["id"]}
            r["confirmed"], r["confirmed_on"] = "yes", str(today()); write("costs.csv", rows, COST_COLS)
            return {"status": "confirmed", "cost": cost_view(r, names_of(roster()))}
    raise Bad("no cost with id %s" % o.get("--id"))
def bucket(d, by):
    x = dt.date.fromisoformat(d)
    if by == "week": y, w, _ = x.isocalendar(); return "%d-W%02d" % (y, w)
    if by == "month": return d[:7]
    return d[:4]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
def week_dates(b, window=None):
    """v0.3.3 (builder): '2026-W39' -> 'week of Sep 21 to Sep 27, 2026'. v0.3.4: when --from/--to clips the week, say which days are in this report."""
    mon = dt.date.fromisocalendar(int(b[:4]), int(b[6:]), 1); sun = mon + dt.timedelta(days=6)
    f = lambda d, yr: "%s %d%s" % (MONTHS[d.month - 1], d.day, ", %d" % d.year if yr else "")
    label = "week of %s to %s" % (f(mon, mon.year != sun.year), f(sun, True))
    if not window: return label
    lo, hi = window
    a = max(mon, lo); z = min(sun, hi)
    if a == mon and z == sun: return label
    if a > z: return label
    return "%s (only %s to %s are in this report)" % (label, f(a, a.year != z.year), f(z, True))
def report(a):
    o = opts(a, ["--by", "--from", "--to"]); by = o.get("--by", "month")
    if by not in ("week", "month", "year"): raise Bad("--by must be week, month or year")
    f = pdate(o["--from"]) if o.get("--from") else "0000-01-01"; t = pdate(o["--to"]) if o.get("--to") else "9999-12-31"
    if f > t: raise Bad("--from is after --to")
    win = (dt.date.fromisoformat(f) if o.get("--from") else None, dt.date.fromisoformat(t) if o.get("--to") else None)
    week_win = (win[0] or dt.date(1, 1, 1), win[1] or dt.date(9999, 12, 31)) if (win[0] or win[1]) else None
    pets = roster(); nm = names_of(pets); rows, _ = read("costs.csv")
    per, shared, total, cats, periods = {}, 0, 0, {}, {}
    no_amount, pending = [], []
    for r in rows:
        if not (f <= r["date"] <= t): continue
        if r["confirmed"] != "yes": pending.append(r["id"]); continue
        if not r.get("amount_cents"): no_amount.append(r["id"]); continue
        try: c = int(r["amount_cents"])
        except ValueError: raise Bad("cost %s has an amount I can't read ('%s'); fix it before reporting" % (r.get("id"), r["amount_cents"]))
        total += c
        cats[r["category"]] = cats.get(r["category"], 0) + c
        b = bucket(r["date"], by); pb = periods.setdefault(b, {"total": 0, "shared": 0, "pets": {}})
        pb["total"] += c
        if r["pets"] == "shared": shared += c; pb["shared"] += c; continue
        al = [(p.split(":")[0], int(p.split(":")[1])) for p in r["allocations"].split(";") if p]
        if sum(v for _, v in al) != c: raise Bad("cost %s doesn't add up (allocations %s vs amount %s); fix it before reporting" % (r["id"], sum(v for _, v in al), c))
        for p, v in al: per[p] = per.get(p, 0) + v; pb["pets"][p] = pb["pets"].get(p, 0) + v
    pet_sum = sum(per.values())
    ok = pet_sum + shared == total
    status = {r["id"]: r.get("status", "active") for r in pets}
    return {"status": "ok" if ok else "mismatch", "window": "%s to %s" % (o.get("--from", "start"), o.get("--to", "today")), "by": by, "currency": "USD",
            "per_pet": [{"pet": nm.get(p, p), "id": p, "roster_status": status.get(p, "?"), "total": money(v)} for p, v in sorted(per.items())],
            "shared_household": money(shared), "total": money(total),
            "check": "pets %s + shared %s = %s (%s)" % (money(pet_sum), money(shared), money(total), "matches" if ok else "DOES NOT MATCH"),
            "by_category": {k: money(v) for k, v in sorted(cats.items())},
            "by_period": {k: dict({"total": money(v["total"]), "shared": money(v["shared"]), "pets": {nm.get(p, p): money(x) for p, x in sorted(v["pets"].items())}}, **({"dates": week_dates(k, week_win)} if by == "week" else {})) for k, v in sorted(periods.items())},
            "no_amount": no_amount, "unconfirmed_not_counted": pending,
            "note": "Totals include only confirmed costs with an amount. They're only as complete as what you've forwarded or typed. Not tax or accounting advice.",
            "rounding_note": ROUNDING}
def export(a):
    if a: raise Bad("export takes no arguments")
    pets = roster(); nm = names_of(pets); rows, _ = read("costs.csv")
    out = path("exports"); os.makedirs(out, exist_ok=True); t = str(today())
    cp = os.path.join(out, "costs-%s.csv" % t); rp = os.path.join(out, "roster-%s.csv" % t)
    head = ["cost_id", "date", "category", "description", "for", "pet_share_usd", "cost_total_usd", "split", "confirmed", "source_type", "source_quote", "order"]
    cr = []
    for r in rows:
        c = int(r["amount_cents"]) if r.get("amount_cents") else None
        tot = plain(c)
        al = [(p.split(":")[0], int(p.split(":")[1])) for p in r.get("allocations", "").split(";") if p]
        if r["pets"] == "shared" or not al:
            who = "shared/household" if r["pets"] == "shared" else ", ".join(nm.get(p, p) for p in r["pets"].split(";"))
            cr.append([r["id"], r["date"], r["category"], r["description"], who, tot if r["pets"] == "shared" else "", tot or "no amount", r["split"], r["confirmed"], r["source_type"], r["source_quote"], r["order"]])
        else:
            for p, v in al:
                cr.append([r["id"], r["date"], r["category"], r["description"], nm.get(p, p), plain(v), tot, r["split"], r["confirmed"], r["source_type"], r["source_quote"], r["order"]])
    write_csv(cp, head, cr, money=(5, 6))
    write_csv(rp, PET_COLS, [[r.get(c, "") for c in PET_COLS] for r in pets])
    res = {"status": "exported", "costs_csv": cp, "cost_rows": len(cr), "roster_csv": rp, "pets": len(pets)}
    for key, name in (("care", "care.csv"), ("contacts", "contacts.csv")):
        src, cols = read(name)
        if cols:
            fp = os.path.join(out, "%s-%s.csv" % (key, t))
            write_csv(fp, cols, [[r.get(c, "") for c in cols] for r in src])
            res[key + "_csv"] = fp; res[key + "_rows"] = len(src)
        else:
            res[key + "_csv"] = None; res[key + "_rows"] = 0
    return res
def main(a):
    if not a: raise Bad("usage: costs.py pet|add|add-order|confirm|report|export ...")
    cmd = {"pet": pet, "add": add, "add-order": add_order, "confirm": confirm, "report": report, "export": export}.get(a[0])
    if not cmd: raise Bad("unknown command '%s'" % a[0])
    return cmd(a[1:])
try: print(json.dumps(main(sys.argv[1:])))
except Bad as e: print(json.dumps({"error": str(e)}))
except Exception as e: print(json.dumps({"error": "costs tool failed: %s" % type(e).__name__}))
