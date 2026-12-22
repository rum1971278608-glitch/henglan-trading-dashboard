#!/usr/bin/env python3
"""衡澜全市场财务与公告轮转采集。数据缺失不补零，API限额由环境变量控制。"""
import json, os, sys, time, urllib.parse, urllib.request, urllib.error
from datetime import datetime, timezone, timedelta

BASE="https://fuyao.aicubes.cn"; KEY=os.environ.get("HITHINK_FINANCE_API_KEY","").strip()
DATA="data"; CACHE=f"{DATA}/research_cache.json"; OUT=f"{DATA}/research.json"
BATCH=max(1,int(os.getenv("RESEARCH_BATCH","40")))
NOTICE_BATCH=max(1,int(os.getenv("NOTICE_BATCH","40")))
SLEEP=max(0,float(os.getenv("RESEARCH_API_SLEEP","0.25")))
FRESH_HOURS=max(1,int(os.getenv("FUNDAMENTAL_FRESH_HOURS","24")))
NOTICE_HOURS=max(1,int(os.getenv("NOTICE_FRESH_HOURS","2")))

def load(p,d):
    try:
        with open(p,encoding="utf-8") as f:return json.load(f)
    except Exception:return d
def save(p,x):
    os.makedirs(DATA,exist_ok=True); t=p+".tmp"
    with open(t,"w",encoding="utf-8") as f:json.dump(x,f,ensure_ascii=False,separators=(",",":"));f.write("\n")
    os.replace(t,p)
def api(path,params):
    url=BASE+path+"?"+urllib.parse.urlencode(params)
    req=urllib.request.Request(url,headers={"X-api-key":KEY,"Accept":"application/json","User-Agent":"HenglanResearch/3"})
    last=None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req,timeout=35) as r: obj=json.loads(r.read().decode())
            if not isinstance(obj,dict) or obj.get("code")!=0: raise RuntimeError(f"API code={obj.get('code') if isinstance(obj,dict) else 'invalid'}")
            return obj.get("data") or {}
        except urllib.error.HTTPError as e:
            detail=e.read().decode("utf-8","replace")[:180];last=RuntimeError(f"HTTP {e.code}: {detail}")
            if e.code not in (429,500,502,503,504):raise last
            time.sleep(min(30,2**attempt*2))
        except Exception as e:last=e;time.sleep(min(15,2**attempt))
    raise last or RuntimeError("API failed")
def number(v):
    try:
        x=float(v);return x if x==x and abs(x)!=float("inf") else None
    except (TypeError,ValueError):return None
def period():
    now=datetime.now(timezone(timedelta(hours=8)))
    if now.month>=11:return f"{now.year}-3"
    if now.month>=9:return f"{now.year}-2"
    if now.month>=5:return f"{now.year}-1"
    return f"{now.year-1}-4"
def parse(data):
    out={}
    for ability in data.get("abilities") or []:
        for item in ability.get("indicators") or []:
            key=item.get("index_id")
            if key:out[key]=number(item.get("value"))
    return out
def band(v,levels):
    if v is None:return None
    for threshold,score in levels:
        if v>=threshold:return score
    return 0
