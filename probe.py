# 공개 페이지의 검색 설정만 확인 (발행, 변경 없음)
import re, requests
from bs4 import BeautifulSoup
from auto_blog import get_access_token, BLOG_ID, HEADERS
h={"Authorization":"Bearer "+get_access_token()}
b=requests.get(f"https://www.googleapis.com/blogger/v3/blogs/{BLOG_ID}",headers=h,timeout=20).json(); u=b["url"]; print("URL",u,"| 이름",b.get("name"),"| 설명",b.get("description"),"| 글",b["posts"]["totalItems"],"| 개설",b.get("published","")[:10])
for x in ("robots.txt","sitemap.xml"):
    r=requests.get(u+x,headers=HEADERS,timeout=20); print("==",x,r.status_code,r.text[:300].replace("\n"," / "),"| loc",r.text.count("<loc>"))
ps=requests.get(f"https://www.googleapis.com/blogger/v3/blogs/{BLOG_ID}/posts?maxResults=12&fetchBodies=false",headers=h,timeout=20).json().get("items",[])
for p in ps: print("POST",p["published"][:16],p["title"],p["url"])
for t in (u,ps[0]["url"]):
    s=BeautifulSoup(requests.get(t,headers=HEADERS,timeout=20).text,"html.parser"); print("==",t)
    for m in s.select("meta[name],meta[property]"):
        k=m.get("name") or m.get("property")
        if re.search("robots|description|og:(title|image|description)|verification|viewport",k): print("  ",k,":",m.get("content","")[:120])
    print("   title:",s.title.get_text()[:100],"| canonical",[l["href"] for l in s.select("link[rel=canonical]")],"| adsense",'adsbygoogle' in str(s),"| naver",'naver-site' in str(s))
