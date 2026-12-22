#!/usr/bin/env python3
"""隔夜事件结构化映射：资讯去重、方向/强度/周期、板块与成分候选关联。"""
import json,os,re,sys
from datetime import datetime,timezone
def load(p,d):
 try:
  with open(p,encoding="utf-8") as f:return json.load(f)
 except Exception:return d
def save(p,x):
 os.makedirs("data",exist_ok=True);tmp=p+".tmp"
 with open(tmp,"w",encoding="utf-8") as f:json.dump(x,f,ensure_ascii=False,separators=(",",":"));f.write("\n")
 os.replace(tmp,p)
RULES=[
 {"id":"ai_compute","name":"AI/算力/数据中心","keys":["人工智能","AI","算力","数据中心","云计算","服务器","GPU","光模块","CPO","液冷","英伟达","NVIDIA","微软","亚马逊","谷歌","OpenAI"],"industries":["算力","数据中心","云计算","服务器","光模块","CPO","液冷","通信设备","半导体"]},
 {"id":"semiconductor","name":"半导体/存储/设备","keys":["半导体","芯片","存储","HBM","DRAM","NAND","晶圆","光刻机","ASML","英特尔","Intel","AMD","美光","Micron","台积电","TSMC","三星","出口管制"],"industries":["半导体","存储","芯片","封测","先进封装","晶圆","设备","材料","光刻机"]},
 {"id":"energy","name":"能源/电力/油气","keys":["原油","天然气","电力","火电","煤炭","电网","特高压","能源","油价","OPEC","核电"],"industries":["电力","煤炭","油气","电网","特高压","储能","能源"]},
 {"id":"ev_battery","name":"新能源汽车/电池","keys":["新能源汽车","电动车","特斯拉","Tesla","电池","锂电","储能","充电桩"],"industries":["新能源汽车","锂电池","电池","储能","充电桩","汽车零部件"]},
 {"id":"materials","name":"材料/金属/资源","keys":["稀土","铜","铝","黄金","白银","锂","钴","镍","钢铁","化工","涨价","矿产"],"industries":["稀土","有色金属","贵金属","化工","钢铁","新材料","锂矿"]},
 {"id":"consumer","name":"消费/零售/食品","keys":["消费","零售","电商","食品","白酒","旅游","餐饮","家电","苹果","iPhone"],"industries":["消费","零售","食品饮料","家电","旅游","电子"]},
 {"id":"healthcare","name":"医药/医疗","keys":["医药","创新药","临床","FDA","药品","医疗器械","生物科技","制药"],"industries":["创新药","生物医药","医疗器械","化学制药"]},
 {"id":"finance","name":"金融/利率/汇率","keys":["央行","降息","加息","利率","通胀","CPI","PPI","美元","人民币","汇率","银行","保险","券商"],"industries":["银行","证券","保险","多元金融"]},
 {"id":"macro_trade","name":"宏观/贸易/地缘政策","keys":["关税","制裁","出口管制","贸易","政策","监管","战争","冲突","谈判","法案","政府","经济增长"],"industries":["军工","航运","港口","跨境贸易","半导体","出口链"]}
]
POS=["增长","上调","超预期","盈利","获批","突破","创新高","扩产","投资","合作","订单","回购","涨价","需求强劲","产能提升","beat","upgrade","record","approval","growth","profit","surge","partnership"]
NEG=["下调","不及预期","亏损","裁员","调查","处罚","制裁","诉讼","减产","停产","延期","暴跌","下跌","风险","违约","出口限制","禁令","miss","downgrade","loss","probe","lawsuit","cut","weak"]
def hits(text,words):return [w for w in words if w.lower() in text.lower()]
def classify(text):
 p=hits(text,POS);n=hits(text,NEG)
 direction="positive" if len(p)>len(n) else "negative" if len(n)>len(p) else "neutral"
 return direction,p,n
