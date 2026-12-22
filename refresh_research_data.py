#!/usr/bin/env python3
"""衡澜基本面引擎：全市场财务/公告轮转、真实字段评分、风险标签与覆盖审计。"""
import json, os, sys, time, urllib.parse, urllib.request, urllib.error
from datetime import datetime, timezone, timedelta

BASE = "https://fuyao.aicubes.cn"
KEY = os.environ.get("HITHINK_FINANCE_API_KEY", "").strip()
DATA = "data"
CACHE = f"{DATA}/research_cache.json"
OUT = f"{DATA}/research.json"
BATCH = max(1, int(os.getenv("RESEARCH_BATCH", "40")))
NOTICE_BATCH = max(1, int(os.getenv("NOTICE_BATCH", "40")))
SLEEP = max(0.0, float(os.getenv("RESEARCH_API_SLEEP", "0.25")))
FRESH_HOURS = max(1, int(os.getenv("FUNDAMENTAL_FRESH_HOURS", "24")))
NOTICE_HOURS = max(1, int(os.getenv("NOTICE_FRESH_HOURS", "2")))
TZ_CN = timezone(timedelta(hours=8))


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save(path, value):
    os.makedirs(DATA, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    os.replace(tmp, path)


def api(path, params):
    req = urllib.request.Request(
        BASE + path + "?" + urllib.parse.urlencode(params),
        headers={"X-api-key": KEY, "Accept": "application/json", "User-Agent": "HenglanResearch/4"}
    )
    last = None
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=40) as response:
                obj = json.loads(response.read().decode("utf-8"))
            if not isinstance(obj, dict) or obj.get("code") != 0:
                raise RuntimeError("API业务错误: " + str(obj.get("code") if isinstance(obj, dict) else "invalid"))
            return obj.get("data") or {}
        except urllib.error.HTTPError as exc:
            last = RuntimeError(f"HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:180]}")
            if exc.code not in (429, 500, 502, 503, 504):
                raise last
            time.sleep(min(45, 2 ** attempt * 2))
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


def current_report_period():
    now = datetime.now(TZ_CN)
    if now.month >= 11:
        return f"{now.year}-3"
    if now.month >= 9:
        return f"{now.year}-2"
    if now.month >= 5:
        return f"{now.year}-1"
    return f"{now.year - 1}-4"


def parse_indicators(data):
    result = {}
    for ability in data.get("abilities") or []:
        for item in ability.get("indicators") or []:
            key = item.get("index_id")
            if key:
                result[key] = number(item.get("value"))
    return result


def score_band(value, levels):
    if value is None:
        return None
    for threshold, score in levels:
        if value >= threshold:
            return score
    return 0


