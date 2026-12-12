#!/usr/bin/env python3
"""Critter Calendar sitter sheet v0.3.5.2. Usage: sitter_sheet.py [--from YYYY-MM-DD --to YYYY-MM-DD] [--animals "Rosie,Duke"]
Reads $CC_HOME (default /workspace/critter-calendar): animals.csv (the pet roster), care.csv, contacts.csv.
Retired or removed pets are left off (history stays in the files). Uses ONLY rows whose
confirmed column is "yes". Feeding and medicines print only when their own confirmed flag is yes
(feeding_confirmed / meds_confirmed); a bare feeding/meds field with no flag is left out (and listed in left_out).
Animal names match ignoring case and runs of whitespace (same rule as costs.py). Writes exports/sitter-sheet-<today>.md
and .html and prints one JSON summary line. Never a traceback. Never computes a dose: medicines are copied exactly as
the owner confirmed them from the label. Contacts counted as the vet are marked "(vet)" on the sheet, unless the role
already says vet ("Vet", "Horse vet"), so it never reads "Vet (vet)". An animal with nothing confirmed to print gets no heading
(it is named in included.no_rows and listed once on an "Also at home:" line, names only). Only documented
animal fields can put a pet on the sheet (birthdate, confirmed feeding, confirmed medicines, vet_name/vet_phone)
plus confirmed care dues and papers; an undocumented column such as notes is ignored. The emergencies
line mentions an emergency clinic only when one is listed in Contacts. A sheet with no marked vet says
"No contact is marked as the vet" (never next to a contact still labeled Vet)."""
import sys, os, csv, json, html, re, datetime as dt
HOME = os.environ.get("CC_HOME", "/workspace/critter-calendar")
POISON = "Possible poisoning: ASPCA Poison Control, (888) 426-4435 (24/7; a consultation fee may apply)."
class Bad(Exception): pass
def tidy(s):
    """same rule as costs.py ct3: trim and collapse every run of whitespace to one space"""
    return re.sub(r"\s+", " ", (s or "").strip())
def key(s): return tidy(s).lower()
def field_confirmed(r, flag):
    """v0.3.4: a free-text field (feeding, meds) prints only when its own *_confirmed column is yes"""
    return (r.get(flag) or "").strip().lower() == "yes"
def is_emergency_clinic(r):
    t = key(r.get("role"))
    return bool(re.search(r"\b(emergency|24/?7|after[- ]hours|er\b|urgent[- ]?care)\b", t)) and not re.search(r"\b(not|no|non)\b", t)
MD_SPECIAL = re.compile(r"([\\`*_\[\]<>#|~])")
def m(v):
    """escape owner-supplied text for Markdown (undone for the HTML copy by unm)"""
    return MD_SPECIAL.sub(r"\\\1", (v or "").strip())
def unm(line): return re.sub(r"\\([\\`*_\[\]<>#|~])", r"\1", line)
def rows(name):
    path = os.path.join(HOME, name)
    if not os.path.exists(path): return []
    with open(path, newline="", encoding="utf-8") as f: return list(csv.DictReader(f))
def is_vet_role(role):
    """fallback for old contacts with no is_vet: a vet word (vet, vets, veterinarian, veterinary, DVM) anywhere, unless the role
    also names a non-vet (tech, technician, pharmacy, assistant, nurse, receptionist, student), a negation (not, no, non, ex,
    former, none) or 'retired'. 'Our vet', 'Horse vet', 'Dr. Lee (vet)' count; 'Vet tech', 'Neighbor (not a vet)' don't."""
    t = re.sub(r"\s+", " ", (role or "").strip().lower())
    if re.search(r"\b(techs?|technicians?|pharmacy|pharmacies|assistants?|nurses?|receptionists?|students?|not|no|non|ex|former|none|retired)\b", t): return False
    return bool(re.search(r"\b(vets?|veterinarians?|veterinary|dvm)\b", t))
