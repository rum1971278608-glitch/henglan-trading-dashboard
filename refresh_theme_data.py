#!/usr/bin/env python3
"""衡澜板块引擎：全目录行情 + 全市场个股反查成分股 + 跨交易日持续性。"""
import json, os, sys, time, urllib.parse, urllib.request, urllib.error
from datetime import datetime, timezone, timedelta

BASE = "https://fuyao.aicubes.cn"
KEY = os.getenv("HITHINK_FINANCE_API_KEY", "").strip()
CACHE = "data/theme_cache.json"
OUT = "data/themes.json"
BATCH = min(100, max(1, int(os.getenv("THEME_REVERSE_BATCH", "100"))))
SLEEP = max(0.0, float(os.getenv("THEME_API_SLEEP", "0.2")))
MAX_BATCHES = max(1, int(os.getenv("THEME_MAX_REVERSE_BATCHES", "1000")))
CN_TZ = timezone(timedelta(hours=8))


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save(path, value):
    os.makedirs("data", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    os.replace(tmp, path)


def valid_stock_code(code):
    code = str(code or "").strip().upper()
    return len(code) == 9 and code[:6].isdigit() and code[6:] in (".SH", ".SZ", ".BJ")


def api(path, params):
    req = urllib.request.Request(
        BASE + path + "?" + urllib.parse.urlencode(params),
        headers={"X-api-key": KEY, "Accept": "application/json", "User-Agent": "HenglanThemes/4"}
    )
    last = None
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=45) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, dict) or payload.get("code") != 0:
                raise RuntimeError("API业务错误: " + str(payload.get("code") if isinstance(payload, dict) else "invalid"))
            return payload.get("data") or {}
        except urllib.error.HTTPError as exc:
            last = RuntimeError(f"HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:180]}")
            if exc.code not in (429, 500, 502, 503, 504):
                raise last
            time.sleep(min(45, 2 ** attempt * 3))
        except Exception as exc:
            last = exc
            if attempt < 4:
                time.sleep(min(20, 2 ** attempt))
    raise last or RuntimeError("API请求失败")


def number(value):
    try:
        value = float(value)
        return value if value == value and abs(value) != float("inf") else None
    except (TypeError, ValueError):
        return None


