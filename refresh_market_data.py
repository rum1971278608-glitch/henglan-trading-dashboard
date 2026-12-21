#!/usr/bin/env python3
"""Refresh full-market A-share snapshots plus index, sentiment and stock names."""

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

BASE_URL = "https://fuyao.aicubes.cn"
INDEX_CODES = ["000001.SH", "399001.SZ", "399006.SZ"]
INDEX_PATH = "/api/a-share-index/prices/snapshot"
STOCKS_PATH = "/api/a-share/prices/snapshot"
TICKERS_PATH = "/api/meta/tickers/list"
LIMIT_UP_PATH = "/api/a-share/special-data/limit-up-statistics"
PAGE_SIZE = int(os.environ.get("A_SHARE_PAGE_SIZE", "500"))
MAX_RETRIES = 3
SOURCE_LABEL = "同花顺金融数据 API"


def api_get(path, params, api_key):
    query = urllib.parse.urlencode(params)
    url = f"{BASE_URL}{path}?{query}" if query else f"{BASE_URL}{path}"
    request = urllib.request.Request(
        url,
        headers={"X-api-key": api_key, "Accept": "application/json",
                 "User-Agent": "HenglanTradingDashboard/2.1"},
        method="GET",
    )
    last_error = None
    for attempt in range(MAX_RETRIES):
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                body = response.read().decode("utf-8")
                status = response.status
            payload = json.loads(body)
            if status != 200 or not isinstance(payload, dict) or payload.get("code") != 0:
                raise RuntimeError(
                    f"{path}: API error: {json.dumps(payload, ensure_ascii=False)[:600]}"
                )
            return payload
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            last_error = RuntimeError(f"{path}: HTTP {exc.code}: {detail[:400]}")
            if exc.code not in (429, 500, 502, 503, 504):
                raise last_error from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_error = RuntimeError(f"{path}: {exc}")
        if attempt < MAX_RETRIES - 1:
            time.sleep(2 ** attempt)
    raise last_error or RuntimeError(f"{path}: request failed")


def fetch_all_a_shares(api_key):
    if PAGE_SIZE < 1 or PAGE_SIZE > 1000:
        raise RuntimeError("A_SHARE_PAGE_SIZE must be between 1 and 1000")
    rows, seen = [], set()
    expected_total = None
    offset = page_count = 0
    while True:
        payload = api_get(STOCKS_PATH, {"limit": PAGE_SIZE, "offset": offset}, api_key)
        data = payload.get("data") or {}
        items = data.get("item") or []
        if not isinstance(items, list):
            raise RuntimeError(f"Invalid item list at offset={offset}")
        total = data.get("total")
        if total is not None:
            total = int(total)
            if expected_total is None:
                expected_total = total
            elif expected_total != total:
                raise RuntimeError(
                    f"Market universe changed during pagination: {expected_total} -> {total}"
                )
        for item in items:
            if not isinstance(item, dict) or not item.get("thscode"):
                continue
            code = item["thscode"]
            if code in seen:
                raise RuntimeError(f"Duplicate stock in paginated result: {code}")
            seen.add(code)
            rows.append(item)
        page_count += 1
        print(f"Fetched page {page_count}: {len(items)} rows; total collected={len(rows)}")
        if expected_total is not None and len(rows) >= expected_total:
            break
        if len(items) < PAGE_SIZE:
            break
        offset += len(items)
    if not rows:
        raise RuntimeError("Full-market snapshot returned zero stocks")
    if expected_total is not None and len(rows) != expected_total:
        raise RuntimeError(
            f"Incomplete full-market snapshot: collected {len(rows)} of {expected_total}"
        )
    rows.sort(key=lambda x: x["thscode"])
    return rows, expected_total, page_count


def fetch_stock_names(api_key):
    """Fetch the official A-share ticker directory and return code -> name."""
    names = {}
    offset = page_count = 0
    limit = 10000
    while True:
        params = {
            "asset_type": "a-share",
            "exchange": "SH,SZ,BJ",
            "limit": limit,
            "offset": offset,
        }
        payload = api_get(TICKERS_PATH, params, api_key)
        data = payload.get("data") or {}
        items = data.get("item") or []
        if not isinstance(items, list):
            raise RuntimeError(f"Invalid ticker directory item list at offset={offset}")
        for item in items:
            if not isinstance(item, dict):
                continue
            code = item.get("thscode")
            name = item.get("name")
            if code and name:
                names[str(code)] = str(name)
        page_count += 1
        total = data.get("total")
        print(f"Fetched ticker directory page {page_count}: {len(items)} rows")
        if total is not None and len(names) >= int(total):
            break
        if len(items) < limit:
            break
        offset += len(items)
    if not names:
        raise RuntimeError("Ticker directory returned no stock names")
    return names, page_count


