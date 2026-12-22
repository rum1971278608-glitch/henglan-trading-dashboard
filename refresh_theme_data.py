#!/usr/bin/env python3
"""衡澜板块引擎：全目录行情、成分股轮转缓存、宽度与真实日线持续性。"""
import json,os,sys,time,urllib.parse,urllib.request,urllib.error
from datetime import datetime,timezone,timedelta
BASE="https://fuyao.aicubes.cn";KEY=os.getenv("HITHINK_FINANCE_API_KEY","").strip()
CACHE="data/theme_cache.json";OUT="data/themes.json"
MEMBER_BATCH=max(1,int(os.getenv("THEME_MEMBER_BATCH","35")))
SLEEP=max(0,float(os.getenv("THEME_API_SLEEP","0.2")))
def load(p,d):
 try:
  with open(p,encoding="utf-8") as f:return json.load(f)
 except Exception:return d
def save(p,x):
 os.makedirs("data",exist_ok=True);tmp=p+".tmp"
 with open(tmp,"w",encoding="utf-8") as f:json.dump(x,f,ensure_ascii=False,separators=(",",":"));f.write("\n")
 os.replace(tmp,p)
def api(path,params):
 req=urllib.request.Request(BASE+path+"?"+urllib.parse.urlencode(params),headers={"X-api-key":KEY,"Accept":"application/json","User-Agent":"HenglanThemes/3"})
 last=None
 for i in range(4):
  try:
   with urllib.request.urlopen(req,timeout=40) as r:o=json.loads(r.read().decode())
   if not isinstance(o,dict) or o.get("code")!=0:raise RuntimeError(f"API code {o.get('code') if isinstance(o,dict) else 'invalid'}")
   return o.get("data") or {}
  except urllib.error.HTTPError as e:
   last=RuntimeError(f"HTTP {e.code}: {e.read().decode('utf-8','replace')[:160]}")
   if e.code not in (429,500,502,503,504):raise last
   time.sleep(min(30,2**i*2))
  except Exception as e:last=e;time.sleep(min(15,2**i))
 raise last or RuntimeError("API failed")
def num(x):
 try:
  v=float(x);return v if v==v and abs(v)!=float("inf") else None
 except (TypeError,ValueError):return None
def today():
 return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
