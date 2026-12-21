#!/usr/bin/env python3
# 衡澜模型：A股/公告/异动/港股/美股快讯聚合
import json, os, time, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = "https://fuyao.aicubes.cn"
KEY = os.environ.get("HITHINK_FINANCE_API_KEY", "").strip()
HEADERS = {
    "X-api-key": KEY,
    "Accept": "application/json",
    "User-Agent": "HenglanTradingDashboard/2.2",
}
CATEGORIES = [
    {"id": 21103, "name": "A股"},
    {"id": 34843, "name": "公告"},
    {"id": 21111, "name": "异动"},
    {"id": 21105, "name": "港股"},
    {"id": 21107, "name": "美股"},
]

def request_json(path, params):
    url = BASE + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=35) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict) or payload.get("code") != 0:
        raise RuntimeError(f"API业务错误：{payload.get('code') if isinstance(payload, dict) else 'invalid'}")
    return payload.get("data") or {}

def main():
    if not KEY:
        raise RuntimeError("缺少 HITHINK_FINANCE_API_KEY 环境变量")
    all_items = {}
    category_status = []
    for category in CATEGORIES:
        try:
            data = request_json("/api/news/flash/list", {
                "tag_id": category["id"],
                "seq": "0",
            })
            items = data.get("items") or []
            valid = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                item = dict(item)
                item["category_id"] = category["id"]
                item["category_name"] = category["name"]
                key = str(item.get("id") or item.get("seq") or "")
                if key:
                    all_items[key] = item
                valid.append(item)
            category_status.append({
                "id": category["id"],
                "name": category["name"],
                "status": "ok",
                "count": len(valid),
            })
        except Exception as exc:
            category_status.append({
                "id": category["id"],
                "name": category["name"],
                "status": "error",
                "error": str(exc)[:240],
                "count": 0,
            })
        time.sleep(0.3)

    items = list(all_items.values())
    items.sort(key=lambda x: int(x.get("create_time_ms") or 0), reverse=True)
    success_count = sum(1 for x in category_status if x["status"] == "ok")
    result = {
        "status": "ok" if success_count == len(CATEGORIES) else ("partial" if success_count else "error"),
        "source": "同花顺金融数据API·公开快讯栏目",
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "category_count": len(CATEGORIES),
        "category_status": category_status,
        "item_count": len(items),
        "items": items[:500],
        "scope_note": "聚合公开快讯首屏；不是完整全球行情。美股/港股为资讯栏目，不代表指数实时行情。",
    }
    path = Path("data/news.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"news status={result['status']} items={len(result['items'])} categories_ok={success_count}/{len(CATEGORIES)}")
    for row in category_status:
        print(f"{row['name']}: {row['status']} count={row['count']} {row.get('error','')}")
    if success_count == 0:
        raise RuntimeError("所有快讯栏目均请求失败")
if __name__ == "__main__":
    main()