def main():
    api_key = os.environ.get("HITHINK_FINANCE_API_KEY")
    if not api_key:
        raise RuntimeError("Missing GitHub Actions secret HITHINK_FINANCE_API_KEY")

    stocks, universe_total, page_count = fetch_all_a_shares(api_key)
    names, name_pages = fetch_stock_names(api_key)
    matched = 0
    for item in stocks:
        name = names.get(str(item.get("thscode", "")))
        if name:
            item["name"] = name
            matched += 1
    if matched == 0:
        raise RuntimeError("No stock names matched the full-market snapshot")

    index_response = api_get(
        INDEX_PATH, {"thscodes": ",".join(INDEX_CODES)}, api_key
    )
    index_data = index_response.get("data") or {}
    index_items = index_data.get("item") or []
    indices = {
        item.get("thscode"): item for item in index_items
        if isinstance(item, dict) and item.get("thscode")
    }
    missing = [code for code in INDEX_CODES if code not in indices]
    if missing:
        raise RuntimeError(f"Index API response missing codes: {missing}")

    sh_turnover = indices["000001.SH"].get("turnover")
    sz_turnover = indices["399001.SZ"].get("turnover")
    total_turnover = (
        float(sh_turnover) + float(sz_turnover)
        if sh_turnover is not None and sz_turnover is not None else None
    )

    stats = stats_error = stats_request_id = None
    try:
        stats_response = api_get(LIMIT_UP_PATH, {}, api_key)
        stats = stats_response.get("data")
        stats_request_id = stats_response.get("request_id")
        if not isinstance(stats, dict):
            raise RuntimeError("Limit-up statistics response data is not an object")
    except Exception as exc:
        stats_error = str(exc)
        print(f"WARNING: limit-up statistics unavailable: {stats_error}", file=sys.stderr)

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    os.makedirs("data", exist_ok=True)
    stocks_result = {
        "status": "ok",
        "source": SOURCE_LABEL,
        "updated_at": now,
        "universe_total": universe_total if universe_total is not None else len(stocks),
        "returned_count": len(stocks),
        "page_count": page_count,
        "name_directory_count": len(names),
        "name_directory_pages": name_pages,
        "name_matched_count": matched,
        "fields_note": (
            "Snapshot fields are limited to those returned by the provider; "
            "official ticker names are merged by thscode."
        ),
        "items": stocks,
    }
    with open("data/stocks.json.tmp", "w", encoding="utf-8") as f:
        json.dump(stocks_result, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    os.replace("data/stocks.json.tmp", "data/stocks.json")

    market_result = {
        "status": "ok",
        "source": SOURCE_LABEL,
        "updated_at": now,
        "indices": indices,
        "market": {
            "turnover_sh": sh_turnover,
            "turnover_sz": sz_turnover,
            "turnover_total": total_turnover,
            "turnover_unit": "CNY",
        },
        "sentiment_stats": stats,
        "sentiment_error": stats_error,
        "universe": {
            "total": stocks_result["universe_total"],
            "returned": len(stocks),
            "coverage_pct": round(
                len(stocks) / stocks_result["universe_total"] * 100, 2
            ) if stocks_result["universe_total"] else None,
            "pages": page_count,
            "file": "data/stocks.json",
        },
        "request_ids": {
            "indices": index_response.get("request_id"),
            "limit_up": stats_request_id,
        },
    }
    with open("data/market.json.tmp", "w", encoding="utf-8") as f:
        json.dump(market_result, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace("data/market.json.tmp", "data/market.json")

    print("Full-market A-share snapshot refreshed.")
    print(f"Universe: {stocks_result['universe_total']}; returned: {len(stocks)}")
    print(f"Name directory: {len(names)}; matched: {matched}; pages: {name_pages}")
    print(f"Coverage: {market_result['universe']['coverage_pct']}%; pages: {page_count}")
    print("Stock file: data/stocks.json")
    print("Index and sentiment data:", "available" if stats is not None else "partial")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
