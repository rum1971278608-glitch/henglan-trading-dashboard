#!/usr/bin/env python3
"""Fetch A-share index snapshots and limit-up statistics from THS API."""

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

BASE_URL = "https://fuyao.aicubes.cn"
INDEX_CODES = ["000001.SH", "399001.SZ", "399006.SZ"]
LIMIT_UP_PATH = "/api/a-share/special-data/limit-up-statistics"
INDEX_PATH = "/api/a-share-index/prices/snapshot"

# Keep this source file ASCII-only to avoid editor encoding corruption.
SOURCE_LABEL = "\u540c\u82b1\u987a\u91d1\u878d\u6570\u636e API"
TURNOVER_NOTE = (
    "\u4e0a\u8bc1\u7efc\u6307\u4e0e\u6df1\u8bc1\u6210\u6307\u6210\u4ea4\u989d\u4e4b\u548c\uff1b"
    "\u4e0d\u91cd\u590d\u7d2f\u52a0\u521b\u4e1a\u677f\u6307"
)


def api_get(path, params, api_key):
    query = urllib.parse.urlencode(params)
    url = f"{BASE_URL}{path}?{query}" if query else f"{BASE_URL}{path}"
    request = urllib.request.Request(
        url,
        headers={
            "X-api-key": api_key,
            "Accept": "application/json",
            "User-Agent": "HenglanTradingDashboard/1.1",
        },
        method="GET",
    )

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read().decode("utf-8")
            status = response.status
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{path}: HTTP {exc.code}: {detail[:500]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"{path}: connection error: {exc}") from exc

    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{path}: API returned invalid JSON: {body[:500]}") from exc

    if status != 200 or not isinstance(payload, dict) or payload.get("code") != 0:
        raise RuntimeError(
            f"{path}: API returned error: "
            f"{json.dumps(payload, ensure_ascii=False)[:800]}"
        )
    return payload


def main():
    api_key = os.environ.get("HITHINK_FINANCE_API_KEY")
    if not api_key:
        raise RuntimeError("Missing GitHub Actions secret HITHINK_FINANCE_API_KEY")

    # The documented index snapshot endpoint requires comma-separated thscodes.
    index_response = api_get(
        INDEX_PATH, {"thscodes": ",".join(INDEX_CODES)}, api_key
    )
    index_data = index_response.get("data") or {}
    index_items = index_data.get("item") or []
    indices = {
        item.get("thscode"): item
        for item in index_items
        if isinstance(item, dict) and item.get("thscode")
    }

    missing = [code for code in INDEX_CODES if code not in indices]
    if missing:
        raise RuntimeError(f"Index API response missing requested codes: {missing}")

    # Turnover is in CNY. Add the Shanghai and Shenzhen broad indexes only;
    # do not add ChiNext again because it is part of the Shenzhen market.
    sh_turnover = indices["000001.SH"].get("turnover")
    sz_turnover = indices["399001.SZ"].get("turnover")

    try:
        total_turnover = (
            float(sh_turnover) + float(sz_turnover)
            if sh_turnover is not None and sz_turnover is not None
            else None
        )
    except (TypeError, ValueError) as exc:
        raise RuntimeError("Index API returned invalid turnover values") from exc

    # Limit-up statistics are optional; preserve index data if this endpoint fails.
    stats = None
    stats_error = None
    stats_request_id = None
    try:
        stats_response = api_get(LIMIT_UP_PATH, {}, api_key)
        stats = stats_response.get("data")
        stats_request_id = stats_response.get("request_id")
        if not isinstance(stats, dict):
            raise RuntimeError(
                "Limit-up statistics response data is not an object"
            )
    except Exception as exc:
        stats_error = str(exc)
        print(
            f"WARNING: limit-up statistics unavailable: {stats_error}",
            file=sys.stderr,
        )

    result = {
        "status": "ok",
        "source": SOURCE_LABEL,
        "updated_at": datetime.now(timezone.utc)
        .astimezone()
        .isoformat(timespec="seconds"),
        "indices": indices,
        "market": {
            "turnover_sh": sh_turnover,
            "turnover_sz": sz_turnover,
            "turnover_total": total_turnover,
            "turnover_unit": "CNY",
            "turnover_note": TURNOVER_NOTE,
        },
        "sentiment_stats": stats,
        "sentiment_error": stats_error,
        "request_ids": {
            "indices": index_response.get("request_id"),
            "limit_up": stats_request_id,
        },
    }

    os.makedirs("data", exist_ok=True)
    temp_path = "data/market.json.tmp"
    with open(temp_path, "w", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
        file.write("\n")
    os.replace(temp_path, "data/market.json")

    print("Market data refreshed.")
    print("Indexes:", ", ".join(indices.keys()))
    print(
        "Limit-up statistics:",
        "available" if stats is not None else "unavailable",
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
