#!/usr/bin/env python3
"""衡澜模型研究数据层：候选股财务、公告、竞价数据。API Key仅在Actions环境变量中读取。"""
import json, os, time, sys, urllib.parse, urllib.request, urllib.error
from datetime import datetime, timezone, timedelta

BASE="https://fuyao.aicubes.cn"
KEY=os.environ.get("HITHINK_FINANCE_API_KEY","")
DATA="data"
CACHE_PATH=f"{DATA}/research_cache.json"
OUT_PATH=f"{DATA}/research.json"
MAX_CANDIDATES=int(os.environ.get("RESEARCH_CANDIDATES","40"))
AUCTION_LIMIT=int(os.environ.get("RESEARCH_AUCTION_LIMIT","100"))
SLEEP=float(os.environ.get("RESEARCH_API_SLEEP","0.25"))

def read_json(path, default):
    try:
        with open(path,encoding="utf-8") as f: return json.load(f)
    except Exception: return default

def save_json(path,obj):
    os.makedirs(DATA,exist_ok=True)
    tmp=path+".tmp"
    with open(tmp,"w",encoding="utf-8") as f:
        json.dump(obj,f,ensure_ascii=False,separators=(",",":"))
        f.write("\n")
    os.replace(tmp,path)

def api(path,params):
    q=urllib.parse.urlencode(params)
    req=urllib.request.Request(BASE+path+("?"+q if q else ""),headers={
        "X-api-key":KEY,"Accept":"application/json","User-Agent":"HenglanResearch/1.0"
    })
    last=None
    for i in range(3):
        try:
            with urllib.request.urlopen(req,timeout=35) as r: raw=r.read().decode("utf-8")
            obj=json.loads(raw)
            if not isinstance(obj,dict) or obj.get("code")!=0:
                raise RuntimeError(f"{path}: code={obj.get('code')} {obj.get('message','')}")
            return obj
        except urllib.error.HTTPError as e:
            detail=e.read().decode("utf-8","replace")[:250]
            last=RuntimeError(f"{path}: HTTP {e.code} {detail}")
            if e.code not in (429,500,502,503,504): raise last
        except Exception as e: last=e
        if i<2: time.sleep(2**i)
    raise last or RuntimeError(path+" failed")

def num(v):
    try:
        x=float(v)
        return x if x==x and abs(x)!=float("inf") else None
    except (TypeError,ValueError):
        return None

def candidate_score(x):
    pct=num(x.get("price_change_ratio_pct"))
    turnover=num(x.get("turnover"))
    high=num(x.get("high_price")); low=num(x.get("low_price")); last=num(x.get("last_price"))
    op=num(x.get("open_price"))
    # 初筛只作数据排序，不代表龙头判定
    liquidity=min(1.0,max(0.0,(turnover or 0)/1_000_000_000))
    strength=min(1.0,max(0.0,((pct or 0)+2)/12))
    position=0.5
    if None not in (high,low,last) and high>low:
        position=max(0,min(1,(last-low)/(high-low)))
    open_strength=0.5
    if None not in (op,last) and op:
        open_strength=max(0,min(1,0.5+(last/op-1)*8))
    return round(35*strength+25*liquidity+25*position+15*open_strength,2)

def report_period():
    now=datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=8)))
    # 采用最近一个通常已披露的报告期
    if now.month>=11: return f"{now.year}-3"
    if now.month>=9: return f"{now.year}-2"
    if now.month>=5: return f"{now.year}-1"
    return f"{now.year-1}-4"

def parse_indicators(data):
    result={}
    for ability in data.get("abilities") or []:
        for item in ability.get("indicators") or []:
            result[item.get("index_id")]=num(item.get("value"))
    return result

