#!/usr/bin/env python3
"""衡澜综合选股引擎：市场强度、板块主线、财务质量、公告风险、隔夜催化。"""
import json,math,os,sys
from datetime import datetime,timezone
DATA="data"
def load(n,d):
 try:
  with open(f"{DATA}/{n}.json",encoding="utf-8") as f:return json.load(f)
 except Exception:return d
def save(n,x):
 os.makedirs(DATA,exist_ok=True);p=f"{DATA}/{n}.json"
 with open(p+".tmp","w",encoding="utf-8") as f:json.dump(x,f,ensure_ascii=False,separators=(",",":"));f.write("\n")
 os.replace(p+".tmp",p)
def num(v):
 try:
  x=float(v);return x if math.isfinite(x) else None
 except (TypeError,ValueError):return None
def clamp(v):return max(0,min(100,v))
def percentile(rows,key):
 vals=sorted((num(x.get(key)),x.get("thscode")) for x in rows if num(x.get(key)) is not None)
 n=len(vals);return {code:100*i/max(1,n-1) for i,(_,code) in enumerate(vals)}
def market_score(s,pr,tr):
 pct=num(s.get("price_change_ratio_pct"));hi=num(s.get("high_price"));lo=num(s.get("low_price"));last=num(s.get("last_price"));op=num(s.get("open_price"))
 strength=clamp(50+(pct or 0)*7);pos=50;hold=50
 if None not in (hi,lo,last) and hi>lo:pos=clamp((last-lo)/(hi-lo)*100)
 if op and last is not None:hold=clamp(50+(last/op-1)*800)
 return round(.35*strength+.25*pr+.2*tr+.12*pos+.08*hold,1)