def is_vet(r):
    """v0.3.3: trust the explicit is_vet flag (asked "Is this your vet?" when the contact was saved); fall back to the role only when it's blank"""
    f = (r.get("is_vet") or "").strip().lower()
    if f in ("yes", "y", "true"): return True
    if f in ("no", "n", "false"): return False
    return is_vet_role(r.get("role"))
def yes(r): return (r.get("confirmed") or "").strip().lower() == "yes"
def day(s):
    try: return dt.date.fromisoformat((s or "").strip())
    except ValueError: return None
def opt(a, name):
    if name not in a: return a, None
    i = a.index(name)
    if i + 1 >= len(a): raise Bad("%s needs a value" % name)
    return a[:i] + a[i + 2:], a[i + 1]
def main(a):
    a, f = opt(a, "--from"); a, t = opt(a, "--to"); a, only = opt(a, "--animals")
    if a: raise Bad("unexpected argument '%s'" % a[0])
    today = day(os.environ.get("CC_TODAY", "")) or dt.date.today()
    start, end = (day(f), day(t)) if (f or t) else (today, today + dt.timedelta(days=14))
    if not start or not end or end < start: raise Bad("--from and --to must be YYYY-MM-DD dates, --to not before --from")
    want = {key(x) for x in (only or "").split(",") if x.strip()}
    animals, care, contacts = rows("animals.csv"), rows("care.csv"), rows("contacts.csv")
    left_out = []
    def active(r): return (r.get("status") or "active").strip().lower() == "active"
    for r in animals:
        if not active(r): left_out.append("animal %s: %s" % (r.get("animal") or "?", (r.get("status") or "").strip().lower()))
        elif not yes(r): left_out.append("animal %s: not confirmed yet" % (r.get("animal") or "?"))
    for r in care:
        if not yes(r): left_out.append("%s %s: not confirmed yet" % (r.get("animal") or "?", r.get("item") or "?"))
    for r in contacts:
        if not yes(r): left_out.append("contact %s: not confirmed yet" % (r.get("name") or r.get("role") or "?"))
    A = [r for r in animals if yes(r) and active(r) and (not want or key(r.get("animal")) in want)]
    if not A: raise Bad("no confirmed animals to put on a sheet%s" % (" (names asked: %s)" % only if only else ""))
    md = ["# Care sheet: %s" % ", ".join(m(r["animal"]) for r in A),
          "For %s to %s. Made %s from details the owner confirmed. Not veterinary advice." % (start, end, today), ""]
    C = []
    for r in contacts:
        if not yes(r): continue
        if not ((r.get("name") or "").strip() or (r.get("phone") or "").strip()):
            left_out.append("contact %s: no name or phone" % ((r.get("role") or "").strip() or "?")); continue
        C.append(r)
    if C:
        md.append("## Contacts")
        for r in C:
            role = (r.get("role") or "").strip()
            tag = " (vet)" if is_vet(r) and not is_vet_role(role) else ""
            md.append("- %s%s: %s %s" % (m(role), tag, m(r.get("name")), m(r.get("phone"))))
        md.append("")
    included = {"animals": [], "no_rows": [], "care_items": 0, "papers": 0, "contacts": len(C)}
    vet_listed = any(is_vet(r) for r in C)
    clinic = next((r for r in C if is_emergency_clinic(r)), None)
    for r in A:
        name = (r.get("animal") or "").strip(); P = []  # keep stored spelling; matching uses key()
        title = "## %s (%s)" % (m(name), ", ".join(m(x) for x in ((r.get("species") or "").strip(), (r.get("breed") or "").strip()) if x))
        if (r.get("birthdate") or "").strip(): P.append("- Born: %s" % m(r["birthdate"]))
        feed = (r.get("feeding") or "").strip()
        if feed:
            if field_confirmed(r, "feeding_confirmed"): P.append("- Feeding (owner's words): %s" % m(feed))
            else: left_out.append("feeding for %s: not confirmed yet" % name)
        meds = (r.get("meds_as_labeled") or "").strip()
        if meds:
            if field_confirmed(r, "meds_confirmed"): P.append('- Medicine, exactly as the label says: "%s"' % m(meds))
            else: left_out.append("medicine for %s: not confirmed yet" % name)
        if (r.get("vet_name") or r.get("vet_phone") or "").strip(): P.append("- Vet: %s %s" % (m(r.get("vet_name")), m(r.get("vet_phone")))); vet_listed = True
        mine = [c for c in care if yes(c) and key(c.get("animal")) == key(name)]
        dues = [c for c in mine if day(c.get("due")) and start <= day(c.get("due")) <= end]
        if dues:
            P.append("- Due while you're here:")
            P += ["  - %s: %s" % (m(c.get("item")), m(c["due"])) for c in sorted(dues, key=lambda c: c["due"])]
            included["care_items"] += len(dues)
        papers = [c for c in mine if (c.get("kind") or "").strip() == "document"]
        if papers:
            P.append("- Papers on file:")
            for c in papers:
                ex = day(c.get("expires"))
                tag = ("expires %s" % ex) if ex else "no expiry recorded"
                if ex and ex < today: tag += " (EXPIRED)"
                elif ex and ex <= end: tag += " (EXPIRES BY %s)" % end
                P.append("  - %s: %s" % (m(c.get("item")), tag))
            included["papers"] += len(papers)
        if P:
            included["animals"].append(name); md.append(title); md += P; md.append("")
        else: included["no_rows"].append(name)
    md[0] = "# Care sheet: %s" % ", ".join(m(n) for n in included["animals"]) if included["animals"] else "# Care sheet"
    if included["no_rows"]:
        md.append("Also at home: %s; nothing confirmed to print yet" % ", ".join(m(n) for n in included["no_rows"]))
        md.append("")
    if vet_listed:
        vet_line = "- Call the vet listed above." + ((" If they're closed, use the emergency clinic the owner named in Contacts (%s)." % m((clinic.get("name") or clinic.get("role") or "").strip()) if clinic else ""))
    else:
        ask = "Ask the owner for their vet's number before they leave."
        if clinic: ask = "Ask the owner for their vet's number before they leave. An emergency clinic is listed in Contacts."
        else: ask = "Ask the owner for their vet's and emergency clinic's numbers before they leave."
        vet_line = "- No contact is marked as the vet. " + ask
    md += ["## Emergencies", vet_line, "- " + POISON, ""]
    included["vet_listed"] = vet_listed
    included["emergency_clinic"] = bool(clinic)
    out_dir = os.path.join(HOME, "exports"); os.makedirs(out_dir, exist_ok=True)
    base = os.path.join(out_dir, "sitter-sheet-%s" % today)
    text = "\n".join(md) + "\n"
    with open(base + ".md", "w", encoding="utf-8") as fh: fh.write(text)
    body = []
    for line in md:
        e = html.escape(unm(line))
        if line.startswith("# "): body.append("<h1>%s</h1>" % e[2:])
        elif line.startswith("## "): body.append("<h2>%s</h2>" % e[3:])
        elif line.startswith("  - "): body.append("<p style='margin:0 0 0 2em'>&bull; %s</p>" % e[4:])
        elif line.startswith("- "): body.append("<p style='margin:0'>&bull; %s</p>" % e[2:])
        elif line: body.append("<p>%s</p>" % e)
    with open(base + ".html", "w", encoding="utf-8") as fh:
        fh.write("<!doctype html><meta charset='utf-8'><title>Care sheet</title><body style='font-family:sans-serif;max-width:40em'>%s</body>\n" % "\n".join(body))
    return {"md": base + ".md", "html": base + ".html", "window": "%s to %s" % (start, end), "included": included, "left_out": left_out}
try: print(json.dumps(main(sys.argv[1:])))
except Bad as e: print(json.dumps({"error": str(e)}))
except Exception as e: print(json.dumps({"error": "couldn't build the sheet: %s" % type(e).__name__}))
