# critter-calendar-scripts

Four small Python scripts used by the Critter Calendar Grok Bot template:

- `care_dates.py` works out due dates, expiry dates and reminder timing.
- `watch.py` checks FDA animal and veterinary recalls and EDCC horse-disease alerts.
- `sitter_sheet.py` builds a printable pet-sitter sheet from confirmed records.
- `costs.py` keeps the pet roster and costs in whole cents and writes guarded CSV exports.

The Critter Calendar template downloads these files the first time it sets up its tools. It never uses a branch or tag link for that. It fetches each file from a link pinned to one exact commit, checks the file's sha256 against a value written into the template (the same values as `SHA256SUMS` here), and saves nothing if any file fails to download or doesn't match.

The scripts make no network calls except the ones `watch.py` documents at the top of the file: the FDA animal and veterinary recalls page and the EDCC horse-disease alerts feed. The template runs `watch.py` only after the user turns the watch on. `care_dates.py`, `sitter_sheet.py` and `costs.py` work offline on local files.

Check a download yourself with `sha256sum -c SHA256SUMS`.

MIT License; see `LICENSE`.