def fundamental_grade(ind):
    # 按接口实际返回的指标ID评分；增长率、ROE、负债率均为百分比。
    fields=[
        ("calculate_operating_income_yoy_growth_ratio",lambda v: 1 if v>15 else .7 if v>0 else .25 if v>-15 else 0),
        ("calculate_parent_holder_net_profit_yoy_growth_ratio",lambda v: 1 if v>20 else .7 if v>0 else .2 if v>-20 else 0),
        ("sale_gross_margin",lambda v: 1 if v>40 else .7 if v>20 else .4 if v>10 else .2),
        ("index_weighted_avg_roe",lambda v: 1 if v>15 else .7 if v>8 else .4 if v>3 else .1 if v>0 else 0),
        # 现金含量接口返回百分数，例如239.45代表239.45%。
        ("net_profit_cash_content",lambda v: 1 if v>100 else .7 if v>70 else .4 if v>30 else .2 if v>0 else 0),
    ]
    scores=[]
    for key,fn in fields:
        v=ind.get(key)
        if v is not None:
            scores.append(fn(v)*20)
    debt=ind.get("assets_debt_ratio")
    if debt is not None:
        scores.append((1 if debt<40 else .7 if debt<60 else .35 if debt<75 else 0)*20)
    return round(sum(scores)/len(scores),1) if scores else None

def notice_tags(title):
    t=title or ""
    positive=["预增","大幅增长","扭亏为盈","中标","重大合同","回购","增持","收购","并购","订单","突破","获批","涨价"]
    negative=["预减","预亏","亏损","减持","解禁","立案","处罚","诉讼","仲裁","退市","风险警示","债务逾期","质押"]
    p=[w for w in positive if w in t]; n=[w for w in negative if w in t]
    return p,n

