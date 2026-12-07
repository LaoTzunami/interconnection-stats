#!/usr/bin/env python3
"""
Compile interconnection queue totals per power market from interconnection.fyi.

For each market it loads https://www.interconnection.fyi/?market=<MARKET>,
reads the headline "N requests — X GW" and writes one row per market:

    market,requests,capacity_gw,last_checked
    CAISO,343,102.09,2026-12-07
    ...

last_checked is the date of the last run that read the site successfully.

Safety: the CSV is only replaced when every market is read and the new figures
pass sanity checks. Otherwise the script exits with an error, the last good CSV
stays in place untouched, and the failed run shows up on GitHub's Actions tab.
If a real, large change on the site trips the checks, run the workflow by hand
with "Allow a big change" ticked.

Uses only the Python standard library, so no installs are needed.
"""

import csv
import datetime
import html
import os
import re
import sys
import time
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

MARKETS = ["CAISO", "ERCOT", "ISO-NE", "MISO", "NYISO", "PJM", "Southeast", "SPP", "West"]
BASE_URL = "https://www.interconnection.fyi/?market={}"
OUTPUT = Path(__file__).resolve().parent.parent / "data" / "market_stats.csv"
HEADER = ["market", "requests", "capacity_gw", "last_checked"]
TIME_ZONE = ZoneInfo("America/Denver")  # whose calendar day counts as "today"
USER_AGENT = "interconnection-market-stats/1.3 (daily GitHub Action, used with permission)"

# Sanity checks
GW_PER_REQUEST = (0.005, 5.0)  # allowed average project size in GW (today about 0.06 to 0.3)
MAX_MARKET_CHANGE = 0.5        # largest day-to-day change allowed for one market (0.5 = 50%)
MAX_TOTAL_CHANGE = 0.25        # largest day-to-day change allowed for all markets together
ALLOW_BIG_CHANGE = os.environ.get("ALLOW_BIG_CHANGE", "").lower() == "true"

# Headline shown under the map, e.g. "1,780 requests — 450.13 GW" (unit may be MW, GW or TW)
HEADLINE_RE = re.compile(
    r"([\d,]+)\s+requests\s*[—–-]\s*([\d,]+(?:\.\d+)?)\s*(MW|GW|TW)", re.IGNORECASE
)
# Backup: page description, e.g. "1,780 interconnection queue requests with 450,135 MW total capacity"
DESCRIPTION_RE = re.compile(
    r"([\d,]+)\s+interconnection queue requests with\s+([\d,]+(?:\.\d+)?)\s*(MW|GW|TW)", re.IGNORECASE
)
TO_GW = {"MW": 0.001, "GW": 1.0, "TW": 1000.0}


def fetch(url, attempts=3):
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception as exc:  # network hiccup: wait and retry
            if attempt == attempts:
                raise
            print(f"  retry {attempt} for {url}: {exc}", file=sys.stderr)
            time.sleep(5 * attempt)


def parse(page):
    text = html.unescape(page)
    match = HEADLINE_RE.search(text) or DESCRIPTION_RE.search(text)
    if not match:
        raise ValueError("could not find the 'N requests — X GW' headline on the page")
    requests_count = int(match.group(1).replace(",", ""))
    capacity_gw = float(match.group(2).replace(",", "")) * TO_GW[match.group(3).upper()]
    return requests_count, round(capacity_gw, 2)


def read_previous():
    """Previous figures {market: (requests, capacity)}, used for the day-to-day checks."""
    if not OUTPUT.exists():
        return {}
    with OUTPUT.open(newline="") as f:
        rows = list(csv.reader(f))
    if rows and rows[0] and rows[0][0] == "market":
        rows = rows[1:]
    return {r[0]: (r[1], r[2]) for r in rows if len(r) >= 3}


def check_figures(rows, previous):
    """Return a list of problems with the new figures (empty if they look right)."""
    problems = []
    found = [r[0] for r in rows]
    if sorted(found) != sorted(MARKETS):
        problems.append(f"expected markets {MARKETS}, got {found}")
    for market, count, gw in rows:
        count, gw = int(count), float(gw)
        if count <= 0 or gw <= 0:
            problems.append(f"{market}: {count} requests, {gw} GW (must both be above zero)")
            continue
        low, high = GW_PER_REQUEST
        if not low <= gw / count <= high:
            problems.append(f"{market}: {gw / count:.3f} GW per request is outside {low}-{high}")

    old = {m: (int(c), float(g)) for m, (c, g) in previous.items() if c.isdigit()}
    if old and not ALLOW_BIG_CHANGE:
        def change(new, prev):
            return abs(new - prev) / prev if prev else 0
        for market, count, gw in rows:
            if market in old:
                for label, new, prev in (("requests", int(count), old[market][0]), ("GW", float(gw), old[market][1])):
                    if change(new, prev) > MAX_MARKET_CHANGE:
                        problems.append(f"{market} {label}: {prev} -> {new} is a {change(new, prev):.0%} change")
        for i, label in ((0, "requests"), (1, "GW")):
            new_total = sum(float(r[i + 1]) for r in rows if r[0] in old)
            old_total = sum(old[r[0]][i] for r in rows if r[0] in old)
            if change(new_total, old_total) > MAX_TOTAL_CHANGE:
                problems.append(f"total {label}: {old_total:g} -> {new_total:g} is a {change(new_total, old_total):.0%} change")
    return problems


def write_csv(rows):
    """Write to a temporary file first, then swap it in, so the CSV is never left half-written."""
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUTPUT.with_suffix(".csv.tmp")
    with tmp.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        writer.writerows(rows)
    os.replace(tmp, OUTPUT)


def main():
    rows, failures = [], []
    for market in MARKETS:
        url = BASE_URL.format(market)
        try:
            count, gw = parse(fetch(url))
            rows.append([market, str(count), f"{gw:.2f}"])
            print(f"{market}: {count} requests, {gw:.2f} GW")
        except Exception as exc:
            failures.append(market)
            print(f"ERROR {market}: {exc}", file=sys.stderr)
        time.sleep(2)  # be polite to the site

    if failures:
        sys.exit(f"Could not read: {', '.join(failures)}. Kept the last good CSV.")

    try:
        previous = read_previous()
    except Exception as exc:
        print(f"Could not read the previous CSV ({exc}); skipping comparisons", file=sys.stderr)
        previous = {}

    problems = check_figures(rows, previous)
    if problems:
        for p in problems:
            print(f"CHECK FAILED {p}", file=sys.stderr)
        sys.exit("New figures failed the sanity checks. Kept the last good CSV.")

    today = datetime.datetime.now(TIME_ZONE).date().isoformat()
    write_csv([r + [today] for r in rows])
    print(f"Wrote {OUTPUT}")


if __name__ == "__main__":
    main()