def grade(ind):
    # 字段ID严格采用官方接口契约；百分比字段按百分数值解释。
    groups = {
        "growth": [
            ("operating_income_yoy_growth_ratio", [(30,100),(15,85),(0,65),(-10,35)]),
            ("operating_profit_yoy_growth_ratio", [(30,100),(15,85),(0,65),(-10,35)]),
            ("net_profit_yoy_growth_ratio", [(30,100),(15,85),(0,65),(-10,35)]),
            ("total_assets_growth_ratio", [(20,85),(5,65),(0,50),(-10,25)])
        ],
        "profitability": [
            ("sale_gross_margin", [(40,100),(25,85),(15,65),(5,40)]),
            ("sale_net_interest_ratio", [(20,100),(10,80),(5,60),(0,35)]),
            ("total_assets_net_ratio", [(10,90),(5,70),(2,45),(0,20)]),
            ("index_weighted_avg_roe", [(20,100),(15,90),(8,70),(3,45),(0,20)]),
            ("index_deduct_weighted_avg_roe", [(20,100),(15,90),(8,70),(3,45),(0,20)])
        ],
        "solvency": [
            ("current_ratio", [(2,100),(1.5,85),(1,65),(.8,35)]),
            ("quick_ratio", [(1.5,100),(1,85),(.7,60),(.5,35)]),
            ("cash_ratio", [(100,100),(50,80),(20,55),(0,25)]),
            ("earned_interest_multiple", [(10,100),(5,85),(2,60),(1,35)]),
            ("assets_debt_ratio", [])  # 单独反向计分
        ],
        "operation": [
            ("total_assets_turnover_ratio", [(1,100),(.7,80),(.4,60),(.2,35)]),
            ("inventory_turnover_ratio", [(12,100),(8,80),(4,60),(2,35)]),
            ("current_assets_turnover_ratio", [(2,100),(1.2,80),(.7,60),(.3,35)]),
            ("receive_account_turnover_ratio", [(12,100),(8,80),(4,60),(2,35)]),
            ("long_term_debt_equity_ratio", [])  # 作为杠杆风险提示，不混入营运分
        ],
        "cash_flow": [
            ("net_profit_cash_content", [(120,100),(100,90),(70,75),(30,50),(0,25)]),
            ("cash_operating_index", [(1,100),(.5,85),(.2,65),(0,50),(-.2,20)]),
            ("operating_cash_flow_net_divide_income", [(20,100),(10,80),(5,60),(0,30)]),
            ("operating_cash_net_yoy_growth_ratio", [(30,100),(10,80),(0,60),(-10,30)]),
            ("cash_meet_invest_ratio", [(1.5,100),(1,85),(.7,65),(.4,35)])
        ]
    }
    scores, coverage = {}, {}
    for dimension, fields in groups.items():
        values = []
        for key, levels in fields:
            value = ind.get(key)
            if value is None or key == "long_term_debt_equity_ratio":
                continue
            if key == "assets_debt_ratio":
                score = 100 if value < 30 else 85 if value < 40 else 65 if value < 60 else 30 if value < 75 else 0
            else:
                score = score_band(value, levels)
            if score is not None:
                values.append(score)
        scores[dimension] = round(sum(values) / len(values), 1) if values else None
        coverage[dimension] = len(values)

    weights = {"growth":25, "profitability":25, "solvency":15, "operation":15, "cash_flow":20}
    valid = [(scores[key], weight) for key, weight in weights.items() if scores[key] is not None]
    total = round(sum(value * weight for value, weight in valid) / sum(weight for _, weight in valid), 1) if valid else None

    risks = []
    revenue = ind.get("operating_income_yoy_growth_ratio")
    profit = ind.get("net_profit_yoy_growth_ratio")
    operating_profit = ind.get("operating_profit_yoy_growth_ratio")
    cash_content = ind.get("net_profit_cash_content")
    debt = ind.get("assets_debt_ratio")
    if revenue is not None and profit is not None and revenue > 10 and profit < -10:
        risks.append("收入增长但净利润同比明显下滑")
    if profit is not None and profit > 10 and cash_content is not None and cash_content < 30:
        risks.append("净利润增长但现金含量偏低")
    if revenue is not None and operating_profit is not None and revenue > 10 and operating_profit < -10:
        risks.append("收入增长但营业利润同比下滑")
    if debt is not None and debt >= 75:
        risks.append("资产负债率偏高（需结合行业判断）")
    if ind.get("current_ratio") is not None and ind["current_ratio"] < 1:
        risks.append("流动比率低于1")
    if ind.get("quick_ratio") is not None and ind["quick_ratio"] < .7:
        risks.append("速动比率偏低")
    if cash_content is not None and cash_content < 0:
        risks.append("净利润现金含量为负")
    if ind.get("cash_operating_index") is not None and ind["cash_operating_index"] < 0:
        risks.append("现金营运指数为负")
    if ind.get("index_weighted_avg_roe") is not None and ind["index_weighted_avg_roe"] < 0:
        risks.append("加权ROE为负")

    valid_count = sum(coverage.values())
    possible_count = sum(len(v) for v in groups.values()) - 1
    return {
        "score": total,
        "dimensions": scores,
        "dimension_coverage": coverage,
        "indicator_coverage_count": valid_count,
        "indicator_coverage_pct": round(100 * valid_count / max(1, possible_count), 1),
        "risk_flags": risks
    }