def grade(ind):
    # 每项只用API返回的真实指标ID；按可用指标分别汇总五大能力。
    groups={
      "growth":[("calculate_operating_income_yoy_growth_ratio",[(30,100),(15,85),(0,65),(-10,35)]),
                ("calculate_operating_profit_yoy_growth_ratio",[(30,100),(15,85),(0,65),(-10,35)]),
                ("calculate_parent_holder_net_profit_yoy_growth_ratio",[(30,100),(15,85),(0,65),(-10,35)]),
                ("total_assets_growth_ratio",[(20,85),(5,65),(0,50),(-10,25)])],
      "profitability":[("sale_gross_margin",[(40,100),(25,85),(15,65),(5,40)]),
                ("sale_net_interest_ratio",[(20,100),(10,80),(5,60),(0,35)]),
                ("index_weighted_avg_roe",[(20,100),(15,90),(8,70),(3,45),(0,20)]),
                ("index_deduct_weighted_avg_roe",[(20,100),(15,90),(8,70),(3,45),(0,20)]),
                ("total_assets_net_ratio",[(10,90),(5,70),(2,45),(0,20)])],
      "solvency":[("current_ratio",[(2,100),(1.5,85),(1,65),(0.8,35)]),
                ("quick_ratio",[(1.5,100),(1,85),(0.7,60),(0.5,35)]),
                ("cash_ratio",[(100,100),(50,80),(20,55),(0,25)]),
                ("earned_interest_multiple",[(10,100),(5,85),(2,60),(1,35)]),
                ("assets_debt_ratio",[(0,100),(40,90),(60,65),(75,30)])],
      "operation":[("total_assets_turnover_ratio",[(1,100),(.7,80),(.4,60),(.2,35)]),
                ("inventory_turnover_ratio",[(12,100),(8,80),(4,60),(2,35)]),
                ("current_assets_turnover_ratio",[(2,100),(1.2,80),(.7,60),(.3,35)]),
                ("receive_account_turnover_ratio",[(12,100),(8,80),(4,60),(2,35)])],
      "cash_flow":[("net_profit_cash_content",[(120,100),(100,90),(70,75),(30,50),(0,25)]),
                ("cash_operating_index",[(1,100),(.5,85),(.2,65),(0,50),(-.2,20)]),
                ("operating_cash_flow_net_divide_income",[(20,100),(10,80),(5,60),(0,30)]),
                ("operating_cash_net_yoy_growth_ratio",[(30,100),(10,80),(0,60),(-10,30)]),
                ("cash_meet_invest_ratio",[(1.5,100),(1,85),(.7,65),(.4,35)])]
    }
    # 负债率越低越好，单独反向处理
    scores={}; coverage={}
    for name,items in groups.items():
        vals=[]
        for key,levels in items:
            v=ind.get(key)
            if v is None:continue
            if key=="assets_debt_ratio":
                s=100 if v<30 else 85 if v<40 else 65 if v<60 else 30 if v<75 else 0
            else:s=band(v,levels)
            if s is not None:vals.append(s)
        scores[name]=round(sum(vals)/len(vals),1) if vals else None
        coverage[name]=len(vals)
    valid=[(scores[k],w) for k,w in {"growth":25,"profitability":25,"solvency":15,"operation":15,"cash_flow":20}.items() if scores[k] is not None]
    total=round(sum(v*w for v,w in valid)/sum(w for _,w in valid),1) if valid else None
    risks=[]
    rev=ind.get("calculate_operating_income_yoy_growth_ratio");profit=ind.get("calculate_parent_holder_net_profit_yoy_growth_ratio")
    cash=ind.get("net_profit_cash_content");debt=ind.get("assets_debt_ratio")
    if rev is not None and profit is not None and rev>10 and profit<-10:risks.append("收入增长但净利润明显下滑")
    if profit is not None and profit>10 and cash is not None and cash<30:risks.append("利润增长但现金含量偏低")
    if debt is not None and debt>=75:risks.append("资产负债率偏高")
    if ind.get("current_ratio") is not None and ind["current_ratio"]<1:risks.append("流动比率低于1")
    if ind.get("quick_ratio") is not None and ind["quick_ratio"]<.7:risks.append("速动比率偏低")
    return {"score":total,"dimensions":scores,"dimension_coverage":coverage,"risk_flags":risks}
def notice_class(title):
    t=title or ""
    pos=["预增","大幅增长","扭亏为盈","中标","重大合同","回购","增持","订单","获批","涨价","项目落地","股权激励"]
    neg=["预减","预亏","亏损","减持","解禁","立案","处罚","诉讼","仲裁","退市","债务逾期","监管警示","问询函"]
    p=[w for w in pos if w in t];n=[w for w in neg if w in t]
    return p,n
def rotate(rows,cursor,batch):
    if not rows:return [],0
    start=cursor%len(rows);picked=(rows+rows)[start:start+min(batch,len(rows))]
    return picked,(start+len(picked))%len(rows)
