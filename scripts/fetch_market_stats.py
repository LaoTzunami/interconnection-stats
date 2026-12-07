name: Update market stats

on:
  schedule:
    - cron: "17 12 * * *"   # every day at 12:17 UTC (5:17 AM Mountain Standard Time)
  workflow_dispatch:         # adds a "Run workflow" button on the Actions tab
    inputs:
      allow_big_change:
        description: "Allow a big change (only if you've checked the site and the new numbers are right)"
        type: boolean
        default: false

permissions:
  contents: write            # lets the workflow commit the updated CSV

jobs:
  update:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Fetch market numbers
        run: python scripts/fetch_market_stats.py
        env:
          ALLOW_BIG_CHANGE: ${{ inputs.allow_big_change }}

      - name: Commit CSV if it changed
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "41898299+github-actions[bot]@users.noreply.github.com"
          git add data/market_stats.csv
          if git diff --cached --quiet; then
            echo "No changes today."
          else
            git commit -m "Update market stats $(date -u +%Y-%m-%d)"
            git push
          fi