def main():
    if not KEY:
        raise RuntimeError("缺少 HITHINK_FINANCE_API_KEY")

    stocks = load("data/stocks.json", {}).get("items") or []
    stock_by = {}
    for item in stocks:
        code = str(item.get("thscode") or "").strip().upper()
        if valid_stock_code(code):
            stock_by[code] = item
    stock_codes = sorted(stock_by)
    if not stock_codes:
        raise RuntimeError("data/stocks.json 中没有有效A股代码")

    cache = load(CACHE, {"members": {}, "history": {}, "errors": {}})
    cache.setdefault("members", {})
    cache.setdefault("history", {})
    cache.setdefault("errors", {})

    catalog = []
    for tag in ("industry", "cn_concept"):
        data = api("/api/a-share-index/catalog/ths-index-list", {"tag": tag})
        for item in data.get("item") or []:
            code = str(item.get("thscode") or "").strip().upper()
            if code:
                catalog.append({"thscode": code, "name": item.get("name"), "type": tag})
        time.sleep(SLEEP)
    catalog_by = {item["thscode"]: item for item in catalog}
    catalog_codes = set(catalog_by)

    # 官方反查接口每次最多100只股票；约56次请求即可扫描当前全市场。
    reverse = cache.get("stock_memberships") or {}
    if not reverse:
        # 兼容旧版逐板块缓存，迁移已有成分关系。
        for sector_code, record in (cache.get("members") or {}).items():
            for stock_code in record.get("codes") or []:
                reverse.setdefault(stock_code, [])
                if sector_code not in reverse[stock_code]:
                    reverse[stock_code].append(sector_code)

    today = datetime.now(CN_TZ).strftime("%Y-%m-%d")
    scan = cache.get("membership_scan") or {}
    if scan.get("date") != today:
        scan = {"date": today, "scanned_codes": [], "failed_batches": []}
    scanned = set(scan.get("scanned_codes") or [])
    pending = [code for code in stock_codes if code not in scanned]
    refreshed_stocks = 0
    failed_batches = []
    processed_batches = 0

    for offset in range(0, len(pending), BATCH):
        if processed_batches >= MAX_BATCHES:
            break
        batch = pending[offset:offset + BATCH]
        try:
            data = api("/api/a-share-index/constituents/ths-index-list-by-stock", {
                "thscode": ",".join(batch)
            })
            returned_map = {}
            for row in data.get("item") or []:
                stock_code = str(row.get("thscode") or "").strip().upper()
                if stock_code:
                    returned_map[stock_code] = row.get("index_list") or []

            # 仅将接口确实返回的股票标记为已扫描；缺失项留到下一轮。
            for stock_code in batch:
                if stock_code not in returned_map:
                    continue
                memberships = []
                for relation in returned_map[stock_code]:
                    sector_code = str(relation.get("thscode") or "").strip().upper()
                    if sector_code in catalog_codes and sector_code not in memberships:
                        memberships.append(sector_code)
                reverse[stock_code] = memberships
                scanned.add(stock_code)
                refreshed_stocks += 1
            processed_batches += 1
            time.sleep(SLEEP)
        except Exception as exc:
            failed_batches.append({
                "first": batch[0], "last": batch[-1], "error": str(exc)[:180]
            })
            time.sleep(SLEEP)

    scan["scanned_codes"] = sorted(scanned)
    scan["failed_batches"] = failed_batches[-30:]
    scan["total_codes"] = len(stock_codes)
    scan["scanned_count"] = len(scanned)
    scan["pending_count"] = max(0, len(stock_codes) - len(scanned))
    scan["complete"] = scan["pending_count"] == 0
    cache["membership_scan"] = scan
    cache["stock_memberships"] = reverse

    # 由个股反查结果反向汇总每个板块的完整成分列表。
    sector_members = {code: set() for code in catalog_codes}
    for stock_code, sector_codes in reverse.items():
        if stock_code not in stock_by:
            continue
        for sector_code in sector_codes or []:
            if sector_code in sector_members:
                sector_members[sector_code].add(stock_code)

    member_updated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for sector_code in catalog_codes:
        members = sorted(sector_members[sector_code])
        cache["members"][sector_code] = {
            "codes": members,
            "count": len(members),
            "status": "ok" if scan["complete"] else "partial",
            "updated_at": member_updated_at,
            "source": "ths-index-list-by-stock"
        }

    # 全部710个左右板块的行情仍使用批量快照接口。
    snaps = {}
    codes = [item["thscode"] for item in catalog]
    for start in range(0, len(codes), 80):
        batch = codes[start:start + 80]
        data = api("/api/a-share-index/prices/snapshot", {"thscodes": ",".join(batch)})
        for item in data.get("item") or []:
            code = item.get("thscode")
            if code:
                snaps[code] = item
        time.sleep(SLEEP)

    day = today
    daily = {}
    rows = []
    for meta in catalog:
        code = meta["thscode"]
        snap = snaps.get(code, {})
        pct = number(snap.get("price_change_ratio_pct"))
        turnover = number(snap.get("turnover"))
        member = cache["members"].get(code, {})
        members = member.get("codes") or []
        changes = [number(stock_by.get(stock_code, {}).get("price_change_ratio_pct")) for stock_code in members]
        valid = [value for value in changes if value is not None]
        adv = sum(value > 0 for value in valid)
        dec = sum(value < 0 for value in valid)
        flat = sum(value == 0 for value in valid)
        breadth = round(100 * adv / len(valid), 2) if valid else None
        avg_change = round(sum(valid) / len(valid), 3) if valid else None
        member_turnover = sum(number(stock_by.get(stock_code, {}).get("turnover")) or 0 for stock_code in members)

        parts = []
        if pct is not None:
            parts.append((max(0, min(100, 50 + pct * 7)), .45))
        if breadth is not None:
            parts.append((breadth, .35))
        if avg_change is not None:
            parts.append((max(0, min(100, 50 + avg_change * 7)), .20))
        score = round(sum(v * w for v, w in parts) / sum(w for _, w in parts), 2) if parts else None

        daily[code] = {"date": day, "score": score, "change_pct": pct, "breadth_pct": breadth}
        rows.append({
            "thscode": code, "name": meta.get("name"), "type": meta["type"],
            "change_pct": pct, "turnover": turnover, "snapshot": snap,
            "score": score, "member_codes": members, "constituent_count": len(members),
            "members_updated_at": member.get("updated_at"),
            "advancers": adv, "decliners": dec, "unchanged": flat,
            "breadth_pct": breadth, "breadth_sample_count": len(valid),
            "member_avg_change_pct": avg_change, "member_turnover": member_turnover,
            "member_coverage": len(valid), "member_status": member.get("status", "pending")
        })

    cache["history"][day] = daily
    dates = sorted(cache["history"])
    for row in rows:
        series = [cache["history"][date].get(row["thscode"], {}).get("score") for date in dates]
        valid = [value for value in series if value is not None]
        row["history_days"] = len(valid)
        row["persistence_5d"] = round(sum(valid[-5:]) / len(valid[-5:]), 1) if len(valid) >= 5 else None
        row["persistence_10d"] = round(sum(valid[-10:]) / len(valid[-10:]), 1) if len(valid) >= 10 else None
        row["persistence_20d"] = round(sum(valid[-20:]) / len(valid[-20:]), 1) if len(valid) >= 20 else None
        p5, breadth = row["persistence_5d"], row["breadth_pct"]
        if row["score"] is not None and row["score"] >= 75 and breadth is not None and breadth >= 60 and p5 is not None and p5 >= 65:
            row["role"] = "主线候选"
        elif row["score"] is not None and row["score"] >= 65:
            row["role"] = "强势板块"
        elif row["score"] is not None and row["score"] >= 50:
            row["role"] = "轮动观察"
        else:
            row["role"] = "弱势/退潮观察"
        row["role_confidence"] = (
            "高" if row["history_days"] >= 10 and row["member_status"] == "ok"
            else "中" if row["member_coverage"] >= 10 else "低"
        )
        row["role_note"] = "规则标签；成分关系来自全市场批量反查；历史不足时不判断持续主线，非投资建议"

    cache["history"] = {date: cache["history"][date] for date in dates[-60:]}
    rows.sort(key=lambda item: item["score"] if item["score"] is not None else -1, reverse=True)

    result = {
        "status": "ok" if scan["complete"] and not failed_batches else "partial",
        "source": "同花顺金融数据API",
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "industry_count": sum(item["type"] == "industry" for item in rows),
        "concept_count": sum(item["type"] == "cn_concept" for item in rows),
        "catalog_count": len(rows),
        "member_cache_count": sum(1 for item in rows if item["member_status"] == "ok"),
        "member_coverage_pct": round(100 * scan["scanned_count"] / max(1, scan["total_codes"]), 2),
        "member_board_coverage_pct": 100.0 if scan["complete"] else round(
            100 * sum(1 for item in rows if item["member_status"] == "ok") / max(1, len(rows)), 2
        ),
        "members_refreshed_this_run": refreshed_stocks,
        "member_batch": BATCH,
        "membership_source": "个股反查行业/板块接口；每次最多100只A股，反向汇总全目录板块成分",
        "membership_scan": {
            "date": scan["date"], "total_stocks": scan["total_codes"],
            "scanned_stocks": scan["scanned_count"], "pending_stocks": scan["pending_count"],
            "complete": scan["complete"], "failed_batches": len(failed_batches)
        },
        "history_days": len(cache["history"]),
        "breadth_calculated": sum(1 for item in rows if item["breadth_pct"] is not None),
        "items": rows,
        "limitations": [
            "成分股由官方个股反查接口按每批最多100只全市场扫描，再反向汇总到行业和概念板块。",
            "首次或每日扫描可能分多轮完成；未扫描股票沿用上次缓存，不冒充已核验。",
            "上涨宽度、成员平均涨幅和成交额由真实成分关系及全市场行情快照计算。",
            "5/10/20日持续性仅在不同自然交易日形成独立快照后显示；历史不足时为空。",
            "板块角色为规则观察标签，不代表公认龙头或买入信号。"
        ],
        "errors": failed_batches[:30]
    }

    save(OUT, result)
    save(CACHE, cache)
    print(
        f"themes catalog={len(rows)} stocks_scanned={scan['scanned_count']}/{scan['total_codes']} "
        f"boards={result['member_cache_count']}/{len(rows)} refreshed_stocks={refreshed_stocks} "
        f"pending={scan['pending_count']} complete={scan['complete']}"
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("ERROR:", exc, file=sys.stderr)
        sys.exit(1)