def main():
 if not KEY:raise RuntimeError("缺少 HITHINK_FINANCE_API_KEY")
 stocks=load("data/stocks.json",{}).get("items") or []
 stock_by={x.get("thscode"):x for x in stocks if x.get("thscode")}
 cache=load(CACHE,{"members":{},"cursor":0,"history":{},"errors":{}})
 cache.setdefault("members",{});cache.setdefault("history",{});cache.setdefault("errors",{})
 catalog=[]
 for tag,label in [("industry","行业"),("cn_concept","概念")]:
  data=api("/api/a-share-index/catalog/ths-index-list",{"tag":tag})
  for x in data.get("item") or []:
   if x.get("thscode"):catalog.append({**x,"type":tag})
  time.sleep(SLEEP)
 codes=[x["thscode"] for x in catalog]
 # 批量拉取全部710左右板块的行情快照
 snaps={}
 for start in range(0,len(codes),80):
  batch=codes[start:start+80]
  d=api("/api/a-share-index/prices/snapshot",{"thscodes":",".join(batch)})
  for x in d.get("item") or []:snaps[x.get("thscode")]=x
  time.sleep(SLEEP)
 # 成分股接口每个板块单独请求，按持久游标轮转；旧缓存继续参与宽度计算
 start=int(cache.get("cursor",0))%max(1,len(catalog))
 chosen=(catalog+catalog)[start:start+min(MEMBER_BATCH,len(catalog))]
 refreshed=0;errors=[]
 for sector in chosen:
  code=sector["thscode"]
  try:
   d=api("/api/a-share-index/constituents/ths-stock-list",{"thscode":code})
   members=[m.get("thscode") for m in (d.get("item") or []) if m.get("thscode")]
   cache["members"][code]={"codes":members,"count":len(members),"status":"ok","updated_at":datetime.now(timezone.utc).isoformat(timespec="seconds")}
   cache["errors"].pop(code,None);refreshed+=1;time.sleep(SLEEP)
  except Exception as e:
   cache["errors"][code]={"error":str(e)[:180],"at":datetime.now(timezone.utc).isoformat(timespec="seconds")}
 cache["cursor"]=(start+len(chosen))%max(1,len(catalog))
 day=today();daily={}
 rows=[]
 for meta in catalog:
  code=meta["thscode"];snap=snaps.get(code,{})
  pct=num(snap.get("price_change_ratio_pct"));turn=num(snap.get("turnover"))
  member=cache["members"].get(code,{});members=member.get("codes") or []
  changes=[num(stock_by.get(c,{}).get("price_change_ratio_pct")) for c in members]
  valid=[x for x in changes if x is not None]
  adv=sum(x>0 for x in valid);dec=sum(x<0 for x in valid);flat=sum(x==0 for x in valid)
  breadth=round(100*adv/len(valid),2) if valid else None
  # 成分股等权涨幅和成交额均由当前真实快照计算
  avg_change=round(sum(valid)/len(valid),3) if valid else None
  member_turn=sum(num(stock_by.get(c,{}).get("turnover")) or 0 for c in members if c in stock_by)
  # 当日强度：板块涨幅、上涨宽度、成分股平均涨幅；缺项权重剔除
  parts=[]
  if pct is not None:parts.append((max(0,min(100,50+pct*7)),.45))
  if breadth is not None:parts.append((breadth,.35))
  if avg_change is not None:parts.append((max(0,min(100,50+avg_change*7)),.20))
  score=round(sum(v*w for v,w in parts)/sum(w for _,w in parts),2) if parts else None
  daily[code]={"date":day,"score":score,"change_pct":pct,"breadth_pct":breadth}
  rows.append({"thscode":code,"name":meta.get("name"),"type":meta["type"],"change_pct":pct,"turnover":turn,"snapshot":snap,
    "score":score,"member_codes":members,"constituent_count":member.get("count",0),"members_updated_at":member.get("updated_at"),
    "advancers":adv,"decliners":dec,"unchanged":flat,"breadth_pct":breadth,"breadth_sample_count":len(valid),
    "member_avg_change_pct":avg_change,"member_turnover":member_turn,"member_coverage":len(valid),"member_status":member.get("status","pending")})
 # 每个交易日保留一份最新快照；连续运行不会伪造多天历史
 cache["history"][day]=daily
 dates=sorted(cache["history"])
 for row in rows:
  series=[cache["history"][d].get(row["thscode"],{}).get("score") for d in dates]
  valid=[x for x in series if x is not None]
  row["history_days"]=len(valid)
  row["persistence_5d"]=round(sum(valid[-5:])/len(valid[-5:]),1) if len(valid)>=5 else None
  row["persistence_10d"]=round(sum(valid[-10:])/len(valid[-10:]),1) if len(valid)>=10 else None
  row["persistence_20d"]=round(sum(valid[-20:])/len(valid[-20:]),1) if len(valid)>=20 else None
  # 角色为规则观察标签，置信度受成分覆盖和历史长度约束
  p5=row["persistence_5d"];b=row["breadth_pct"]
  if row["score"] is not None and row["score"]>=75 and b is not None and b>=60 and p5 is not None and p5>=65:
   row["role"]="主线候选"
  elif row["score"] is not None and row["score"]>=65:row["role"]="强势板块"
  elif row["score"] is not None and row["score"]>=50:row["role"]="轮动观察"
  else:row["role"]="弱势/退潮观察"
  row["role_confidence"]="高" if row["history_days"]>=10 and row["member_coverage"]>=10 else "中" if row["member_coverage"]>=10 else "低"
  row["role_note"]="规则标签；历史不足时不判断持续主线，非投资建议"
 # 保留最近60个交易日，实际交易日由每天的刷新自然形成
 cache["history"]={d:cache["history"][d] for d in dates[-60:]}
 rows.sort(key=lambda x:(x["score"] if x["score"] is not None else -1),reverse=True)
 result={"status":"ok" if not errors else "partial","source":"同花顺金融数据API","updated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),
  "industry_count":sum(x["type"]=="industry" for x in rows),"concept_count":sum(x["type"]=="cn_concept" for x in rows),
  "catalog_count":len(rows),"member_cache_count":len(cache["members"]),"member_coverage_pct":round(100*sum(1 for x in rows if x["member_codes"])/max(1,len(rows)),2),
  "members_refreshed_this_run":refreshed,"member_batch":MEMBER_BATCH,"member_cursor":cache["cursor"],"history_days":len(cache["history"]),
  "breadth_calculated":sum(1 for x in rows if x["breadth_pct"] is not None),"items":rows,
  "limitations":["板块目录与行情快照覆盖全目录；成分股逐板块轮转缓存，覆盖率随运行轮次增加。","上涨宽度、成员平均涨幅和成交额由已缓存真实成分股及全市场快照计算。","5/10/20日持续性仅在不同自然交易日形成独立日快照后显示；历史不足时为空，不用同日多次刷新伪造。","主线候选/强势/轮动标签是规则观察标签，不代表公认龙头或买入信号。","历史成分未回溯，当前成分变化可能影响历史可比性。"],"errors":errors[:30]}
 save(OUT,result);save(CACHE,cache)
 print(f"themes catalog={len(rows)} members_cached={len(cache['members'])} refreshed={refreshed} history_days={len(cache['history'])}")
if __name__=="__main__":
 try:main()
 except Exception as e:print("ERROR:",e,file=sys.stderr);sys.exit(1)
