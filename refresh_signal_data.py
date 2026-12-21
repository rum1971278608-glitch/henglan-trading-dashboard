#!/usr/bin/env python3
"""衡澜综合信号引擎：全市场行情、主线成分、财务、竞价、公告。"""
import json, math, os, sys
from datetime import datetime, timezone

DATA="data"
def load(name, default):
    try:
        with open(f"{DATA}/{name}.json",encoding="utf-8") as f: return json.load(f)
    except Exception: return default
def save(name,obj):
    os.makedirs(DATA,exist_ok=True); p=f"{DATA}/{name}.json"
    with open(p+".tmp","w",encoding="utf-8") as f:
        json.dump(obj,f,ensure_ascii=False,separators=(",",":")); f.write("\n")
    os.replace(p+".tmp",p)
def num(v):
    try:
        x=float(v); return x if math.isfinite(x) else None
    except (TypeError,ValueError): return None
def clamp(x,lo=0,hi=100): return max(lo,min(hi,x))
def ranks(rows,key):
    vals=sorted((num(x.get(key)),x.get("thscode")) for x in rows if num(x.get(key)) is not None)
    n=len(vals); return {code:100*i/max(1,n-1) for i,(_,code) in enumerate(vals)}
def market_score(x,pr,tr):
    pct=num(x.get("price_change_ratio_pct")); hi=num(x.get("high_price")); lo=num(x.get("low_price"))
    last=num(x.get("last_price")); op=num(x.get("open_price"))
    strength=clamp(50+(pct or 0)*7); position=50; hold=50
    if None not in (hi,lo,last) and hi>lo: position=clamp((last-lo)/(hi-lo)*100)
    if op and last is not None: hold=clamp(50+(last/op-1)*800)
    return round(.35*strength+.25*pr+.20*tr+.12*position+.08*hold,1)
def main():
    sd=load("stocks",{}); rd=load("research",{}); td=load("themes",{}); nd=load("news",{})
    stocks=[x for x in (sd.get("items") or []) if x.get("thscode")]
    if not stocks: raise RuntimeError("data/stocks.json缺失或为空")
    pr=ranks(stocks,"price_change_ratio_pct"); tr=ranks(stocks,"turnover")
    research={x.get("thscode"):x for x in (rd.get("candidates") or []) if x.get("thscode")}
    notices={}
    for x in rd.get("notices") or []:
        if x.get("thscode"): notices.setdefault(x["thscode"],[]).append(x)
    theme_map={}
    for t in td.get("items") or []:
        for code in t.get("member_codes") or []: theme_map.setdefault(code,[]).append(t)
    pos_words=["预增","大幅增长","扭亏为盈","中标","重大合同","回购","增持","订单","获批","涨价","项目落地"]
    neg_words=["预减","预亏","亏损","减持","解禁","立案","处罚","诉讼","仲裁","退市","债务逾期","监管警示"]
    output=[]
    for x in stocks:
        code=x["thscode"]; r=research.get(code,{}); f=r.get("fundamental") or {}
        fs=num(f.get("score")); auc=num(r.get("auction_score"))
        themes=sorted(theme_map.get(code,[]),key=lambda z:num(z.get("score")) if num(z.get("score")) is not None else -1,reverse=True)
        ts=num(themes[0].get("score")) if themes else None
        ni=notices.get(code,[]); text=" ".join(str(z.get("title",""))+" "+str(z.get("summary","")) for z in ni)
        pos=[w for w in pos_words if w in text]; neg=[w for w in neg_words if w in text]
        ns=clamp(50+len(pos)*12-len(neg)*18) if ni else None
        ms=market_score(x,pr.get(code,50),tr.get(code,50))
        parts=[(ms,35),(ts,25),(fs,20),(auc,10),(ns,10)]
        valid=[(v,w) for v,w in parts if v is not None]
        total=round(sum(v*w for v,w in valid)/sum(w for _,w in valid),1) if valid else None
        pct=num(x.get("price_change_ratio_pct")); turnover=num(x.get("turnover")) or 0
        risks=[]
        if pct is not None and pct < -5: risks.append("当日跌幅较大")
        if turnover < 30000000: risks.append("成交额偏低")
        if neg: risks.append("公告风险词："+ "、".join(neg))
        reasons=[]
        if pct is not None and pct>=5: reasons.append("个股涨幅居前")
        if tr.get(code,0)>=85: reasons.append("成交额排名靠前")
        if themes: reasons.append("强势板块："+str(themes[0].get("name","")))
        if pos: reasons.append("公告催化："+ "、".join(pos))
        if fs is not None and fs>=65: reasons.append("基本面评分较强")
        output.append({"thscode":code,"name":x.get("name"),"snapshot":x,"total_score":total,
          "components":{"market":ms,"theme":ts,"fundamental":fs,"auction":auc,"notice":ns},
          "coverage":{"theme":bool(themes),"fundamental":fs is not None,"auction":auc is not None,"notice":bool(ni)},
          "themes":[{"name":t.get("name"),"type":t.get("type"),"score":t.get("score"),"change_pct":t.get("change_pct")} for t in themes[:5]],
          "notice_count":len(ni),"positive_tags":pos,"risk_tags":neg,"reasons":reasons,"risks":risks})
    output.sort(key=lambda z:z["total_score"] if z["total_score"] is not None else -1,reverse=True)
    result={"status":"ok","source":"同花顺现有数据接口·衡澜综合信号引擎",
      "updated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),
      "universe_total":len(stocks),"ranked_count":len(output),"display_count":min(300,len(output)),
      "scoring_weights":{"market":35,"theme":25,"fundamental":20,"auction":10,"notice":10},
      "data_updated_at":{"stocks":sd.get("updated_at"),"research":rd.get("updated_at"),"themes":td.get("updated_at"),"news":nd.get("updated_at")},
      "coverage":{"theme_memberships":len(theme_map),"fundamental_candidates":len(research),"notice_stocks":len(notices),"auction_records":len((rd.get("auction") or {}).get("items") or [])},
      "limitations":["财务与竞价数据目前仅覆盖研究模块候选股；缺失项不按0计，综合分按可用权重归一。",
        "主线映射只使用已取得的真实板块成分代码，不将全市场候选股伪装成板块成分。",
        "公告关键词仅为线索分类，必须核验原文；评分不是买卖信号。",
        "行情为接口快照，非逐笔实时；定时刷新受GitHub Actions调度影响。"],
      "items":output[:300]}
    save("signals",result)
    print(f"Signal engine complete: universe={len(stocks)}, displayed={min(300,len(output))}, theme_members={len(theme_map)}")
if __name__=="__main__":
    try: main()
    except Exception as e: print("ERROR:",e,file=sys.stderr); sys.exit(1)
