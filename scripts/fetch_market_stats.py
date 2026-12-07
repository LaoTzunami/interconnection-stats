#!/usr/bin/env python3
"""
Compile interconnection queue totals per power market from interconnection.fyi.

For each market it loads https://www.interconnection.fyi/?market=<MARKET>,
reads the headline "N requests — X GW" and writes one row per market:

    market,requests,capacity_gw
    CAISO,346,102.24
    ...

Uses only the Python standard library, so no installs are needed.
"""

import csv
import html
import re
import sys
import time
import urllib.request
from pathlib import Path

MARKETS = ["CAISO", "ERCOT", "ISO-NE", "MISO", "NYISO", "PJM", "Southeast", "SPP", "West"]
BASE_URL = "https://www.interconnection.fyi/?market={}"
OUTPUT = Path(__file__).resolve().parent.parent / "data" / "market_stats.csv"
INCLUDE_HEADER = True  # set to False for rows only, exactly like the original paste
USER_AGENT = "interconnection-market-stats/1.0 (daily GitHub Action, used with permission)"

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


def main():
    rows, failures = [], []
    for market in MARKETS:
        url = BASE_URL.format(market)
        try:
            count, gw = parse(fetch(url))
            rows.append([market, count, f"{gw:.2f}"])
            print(f"{market}: {count} requests, {gw:.2f} GW")
        except Exception as exc:
            failures.append(market)
            print(f"ERROR {market}: {exc}", file=sys.stderr)
        time.sleep(2)  # be polite to the site

    if failures:
        # Keep yesterday's file rather than publishing an incomplete one
        sys.exit(f"Failed for: {', '.join(failures)}. CSV not updated.")

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("w", newline="") as f:
        writer = csv.writer(f)
        if INCLUDE_HEADER:
            writer.writerow(["market", "requests", "capacity_gw"])
        writer.writerows(rows)
    print(f"Wrote {OUTPUT}")


if __name__ == "__main__":
    main()
