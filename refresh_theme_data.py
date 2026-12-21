#!/usr/bin/env python3
# 衡澜模型：同花顺行业/概念板块行情、上涨宽度与龙头候选
import json, os, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone

BASE="https://fuyao.aicubes.cn"
KEY=os.environ.get("HITHINK_FINANCE_API_KEY","")
HEAD={"X-api-key":KEY,"Accept":"application/json","User-Agent":"HenglanTradingDashboard/2.1"}
def api(path, params):
    url=BASE+path+"?"+urllib.parse.urlencode(params)
    req=urllib.request.Request(url,headers=HEAD)
    with urllib.request.urlopen(req,timeout=40) as r: obj=json.loads(r.read().decode("utf-8"))
    if not isinstance(obj,dict) or obj.get("code")!=0:
        raise RuntimeError(f"{path} API错误: {str(obj)[:500]}")
    return obj.get("data") or {}
def num(v):
    try: return float(v) if v is not None else None
    except (TypeError,ValueError): return None
def main():
    if not KEY: raise RuntimeError("缺少 HITHINK_FINANCE_API_KEY")
    os.makedirs("data",exist_ok=True)
    stocks=json.load(open("data/stocks.json",encoding="utf-8")).get("items",[])
    stock_by={x.get("thscode"):x for x in stocks if x.get("thscode")}
    sectors=[]
    for tag,label in [("industry","行业"),("cn_concept","概念")]:
        catalog=api("/api/a-share-index/catalog/ths-index-list",{"tag":tag})
        items=(catalog.get("item") or [])
        print(f"{label}目录: {len(items)}")
        codes=[x.get("thscode") for x in items if x.get("thscode")]
        for start in range(0,len(codes),80):
            batch=codes[start:start+80]
            snap=api("/api/a-share-index/prices/snapshot",{"thscodes":",".join(batch)})
            price_map={x.get("thscode"):x for x in (snap.get("item") or [])}
            for meta in items[start:start+80]:
                code=meta.get("thscode"); p=price_map.get(code,{})
                pct=num(p.get("price_change_ratio_pct"))
                sectors.append({"thscode":code,"name":meta.get("name"),"type":tag,
                    "last_price":p.get("last_price"),"change_pct":pct,
                    "turnover":p.get("turnover"),"snapshot":p})
            time.sleep(0.15)
    # 对行业/概念板块按涨幅排名的前30名计算成分股上涨宽度，避免对所有板块逐个请求造成超额调用。
    ranked=sorted([x for x in sectors if x["change_pct"] is not None],
                  key=lambda x:x["change_pct"],reverse=True)
    for sector in ranked[:30]:
        try:
            data=api("/api/a-share-index/constituents/ths-stock-list",{"thscode":sector["thscode"]})
            members=data.get("item") or []
            changes=[num(stock_by.get(m.get("thscode"),{}).get("price_change_ratio_pct")) for m in members]
            valid=[v for v in changes if v is not None]
            sector["constituent_count"]=len(members)
            sector["advancers"]=sum(v>0 for v in valid)
            sector["breadth_pct"]=round(100*sector["advancers"]/len(valid),2) if valid else None
            sector["breadth_sample_count"]=len(valid)
            sector["score"]=round(0.6*max(0,min(100,(sector["change_pct"]+2)*10))+
                0.4*(sector["breadth_pct"] if sector["breadth_pct"] is not None else 50),2)
        except Exception as e:
            sector["breadth_error"]=str(e)[:180]
            sector["score"]=None
        time.sleep(0.15)
    for x in sectors:
        x.setdefault("score",None)
    result={"status":"ok","source":"同花顺金融数据API","updated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "industry_count":sum(x["type"]=="industry" for x in sectors),
        "concept_count":sum(x["type"]=="cn_concept" for x in sectors),
        "breadth_calculated":sum(x.get("breadth_pct") is not None for x in sectors),
        "breadth_scope":"仅对涨幅靠前30个板块计算；成分股宽度基于当前快照",
        "items":sorted(sectors,key=lambda x:(x.get("score") if x.get("score") is not None else -1),reverse=True),
        "limitations":["板块上涨宽度仅覆盖涨幅靠前30个板块","成分股使用当前成分，不做历史成分回溯",
          "龙头候选不等同市场公认龙头或买入信号","缺少的快照字段保留为空，不补造"]}
    tmp="data/themes.json.tmp"
    with open(tmp,"w",encoding="utf-8") as f: json.dump(result,f,ensure_ascii=False,separators=(",",":")); f.write("\n")
    os.replace(tmp,"data/themes.json")
    print(f"板块刷新完成：行业{result['industry_count']}，概念{result['concept_count']}，计算宽度{result['breadth_calculated']}")
if __name__=="__main__":
    try: main()
    except Exception as e: print("ERROR:",e,file=sys.stderr); sys.exit(1)
