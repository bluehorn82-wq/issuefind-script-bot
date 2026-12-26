import requests, urllib.parse, re
from bs4 import BeautifulSoup
from auto_deal_blog import HEADERS
s=BeautifulSoup(requests.get("https://www.clien.net/service/board/jirum",headers=HEADERS,timeout=15).text,"html.parser")
rows=s.select("div.list_item.symph_row"); print("rows",len(rows),"notice",sum(1 for r in rows if r.select_one("span.icon_info")),"subject",sum(1 for r in rows if r.select_one("span.subject_fixed")),"link",sum(1 for r in rows if r.select_one("a.list_subject")))
for r in rows[:1]+rows[8:10]: print("ROW",re.sub(r"\s+"," ",str(r))[:1500])
for q in ["(역대가 OR 초특가 OR 타임세일) when:1d","역대가 OR 초특가 OR 타임세일 when:1d","역대가 OR 초특가 OR 타임세일"]:
    r=requests.get("https://news.google.com/rss/search?q="+urllib.parse.quote(q)+"&hl=ko&gl=KR&ceid=KR:ko",headers=HEADERS,timeout=15); print("G",q,r.status_code,r.headers.get("content-type"),r.url[:120],r.content[:350])