def main():
 news=load("data/news.json",{});themes=load("data/themes.json",{}).get("items") or [];research=load("data/research.json",{})
 stocks=load("data/stocks.json",{}).get("items") or [];stock_by={x.get("thscode"):x for x in stocks}
 theme_by_code={x.get("thscode"):x for x in themes};dedup={}
 for item in news.get("items") or []:
  key=str(item.get("id") or item.get("seq") or "")
  if not key:key=re.sub(r"\W+","",str(item.get("title",""))).lower()
  if key:
   if key not in dedup:dedup[key]=dict(item)
   else:
    tags={t.get("name") for t in dedup[key].get("tags",[])}
    for t in item.get("tags",[]):
     if t.get("name") not in tags:dedup[key].setdefault("tags",[]).append(t);tags.add(t.get("name"))
 events=[]
 for key,item in dedup.items():
  title=str(item.get("title") or "");summary=str(item.get("summary") or "");text=title+" "+summary
  matched=[]
  for rule in RULES:
   found=hits(text,rule["keys"])
   if found:matched.append((rule,found))
  if not matched:continue
  direction,p,n=classify(text)
  # 强度是规则命中数/标题摘要长度等组成的研究排序值，不是市场影响测算
  strength=min(100,25+len(matched)*18+min(25,(len(p)+len(n))*5)+min(15,len(summary)//120*3))
  if direction=="neutral":strength=min(strength,55)
  duration="短期（1—3个交易日）"
  if any(w in text for w in ["长期","多年","产能","资本开支","建设","扩产","战略"]):duration="中期（1—4周，需持续验证）"
  if any(w in text for w in ["政策","法案","关税","制裁","监管","利率"]):duration="中期（政策持续期，待确认）"
  related=[]
  for rule,found in matched:
   for th in themes:
    name=str(th.get("name") or "")
    if any(k.lower() in name.lower() or name.lower() in k.lower() for k in rule["industries"]):
     related.append(th)
  related=list({x.get("thscode"):x for x in related if x.get("thscode")}.values())
  related.sort(key=lambda x:(x.get("score") if isinstance(x.get("score"),(int,float)) else -1),reverse=True)
  stocks_out=[]
  for th in related:
   for code in th.get("member_codes") or []:
    s=stock_by.get(code)
    if not s:continue
    stocks_out.append({"thscode":code,"name":s.get("name"),"theme":th.get("name"),"theme_score":th.get("score"),"change_pct":s.get("price_change_ratio_pct"),"relation":"主题关联候选","business_evidence":"当前资讯/板块成分数据未能证明公司具体业务受益"})
  unique={}
  for s in stocks_out:
   if s["thscode"] not in unique:unique[s["thscode"]]=s
  stocks_out=list(unique.values())
  stocks_out.sort(key=lambda x:((x.get("theme_score") or 0), (x.get("change_pct") or -99)),reverse=True)
  category_names=[x.get("name") for x in item.get("tags") or []]
  source="、".join(category_names) or item.get("category_name") or "同花顺快讯"
  events.append({"event_id":key,"title":title,"summary":summary,"source":source,"source_url":item.get("encoded_url"),
    "published_at":item.get("create_time_ms"),"direction":direction,"positive_keywords":p,"negative_keywords":n,
    "strength":strength,"impact_period":duration,"industries":[{"id":r["id"],"name":r["name"],"matched_keywords":w} for r,w in matched],
    "themes":[{"thscode":t.get("thscode"),"name":t.get("name"),"type":t.get("type"),"score":t.get("score"),"change_pct":t.get("change_pct"),"role":t.get("role")} for t in related[:12]],
    "stocks":stocks_out[:30],"evidence_level":"主题关联候选；未验证公司主营业务/公告证据","classification_method":"标题摘要关键词规则辅助识别"})
 events.sort(key=lambda x:x["strength"],reverse=True)
 result={"status":"ok" if news.get("status")=="ok" else "partial","source":"同花顺公开快讯+衡澜规则映射","updated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),
  "news_updated_at":news.get("updated_at"),"themes_updated_at":load("data/themes.json",{}).get("updated_at"),
  "input_news_count":len(news.get("items") or []),"deduplicated_count":len(dedup),"mapped_event_count":len(events),
  "coverage":{"positive":sum(x["direction"]=="positive" for x in events),"negative":sum(x["direction"]=="negative" for x in events),"neutral":sum(x["direction"]=="neutral" for x in events),"events_with_theme":sum(bool(x["themes"]) for x in events),"events_with_stock_candidates":sum(bool(x["stocks"]) for x in events)},
  "items":events,"limitations":["资讯栏目为同花顺公开快讯首屏，不是完整海外行情或全球新闻全量库。","方向、强度、产业链为标题/摘要关键词辅助识别，不能替代人工核验。","关联股票来自相关板块当前真实成分股，仅标注主题关联候选；未验证公司主营业务时不称确定受益股。","A股板块涨跌是当前快照，不代表事件导致的因果反应；隔夜影响需结合后续开盘与成交验证。"]}
 save("data/overnight.json",result)
 print(f"overnight news={len(dedup)} mapped={len(events)} themes={result['coverage']['events_with_theme']} stock_events={result['coverage']['events_with_stock_candidates']}")
if __name__=="__main__":
 try:main()
 except Exception as e:print("ERROR:",e,file=sys.stderr);sys.exit(1)
