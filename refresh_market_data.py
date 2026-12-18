#!/usr/bin/env python3
"""Fetch a minimal A-share quote snapshot and write data/market.json."""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

BASE_URL = "https://fuyao.aicubes.cn"
API_PATH = "/api/a-share/prices/snapshot"
TICKERS = ["600519.SH"]  # Initial connectivity test; expand after confirming API access.

def main():
    api_key = os.environ.get("HITHINK_FINANCE_API_KEY")
    if not api_key:
        raise RuntimeError("Missing GitHub Actions secret: HITHINK_FINANCE_API_KEY")

    query = urllib.parse.urlencode({"thscodes": ",".join(TICKERS)})
    url = f"{BASE_URL}{API_PATH}?{query}"
    req = urllib.request.Request(
        url,
        headers={
            "X-api-key": api_key,
            "Accept": "application/json",
            "User-Agent": "HenglanTradingDashboard/1.0",
        },
        method="GET",
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            raw = response.read().decode("utf-8")
            http_status = response.status
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"API HTTP error {exc.code}: {detail[:500]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"API connection error: {exc}") from exc

    payload = json.loads(raw)
    if http_status != 200 or payload.get("code") != 0:
        raise RuntimeError(f"API returned unsuccessful response: {json.dumps(payload, ensure_ascii=False)[:1000]}")

    result = {
        "status": "ok",
        "source": "同花顺 API",
        "updated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "tickers": TICKERS,
        "data": payload.get("data"),
        "request_id": payload.get("request_id"),
    }

    os.makedirs("data", exist_ok=True)
    with open("data/market.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print("Market data refreshed successfully.")

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Fail the workflow visibly; do not overwrite the last good data with fake values.
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