def main():
    if not KEY:raise RuntimeError("缺少 HITHINK_FINANCE_API_KEY")
    stocks=load(f"{DATA}/stocks.json",{}).get("items") or []
    stocks=sorted([x for x in stocks if x.get("thscode")],key=lambda x:x["thscode"])
    if not stocks:raise RuntimeError("data/stocks.json为空")
    cache=load(CACHE,{"fundamentals":{},"notices":{},"fund_cursor":0,"notice_cursor":0})
    cache.setdefault("fundamentals",{});cache.setdefault("notices",{})
    now=time.time();rp=period();errors=[]
    frows,cache["fund_cursor"]=rotate(stocks,int(cache.get("fund_cursor",0)),BATCH)
    nrows,cache["notice_cursor"]=rotate(stocks,int(cache.get("notice_cursor",0)),NOTICE_BATCH)
    refreshed_f=refreshed_n=0
    for row in frows:
        code=row["thscode"];old=cache["fundamentals"].get(code,{})
        if old.get("report")==rp and now-old.get("ts",0)<FRESH_HOURS*3600 and "indicators" in old:continue
        try:
            raw=api("/api/a-share/financials/indicators",{"thscode":code,"report":rp})
            ind=parse(raw);g=grade(ind)
            cache["fundamentals"][code]={"report":rp,"indicators":ind,**g,"status":"ok","ts":now,"updated_at":datetime.now(timezone.utc).isoformat(timespec="seconds")}
            refreshed_f+=1;time.sleep(SLEEP)
        except Exception as e:
            if old.get("indicators"):
                cache["fundamentals"][code]={**old,"status":"stale","last_error":str(e)[:220],"last_attempt_ts":now}
            else:
                cache["fundamentals"][code]={"report":rp,"status":"error","error":str(e)[:220],"ts":now,"indicators":{},"score":None}
            errors.append("财务 "+code+": "+str(e)[:150])
    for row in nrows:
        code=row["thscode"];old=cache["notices"].get(code,{})
        if now-old.get("ts",0)<NOTICE_HOURS*3600 and "items" in old:continue
        try:
            raw=api("/api/news/notice/list",{"thscode":code,"ctime":"0","limit":20,"classify":"all"})
            data=raw.get("items") or [];items=[]
            for it in data[:12]:
                p,n=notice_class(it.get("title",""))
                items.append({**it,"positive_tags":p,"risk_tags":n,"classification_method":"title_keyword_assist"})
            cache["notices"][code]={"items":items,"status":"ok","ts":now,"updated_at":datetime.now(timezone.utc).isoformat(timespec="seconds")}
            refreshed_n+=1;time.sleep(SLEEP)
        except Exception as e:
            if old.get("items"):
                cache["notices"][code]={**old,"status":"stale","last_error":str(e)[:220],"last_attempt_ts":now}
            else:
                cache["notices"][code]={"items":[],"status":"error","error":str(e)[:220],"ts":now}
            errors.append("公告 "+code+": "+str(e)[:150])
    fund_map=cache["fundamentals"];notice_map=cache["notices"]
    candidates=[];notices=[]
    for row in stocks:
        code=row["thscode"];f=fund_map.get(code)
        if f:
            fs=f.get("score")
            candidates.append({"thscode":code,"snapshot":row,"fundamental":f,
                "market_score":round(max(0,min(100,50+(number(row.get("price_change_ratio_pct")) or 0)*7)),1),
                "total_score":fs,"auction_score":None,"auction":None})
        n=notice_map.get(code,{})
        for item in n.get("items",[]):notices.append({"thscode":code,"name":row.get("name"),**item})
    f_ok=sum(1 for x in fund_map.values() if x.get("status")=="ok" and x.get("report")==rp)
    n_ok=sum(1 for x in notice_map.values() if x.get("status")=="ok")
    result={"status":"ok" if not errors else "partial","source":"同花顺金融数据API","updated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),
      "universe_total":len(stocks),"report_period":rp,"candidate_count":len(candidates),"candidates":candidates,"notices":notices,
      "coverage":{"fundamentals_cached":len(fund_map),"fundamentals_ok":f_ok,"fundamentals_pct":round(100*f_ok/len(stocks),2),"notices_cached":len(notice_map),"notices_ok":n_ok,"notices_pct":round(100*n_ok/len(stocks),2),
        "fundamentals_refreshed_this_run":refreshed_f,"notices_refreshed_this_run":refreshed_n,"fundamental_batch":BATCH,"notice_batch":NOTICE_BATCH},
      "rotation":{"fundamental_cursor":cache["fund_cursor"],"notice_cursor":cache["notice_cursor"]},
      "fundamentals":[{"thscode":x["thscode"],"score":(x.get("fundamental") or {}).get("score"),"report":rp,"status":(x.get("fundamental") or {}).get("status"),"dimensions":(x.get("fundamental") or {}).get("dimensions",{}),"indicators":(x.get("fundamental") or {}).get("indicators",{})} for x in candidates],
      "auction":{"status":"disabled_pending_next_phase","stage":None,"items":[]},
      "scoring":{"dimensions":["growth","profitability","solvency","operation","cash_flow"],"weights":{"growth":25,"profitability":25,"solvency":15,"operation":15,"cash_flow":20},"missing":"不按0计，按有效维度权重归一","notice":"标题关键词辅助识别，必须核验公告原文"},
      "limitations":["财务和公告按全市场轮转采集，覆盖率随运行轮次逐步增加；不承诺单轮覆盖全部股票。","公告关键词仅为辅助线索，不代表公告事实或利好利空结论。","接口未返回的应收账款余额、存货余额等字段不推断。","竞价采集暂时关闭，待基本面、主线、隔夜模块完成后单独开发。"],
      "errors":errors[:50]}
    save(OUT,result);save(CACHE,cache)
    print(f"research universe={len(stocks)} fund_cache={len(fund_map)} fund_ok={f_ok} notices={len(notice_map)} refreshed={refreshed_f}/{refreshed_n} errors={len(errors)}")
if __name__=="__main__":
    try:main()
    except Exception as e:print("ERROR:",e,file=sys.stderr);sys.exit(1)