def main():
    if not KEY:
        raise RuntimeError("缺少 HITHINK_FINANCE_API_KEY")
    stocks=read_json(f"{DATA}/stocks.json",{})
    rows=stocks.get("items") or []
    if not rows:
        raise RuntimeError("data/stocks.json为空，先运行原行情任务")
    rows=[x for x in rows if x.get("thscode")]
    rows.sort(key=lambda x:candidate_score(x),reverse=True)
    candidates=rows[:MAX_CANDIDATES]
    cache=read_json(CACHE_PATH,{"fundamentals":{},"notices":{},"updated":{}})
    cache.setdefault("fundamentals",{})
    cache.setdefault("notices",{})
    period=report_period()
    now=time.time()
    errors=[]
    fundamentals=[]
    for i,x in enumerate(candidates):
        code=x["thscode"]; old=cache["fundamentals"].get(code,{})
        if old.get("report")==period and now-old.get("ts",0)<24*3600 and "indicators" in old:
            # 评分逻辑升级后，用缓存原始指标立即重算，无需等待24小时。
            rec={**old,"score":fundamental_grade(old.get("indicators") or {})}
        else:
            try:
                d=api("/api/a-share/financials/indicators",{"thscode":code,"report":period}).get("data") or {}
                ind=parse_indicators(d)
                rec={"report":period,"indicators":ind,"score":fundamental_grade(ind),"ts":now,"status":"ok"}
                cache["fundamentals"][code]=rec
                time.sleep(SLEEP)
            except Exception as e:
                errors.append(f"财务 {code}: {str(e)[:160]}")
                rec={"report":period,"indicators":{},"score":None,"status":"unavailable","error":str(e)[:160],"ts":now}
        fundamentals.append({"thscode":code,"snapshot":x,"fundamental":rec})
    # 公告仅对当日活跃候选股查首屏，2小时缓存；标题风险/催化词仅作关键词分类
    notices=[]
    for x in candidates:
        code=x["thscode"]; old=cache["notices"].get(code,{})
        if now-old.get("ts",0)<7200 and "items" in old:
            rec=old
        else:
            try:
                d=api("/api/news/notice/list",{"thscode":code,"ctime":"0","limit":20,"classify":"all"}).get("data") or {}
                items=d.get("items") or []
                selected=[]
                for item in items[:5]:
                    p,n=notice_tags(item.get("title",""))
                    selected.append({**item,"positive_tags":p,"risk_tags":n})
                rec={"items":selected,"ts":now,"status":"ok"}
                cache["notices"][code]=rec
                time.sleep(SLEEP)
            except Exception as e:
                errors.append(f"公告 {code}: {str(e)[:160]}")
                rec={"items":[],"ts":now,"status":"unavailable","error":str(e)[:160]}
        for item in rec.get("items",[]):
            notices.append({"thscode":code,"name":x.get("name"),**item})
    # 集合竞价终态：对候选优先股分批，单次最多100；不是盘中逐笔实时
    auction_items=[]; auction_status="not_requested"
    codes=[x["thscode"] for x in candidates[:AUCTION_LIMIT]]
    if codes:
        try:
            for start in range(0,len(codes),100):
                d=api("/api/a-share/auction/snapshot",{"thscodes":",".join(codes[start:start+100]),"stage":"final"}).get("data") or {}
                auction_items.extend(d.get("item") or [])
                time.sleep(SLEEP)
            auction_status="ok"
        except Exception as e:
            auction_status="unavailable"; errors.append("竞价: "+str(e)[:200])
    auction_by={x.get("thscode"):x for x in auction_items}
    output=[]
    for item in fundamentals:
        x=item["snapshot"]; code=item["thscode"]; f=item["fundamental"]
        auc=auction_by.get(code)
        market=candidate_score(x)
        fs=f.get("score")
        a_score=None
        if auc:
            ap=num(auc.get("auction_pct")); ar=num(auc.get("auction_volume_ratio"))
            if ap is not None or ar is not None:
                a_score=min(100,max(0,50+(ap or 0)*4+(ar or 0)*10))
        components=[(market,0.55),(fs,0.30),(a_score,0.15)]
        valid=[(v,w) for v,w in components if v is not None]
        total=round(sum(v*w for v,w in valid)/sum(w for v,w in valid),1) if valid else None
        output.append({"thscode":code,"snapshot":x,"fundamental":f,"auction":auc,
                       "market_score":market,"auction_score":a_score,"total_score":total,
                       "score_note":"市场快照初筛+财务指标+竞价终态；缺失分项不按0计"})
    output.sort(key=lambda z:(z["total_score"] if z["total_score"] is not None else -1),reverse=True)
    result={
      "status":"ok","source":"同花顺金融数据API","updated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),
      "universe_total":len(rows),"candidate_count":len(candidates),"report_period":period,
      "scoring":{"market_snapshot":55,"fundamental":30,"auction_final":15,
                 "fundamental_model_version":"2.0",
                 "note":"财务评分按接口实际指标ID计算，现金含量按百分比阈值计分；这是候选股研究排序，不等同板块主线/龙头判定"},
      "fundamentals":[{"thscode":z["thscode"],"score":z["fundamental"].get("score"),"report":period,"status":z["fundamental"].get("status"),"indicators":z["fundamental"].get("indicators",{})} for z in output],
      "candidates":output,"notices":notices,"auction":{"status":auction_status,"stage":"final","items":auction_items},
      "limitations":["公告仅覆盖候选股，不是全市场逐股公告扫描","竞价为终态快照，不是盘中逐笔实时","当前公开API未向外开放主力资金流与分钟高频序列","隔夜海外指数、商品、汇率尚未接入外部数据源","主线识别需接入行业/概念板块行情与成分股数据"],
      "errors":errors[:30]
    }
    save_json(OUT_PATH,result); save_json(CACHE_PATH,cache)
    print(f"Research refresh complete: candidates={len(output)}, notices={len(notices)}, auction={len(auction_items)}, errors={len(errors)}")

if __name__=="__main__":
    try:
        main()
    except Exception as e:
        print("ERROR:",e,file=sys.stderr); sys.exit(1)