def classify_notice(title):
    text = title or ""
    positive = ["预增","大幅增长","扭亏为盈","中标","重大合同","回购","增持","订单","获批","涨价","项目落地","股权激励"]
    negative = ["预减","预亏","亏损","减持","解禁","立案","处罚","诉讼","仲裁","退市","债务逾期","监管警示","问询函"]
    return [x for x in positive if x in text], [x for x in negative if x in text]


def rotate(rows, cursor, batch):
    if not rows:
        return [], 0
    start = cursor % len(rows)
    selected = (rows + rows)[start:start + min(batch, len(rows))]
    return selected, (start + len(selected)) % len(rows)


def main():
    if not KEY:
        raise RuntimeError("缺少 HITHINK_FINANCE_API_KEY")
    stocks = load(f"{DATA}/stocks.json", {}).get("items") or []
    stocks = sorted([x for x in stocks if x.get("thscode")], key=lambda x: x["thscode"])
    if not stocks:
        raise RuntimeError("data/stocks.json为空")

    cache = load(CACHE, {"fundamentals":{}, "notices":{}, "fund_cursor":0, "notice_cursor":0})
    cache.setdefault("fundamentals", {})
    cache.setdefault("notices", {})
    now = time.time()
    report = current_report_period()
    errors = []

    fund_rows, cache["fund_cursor"] = rotate(stocks, int(cache.get("fund_cursor", 0)), BATCH)
    notice_rows, cache["notice_cursor"] = rotate(stocks, int(cache.get("notice_cursor", 0)), NOTICE_BATCH)
    refreshed_f = refreshed_n = 0

    for row in fund_rows:
        code = row["thscode"]
        old = cache["fundamentals"].get(code, {})
        if old.get("report") == report and now - old.get("ts", 0) < FRESH_HOURS * 3600 and "indicators" in old:
            continue
        try:
            raw = api("/api/a-share/financials/indicators", {"thscode":code, "report":report})
            indicators = parse_indicators(raw)
            result = grade(indicators)
            cache["fundamentals"][code] = {
                "report":report, "indicators":indicators, **result, "status":"ok",
                "ts":now, "updated_at":datetime.now(timezone.utc).isoformat(timespec="seconds")
            }
            refreshed_f += 1
            time.sleep(SLEEP)
        except Exception as exc:
            if old.get("indicators"):
                cache["fundamentals"][code] = {**old, "status":"stale", "last_error":str(exc)[:220], "last_attempt_ts":now}
            else:
                cache["fundamentals"][code] = {
                    "report":report, "status":"error", "error":str(exc)[:220],
                    "ts":now, "indicators":{}, "score":None
                }
            errors.append("财务 " + code + ": " + str(exc)[:150])

    for row in notice_rows:
        code = row["thscode"]
        old = cache["notices"].get(code, {})
        if now - old.get("ts", 0) < NOTICE_HOURS * 3600 and "items" in old:
            continue
        try:
            raw = api("/api/news/notice/list", {"thscode":code, "ctime":"0", "limit":20, "classify":"all"})
            items = []
            for item in (raw.get("items") or [])[:12]:
                positive, negative = classify_notice(item.get("title", ""))
                items.append({
                    **item, "positive_tags":positive, "risk_tags":negative,
                    "classification_method":"title_keyword_assist"
                })
            cache["notices"][code] = {
                "items":items, "status":"ok", "ts":now,
                "updated_at":datetime.now(timezone.utc).isoformat(timespec="seconds")
            }
            refreshed_n += 1
            time.sleep(SLEEP)
        except Exception as exc:
            if old.get("items"):
                cache["notices"][code] = {**old, "status":"stale", "last_error":str(exc)[:220], "last_attempt_ts":now}
            else:
                cache["notices"][code] = {"items":[], "status":"error", "error":str(exc)[:220], "ts":now}
            errors.append("公告 " + code + ": " + str(exc)[:150])

    fund_map = cache["fundamentals"]
    notice_map = cache["notices"]
    candidates, notices = [], []
    for row in stocks:
        code = row["thscode"]
        fundamental = fund_map.get(code)
        if fundamental:
            score = fundamental.get("score")
            candidates.append({
                "thscode":code, "snapshot":row, "fundamental":fundamental,
                "market_score":round(max(0, min(100, 50 + (number(row.get("price_change_ratio_pct")) or 0) * 7)), 1),
                "total_score":score, "auction_score":None, "auction":None
            })
        notice = notice_map.get(code, {})
        for item in notice.get("items", []):
            notices.append({"thscode":code, "name":row.get("name"), **item})

    fund_ok = sum(1 for item in fund_map.values() if item.get("status") == "ok" and item.get("report") == report)
    notice_ok = sum(1 for item in notice_map.values() if item.get("status") == "ok")
    fund_errors = sum(1 for item in fund_map.values() if item.get("status") == "error")
    fund_stale = sum(1 for item in fund_map.values() if item.get("status") == "stale")
    notice_errors = sum(1 for item in notice_map.values() if item.get("status") == "error")
    dimensions = ["growth","profitability","solvency","operation","cash_flow"]

    result = {
        "status":"ok" if not errors else "partial",
        "source":"同花顺金融数据API",
        "updated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "universe_total":len(stocks), "report_period":report,
        "candidate_count":len(candidates), "candidates":candidates, "notices":notices,
        "coverage":{
            "fundamentals_cached":len(fund_map), "fundamentals_ok":fund_ok,
            "fundamentals_pct":round(100 * fund_ok / len(stocks), 2),
            "fundamentals_error":fund_errors, "fundamentals_stale":fund_stale,
            "notices_cached":len(notice_map), "notices_ok":notice_ok,
            "notices_pct":round(100 * notice_ok / len(stocks), 2),
            "notices_error":notice_errors,
            "fundamentals_refreshed_this_run":refreshed_f,
            "notices_refreshed_this_run":refreshed_n,
            "fundamental_batch":BATCH, "notice_batch":NOTICE_BATCH
        },
        "rotation":{
            "fundamental_cursor":cache["fund_cursor"], "notice_cursor":cache["notice_cursor"]
        },
        "fundamentals":[{
            "thscode":item["thscode"],
            "score":(item.get("fundamental") or {}).get("score"),
            "report":report,
            "status":(item.get("fundamental") or {}).get("status"),
            "dimensions":(item.get("fundamental") or {}).get("dimensions", {}),
            "dimension_coverage":(item.get("fundamental") or {}).get("dimension_coverage", {}),
            "indicator_coverage_pct":(item.get("fundamental") or {}).get("indicator_coverage_pct"),
            "risk_flags":(item.get("fundamental") or {}).get("risk_flags", []),
            "indicators":(item.get("fundamental") or {}).get("indicators", {})
        } for item in candidates],
        "auction":{"status":"disabled_pending_next_phase","stage":None,"items":[]},
        "scoring":{
            "dimensions":dimensions,
            "weights":{"growth":25,"profitability":25,"solvency":15,"operation":15,"cash_flow":20},
            "missing":"缺失指标不按0计；维度按有效指标计算；总分按有效维度权重归一",
            "field_contract":"官方financial-indicators字段ID",
            "notice":"标题关键词仅作辅助线索，必须核验公告原文"
        },
        "limitations":[
            "财务与公告按全市场轮转采集；覆盖率由真实成功返回数量计算，非全市场一次性覆盖。",
            "本版本修正了营业收入、营业利润、净利润同比增长率字段ID，避免旧字段名导致成长风险识别失真。",
            "不同申万/同花顺行业的财务结构差异明显；资产负债率等指标必须结合行业，不能跨行业简单排名。",
            "公告关键词仅为辅助线索，不代表公告事实或利好利空结论。",
            "本模块当前为财务指标体检；三张报表多期趋势、同比/环比拆分及行业分位将在下一阶段接入。",
            "竞价采集暂时关闭，待基本面、主线、隔夜模块完善后单独开发。"
        ],
        "errors":errors[:50]
    }
    save(OUT, result)
    save(CACHE, cache)
    print(
        f"research universe={len(stocks)} fund_ok={fund_ok}/{len(stocks)} "
        f"notice_ok={notice_ok}/{len(stocks)} refreshed={refreshed_f}/{refreshed_n} "
        f"errors={len(errors)} report={report}"
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("ERROR:", exc, file=sys.stderr)
        sys.exit(1)