def main():
 sd=load("stocks",{});rd=load("research",{});td=load("themes",{});nd=load("news",{});od=load("overnight",{})
 stocks=[x for x in sd.get("items",[]) if x.get("thscode")]
 if not stocks:raise RuntimeError("data/stocks.json为空")
 pr=percentile(stocks,"price_change_ratio_pct");tr=percentile(stocks,"turnover")
 research={x.get("thscode"):x for x in rd.get("candidates",[]) if x.get("thscode")}
 notices={}
 for x in rd.get("notices",[]) or []:notices.setdefault(x.get("thscode"),[]).append(x)
 themes={}
 for t in td.get("items",[]) or []:
  for code in t.get("member_codes") or []:themes.setdefault(code,[]).append(t)
 overnight={}
 for event in od.get("items",[]) or []:
  for s in event.get("stocks") or []:
   overnight.setdefault(s.get("thscode"),[]).append(event)
 output=[]
 for s in stocks:
  code=s["thscode"];rr=research.get(code,{});f=rr.get("fundamental") or {}
  fs=num(f.get("score"));tlist=sorted(themes.get(code,[]),key=lambda x:num(x.get("score")) if num(x.get("score")) is not None else -1,reverse=True)
  ts=num(tlist[0].get("score")) if tlist else None
  # 主线分兼顾板块即时强度与多日持续性；无历史时不虚构持续性。
  if tlist:
   t=tlist[0];p5=num(t.get("persistence_5d"))
   ts=round(.7*ts+.3*p5,1) if ts is not None and p5 is not None else ts
  notice_items=notices.get(code,[])
  p_tags=sorted({w for x in notice_items for w in (x.get("positive_tags") or [])})
  r_tags=sorted({w for x in notice_items for w in (x.get("risk_tags") or [])})
  notice_score=clamp(50+len(p_tags)*10-len(r_tags)*20) if notice_items else None
  events=overnight.get(code,[])
  oscore=None
  if events:
   signed=[]
   for e in events:
    val=num(e.get("strength")) or 0
    signed.append(val if e.get("direction")=="positive" else -val if e.get("direction")=="negative" else val*.15)
   oscore=clamp(50+sum(signed)/max(1,len(signed))*.45)
  market=market_score(s,pr.get(code,50),tr.get(code,50))
  # 竞价暂不计入，待用户确认前三项完成后另行开发。
  parts=[("market",market,30),("theme",ts,25),("fundamental",fs,20),("notice",notice_score,10),("overnight",oscore,15)]
  valid=[(v,w) for _,v,w in parts if v is not None]
  total=round(sum(v*w for v,w in valid)/sum(w for _,w in valid),1) if valid else None
  pct=num(s.get("price_change_ratio_pct"));turn=num(s.get("turnover")) or 0;risks=[]
  if pct is not None and pct<-5:risks.append("当日跌幅较大")
  if turn<30000000:risks.append("成交额偏低")
  if r_tags:risks.append("公告风险关键词："+ "、".join(r_tags))
  if f.get("risk_flags"):risks.extend(f["risk_flags"])
  reasons=[]
  if pct is not None and pct>=5:reasons.append("个股涨幅居前")
  if tr.get(code,0)>=85:reasons.append("成交额排名靠前")
  if tlist:reasons.append("所属强势板块："+str(tlist[0].get("name","")))
  if fs is not None and fs>=70:reasons.append("财务质量评分较强")
  if events:reasons.append("存在隔夜产业事件映射（需核验）")
  output.append({"thscode":code,"name":s.get("name"),"snapshot":s,"total_score":total,
   "components":{"market":market,"theme":ts,"fundamental":fs,"notice":notice_score,"overnight":oscore,"auction":None},
   "coverage":{"theme":bool(tlist),"fundamental":fs is not None,"notice":bool(notice_items),"overnight":bool(events),"auction":False},
   "themes":[{"name":t.get("name"),"type":t.get("type"),"score":t.get("score"),"role":t.get("role"),"persistence_5d":t.get("persistence_5d")} for t in tlist[:5]],
   "fundamental_dimensions":f.get("dimensions",{}),"fundamental_risks":f.get("risk_flags",[]),
   "notice_count":len(notice_items),"positive_tags":p_tags,"risk_tags":r_tags,
   "overnight_events":[{"title":e.get("title"),"direction":e.get("direction"),"strength":e.get("strength"),"impact_period":e.get("impact_period"),"source_url":e.get("source_url")} for e in events[:5]],
   "reasons":reasons,"risks":risks})
 output.sort(key=lambda x:x["total_score"] if x["total_score"] is not None else -1,reverse=True)
 market_top=output[:300];topcodes={x["thscode"] for x in market_top}
 research_rows=[x for x in output if x["thscode"] in research]
 merged={x["thscode"]:x for x in market_top}
 for x in research_rows:merged[x["thscode"]]=x
 for x in output:
  if x["thscode"] in merged:continue
  if x["thscode"] in overnight:merged[x["thscode"]]=x
 display=sorted(merged.values(),key=lambda x:x["total_score"] if x["total_score"] is not None else -1,reverse=True)
 result={"status":"ok","source":"衡澜综合信号引擎·同花顺数据","updated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),
  "universe_total":len(stocks),"ranked_count":len(output),"display_count":len(display),"market_top_count":len(market_top),
  "research_included_count":len(research_rows),"research_added_outside_top":sum(x["thscode"] not in topcodes for x in research_rows),
  "scoring_weights":{"market":30,"theme":25,"fundamental":20,"notice":10,"overnight":15,"auction":0},
  "data_updated_at":{"stocks":sd.get("updated_at"),"research":rd.get("updated_at"),"themes":td.get("updated_at"),"news":nd.get("updated_at"),"overnight":od.get("updated_at")},
  "coverage":{"theme_memberships":sum(len(x.get("member_codes") or []) for x in td.get("items",[])),"fundamental_cached":(rd.get("coverage") or {}).get("fundamentals_ok",0),
   "notice_stocks":(rd.get("coverage") or {}).get("notices_ok",0),"overnight_events":len(od.get("items") or []),"stocks_with_overnight":len(overnight)},
  "limitations":["市场强度基于全市场快照；综合榜展示前300只并补充已研究股票及隔夜映射股票。","财务/公告轮转覆盖全市场，尚未覆盖股票不补零，评分按可用分项权重归一。","板块成分按轮转缓存，历史持续性需要跨交易日积累。","隔夜事件为关键词辅助映射；股票仅为主题关联候选，不代表确定受益。","竞价评分暂时关闭，待基本面、板块主线、隔夜映射完成后再开发。","综合分是初筛排序，不是买卖指令；须结合个股结构、流动性和风险控制。"],"items":display}
 save("signals",result)
 print(f"signals universe={len(stocks)} display={len(display)} research={len(research_rows)} overnight_codes={len(overnight)}")
if __name__=="__main__":
 try:main()
 except Exception as e:print("ERROR:",e,file=sys.stderr);sys.exit(1)
