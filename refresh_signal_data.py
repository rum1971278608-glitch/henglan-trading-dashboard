#!/usr/bin/env python3
"""衡澜综合信号引擎：全市场行情、主线成分、财务、竞价、公告。"""
import json, math, os, sys
from datetime import datetime, timezone

DATA = "data"


def load(name, default):
    try:
        with open(f"{DATA}/{name}.json", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save(name, obj):
    os.makedirs(DATA, exist_ok=True)
    path = f"{DATA}/{name}.json"
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    os.replace(path + ".tmp", path)


def num(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def clamp(value, low=0, high=100):
    return max(low, min(high, value))


def ranks(rows, key):
    values = sorted(
        (num(row.get(key)), row.get("thscode"))
        for row in rows
        if num(row.get(key)) is not None
    )
    count = len(values)
    return {
        code: 100 * index / max(1, count - 1)
        for index, (_, code) in enumerate(values)
    }


def market_score(row, price_rank, turnover_rank):
    pct = num(row.get("price_change_ratio_pct"))
    high = num(row.get("high_price"))
    low = num(row.get("low_price"))
    last = num(row.get("last_price"))
    opening = num(row.get("open_price"))

    strength = clamp(50 + (pct or 0) * 7)
    position = 50
    hold = 50
    if None not in (high, low, last) and high > low:
        position = clamp((last - low) / (high - low) * 100)
    if opening and last is not None:
        hold = clamp(50 + (last / opening - 1) * 800)

    return round(
        0.35 * strength
        + 0.25 * price_rank
        + 0.20 * turnover_rank
        + 0.12 * position
        + 0.08 * hold,
        1,
    )


def main():
    stock_data = load("stocks", {})
    research_data = load("research", {})
    theme_data = load("themes", {})
    news_data = load("news", {})

    stocks = [
        row for row in (stock_data.get("items") or [])
        if row.get("thscode")
    ]
    if not stocks:
        raise RuntimeError("data/stocks.json缺失或为空")

    price_ranks = ranks(stocks, "price_change_ratio_pct")
    turnover_ranks = ranks(stocks, "turnover")

    research = {
        row.get("thscode"): row
        for row in (research_data.get("candidates") or [])
        if row.get("thscode")
    }

    notices = {}
    for row in research_data.get("notices") or []:
        code = row.get("thscode")
        if code:
            notices.setdefault(code, []).append(row)

    theme_map = {}
    for theme in theme_data.get("items") or []:
        for code in theme.get("member_codes") or []:
            theme_map.setdefault(code, []).append(theme)

    positive_words = [
        "预增", "大幅增长", "扭亏为盈", "中标", "重大合同",
        "回购", "增持", "订单", "获批", "涨价", "项目落地",
    ]
    negative_words = [
        "预减", "预亏", "亏损", "减持", "解禁", "立案",
        "处罚", "诉讼", "仲裁", "退市", "债务逾期", "监管警示",
    ]

    output = []
    for stock in stocks:
        code = stock["thscode"]
        research_row = research.get(code, {})
        fundamental = research_row.get("fundamental") or {}
        fundamental_score = num(fundamental.get("score"))
        auction_score = num(research_row.get("auction_score"))

        themes = sorted(
            theme_map.get(code, []),
            key=lambda item: (
                num(item.get("score"))
                if num(item.get("score")) is not None else -1
            ),
            reverse=True,
        )
        theme_score = num(themes[0].get("score")) if themes else None

        notice_items = notices.get(code, [])
        notice_text = " ".join(
            str(item.get("title", "")) + " " + str(item.get("summary", ""))
            for item in notice_items
        )
        positive_tags = [word for word in positive_words if word in notice_text]
        risk_tags = [word for word in negative_words if word in notice_text]
        notice_score = (
            clamp(50 + len(positive_tags) * 12 - len(risk_tags) * 18)
            if notice_items else None
        )

        market = market_score(
            stock,
            price_ranks.get(code, 50),
            turnover_ranks.get(code, 50),
        )

        components = [
            (market, 35),
            (theme_score, 25),
            (fundamental_score, 20),
            (auction_score, 10),
            (notice_score, 10),
        ]
        available = [(value, weight) for value, weight in components
                     if value is not None]
        total_score = (
            round(
                sum(value * weight for value, weight in available)
                / sum(weight for _, weight in available),
                1,
            )
            if available else None
        )

        pct = num(stock.get("price_change_ratio_pct"))
        turnover = num(stock.get("turnover")) or 0
        risks = []
        if pct is not None and pct < -5:
            risks.append("当日跌幅较大")
        if turnover < 30_000_000:
            risks.append("成交额偏低")
        if risk_tags:
            risks.append("公告风险词：" + "、".join(risk_tags))

        reasons = []
        if pct is not None and pct >= 5:
            reasons.append("个股涨幅居前")
        if turnover_ranks.get(code, 0) >= 85:
            reasons.append("成交额排名靠前")
        if themes:
            reasons.append("强势板块：" + str(themes[0].get("name", "")))
        if positive_tags:
            reasons.append("公告催化：" + "、".join(positive_tags))
        if fundamental_score is not None and fundamental_score >= 65:
            reasons.append("基本面评分较强")

        output.append({
            "thscode": code,
            "name": stock.get("name"),
            "snapshot": stock,
            "total_score": total_score,
            "components": {
                "market": market,
                "theme": theme_score,
                "fundamental": fundamental_score,
                "auction": auction_score,
                "notice": notice_score,
            },
            "coverage": {
                "theme": bool(themes),
                "fundamental": fundamental_score is not None,
                "auction": auction_score is not None,
                "notice": bool(notice_items),
            },
            "themes": [
                {
                    "name": theme.get("name"),
                    "type": theme.get("type"),
                    "score": theme.get("score"),
                    "change_pct": theme.get("change_pct"),
                }
                for theme in themes[:5]
            ],
            "notice_count": len(notice_items),
            "positive_tags": positive_tags,
            "risk_tags": risk_tags,
            "reasons": reasons,
            "risks": risks,
        })

    # 先保留全市场综合排名前300，再把研究模块候选股全部并入。
    # 这样财务、竞价、公告数据不会因综合排名暂时靠后而从页面消失。
    output.sort(
        key=lambda row: (
            row["total_score"]
            if row["total_score"] is not None else -1
        ),
        reverse=True,
    )
    market_top = output[:300]
    market_top_codes = {row["thscode"] for row in market_top}
    research_rows = [
        row for row in output
        if row["thscode"] in research
    ]
    merged = {row["thscode"]: row for row in market_top}
    for row in research_rows:
        merged[row["thscode"]] = row

    display_rows = list(merged.values())
    display_rows.sort(
        key=lambda row: (
            row["total_score"]
            if row["total_score"] is not None else -1
        ),
        reverse=True,
    )

    result = {
        "status": "ok",
        "source": "同花顺现有数据接口·衡澜综合信号引擎",
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "universe_total": len(stocks),
        "ranked_count": len(output),
        "display_count": len(display_rows),
        "market_top_count": len(market_top),
        "research_included_count": len(research_rows),
        "research_added_outside_top": sum(
            1 for row in research_rows
            if row["thscode"] not in market_top_codes
        ),
        "scoring_weights": {
            "market": 35,
            "theme": 25,
            "fundamental": 20,
            "auction": 10,
            "notice": 10,
        },
        "data_updated_at": {
            "stocks": stock_data.get("updated_at"),
            "research": research_data.get("updated_at"),
            "themes": theme_data.get("updated_at"),
            "news": news_data.get("updated_at"),
        },
        "coverage": {
            "theme_memberships": len(theme_map),
            "fundamental_candidates": len(research),
            "notice_stocks": len(notices),
            "auction_records": len(
                (research_data.get("auction") or {}).get("items") or []
            ),
        },
        "limitations": [
            "页面展示全市场综合排名前300只，并额外纳入研究模块全部候选股；合并后按综合分重新排序。",
            "财务与竞价数据目前仅覆盖研究模块候选股；缺失项不按0计，综合分按可用权重归一。",
            "主线映射只使用已取得的真实板块成分代码，不将全市场候选股伪装成板块成分。",
            "公告关键词仅为线索分类，必须核验原文；评分不是买卖信号。",
            "行情为接口快照，非逐笔实时；定时刷新受GitHub Actions调度影响。",
        ],
        "items": display_rows,
    }

    save("signals", result)
    print(
        "Signal engine complete: "
        f"universe={len(stocks)}, "
        f"market_top={len(market_top)}, "
        f"research_included={len(research_rows)}, "
        f"research_added={result['research_added_outside_top']}, "
        f"displayed={len(display_rows)}, "
        f"theme_members={len(theme_map)}"
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("ERROR:", error, file=sys.stderr)
        sys.exit(1)
