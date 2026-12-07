#!/usr/bin/env python3
"""
Compile interconnection queue totals per power market from interconnection.fyi.

For each market it loads https://www.interconnection.fyi/?market=<MARKET>,
reads the headline "N requests — X GW" and writes one row per market:

    market,requests,capacity_gw,data_as_of
    CAISO,343,102.09,2026-12-02
    ...

data_as_of is the date these figures last changed on the site: the first daily
check that saw the current numbers. If the site hasn't changed since the 2nd,
a check on the 5th still reports the 2nd. The site doesn't publish a real
"last updated" date (its badge is worked out from today's date in the
browser), so a change in the figures is the most reliable sign of new data.

Uses only the Python standard library, so no installs are needed.
"""

import csv
import datetime
import html
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

MARKETS = ["CAISO", "ERCOT", "ISO-NE", "MISO", "NYISO", "PJM", "Southeast", "SPP", "West"]
BASE_URL = "https://www.interconnection.fyi/?market={}"
OUTPUT = Path(__file__).resolve().parent.parent / "data" / "market_stats.csv"
HEADER = ["market", "requests", "capacity_gw", "data_as_of"]
TIME_ZONE = ZoneInfo("America/Denver")  # whose calendar day counts as "today"
USER_AGENT = "interconnection-market-stats/1.1 (daily GitHub Action, used with permission)"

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
    """Previous figures {market: (requests, capacity)} and their data_as_of date, if any."""
    if not OUTPUT.exists():
        return {}, None
    with OUTPUT.open(newline="") as f:
        rows = list(csv.reader(f))
    if rows and rows[0] and rows[0][0] == "market":
        rows = rows[1:]
    figures = {r[0]: (r[1], r[2]) for r in rows if len(r) >= 3}
    dates = {r[3] for r in rows if len(r) >= 4 and r[3]}
    return figures, (dates.pop() if len(dates) == 1 else None)


def last_commit_date():
    """Date of the last commit that changed the CSV (used once, for files made before data_as_of existed)."""
    try:
        out = subprocess.run(
            ["git", "log", "-1", "--format=%cI", "--", str(OUTPUT)],
            capture_output=True, text=True, check=True, cwd=OUTPUT.parent,
        ).stdout.strip()
        return datetime.datetime.fromisoformat(out).astimezone(TIME_ZONE).date().isoformat() if out else None
    except Exception:
        return None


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
        # Keep yesterday's file rather than publishing an incomplete one
        sys.exit(f"Failed for: {', '.join(failures)}. CSV not updated.")

    today = datetime.datetime.now(TIME_ZONE).date().isoformat()
    previous, previous_date = read_previous()
    unchanged = previous == {r[0]: (r[1], r[2]) for r in rows}
    if not unchanged:
        data_as_of = today
        print(f"Figures changed: data as of {data_as_of}")
    else:
        data_as_of = previous_date or last_commit_date() or today
        print(f"Figures unchanged: still data as of {data_as_of}")

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        writer.writerows(r + [data_as_of] for r in rows)
    print(f"Wrote {OUTPUT}")


if __name__ == "__main__":
    main()
