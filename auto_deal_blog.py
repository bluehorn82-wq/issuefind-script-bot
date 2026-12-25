import os, re, urllib.parse
from datetime import datetime, timedelta
import requests
from bs4 import BeautifulSoup
from google import genai

API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
CLIENT_ID = os.environ.get("BLOGGER_CLIENT_ID", "").strip()
CLIENT_SECRET = os.environ.get("BLOGGER_CLIENT_SECRET", "").strip()
REFRESH_TOKEN = os.environ.get("BLOGGER_REFRESH_TOKEN", "").strip()
BLOG_ID = os.environ.get("BLOGGER_BLOG_ID", "").strip()
TG_TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
TG_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
MODELS = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]

def send_telegram(msg: str):
    if not TG_TOKEN or not TG_CHAT_ID:
        return
    try:
        host = "api" + ".telegram.org"
        url = f"https://{host}/bot{TG_TOKEN}/sendMessage"
        requests.post(url, data={"chat_id": TG_CHAT_ID, "text": msg, "disable_web_page_preview": True}, timeout=10)
    except Exception:
        pass

def ask_gemini(prompt: str) -> str:
    client = genai.Client(api_key=API_KEY)
    last_err = None
    for m in MODELS:
        try:
            res = client.models.generate_content(model=m, contents=prompt)
            return res.text.strip()
        except Exception as e:
            last_err = e
            continue
    raise last_err

def get_access_token() -> str:
    auth_host = "oauth2" + ".googleapis.com"
    res = requests.post(f"https://{auth_host}/token", data={
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "refresh_token": REFRESH_TOKEN,
        "grant_type": "refresh_token"
    }, timeout=10).json()
    token = res.get("access_token")
    if not token:
        raise RuntimeError(f"토큰 발급 실패: {res}")
    return token

def fetch_real_hotdeals():
    """클리앙 알뜰구매 & 뽐뿌 등에서 종료되지 않은 실시간 핫딜 수집"""
    deals = []
    # 1. 클리앙 알뜰구매 RSS/웹 파싱
    try:
        c_host = "www" + ".clien.net"
        r = requests.get(f"https://{c_host}/service/board/jirum", headers=HEADERS, timeout=10)
        r.encoding = "utf-8"
        soup = BeautifulSoup(r.text, "html.parser")
        for item in soup.select("div.list_item.symph_row")[:25]:
            # 품절/종료 표시 제외
            if item.select_one("span.icon_info"):
                continue
            title_el = item.select_one("span.subject_fixed")
            link_el = item.select_one("a.list_subject")
            if title_el and link_el:
                t = title_el.get_text(strip=True)
                href = link_el.get("href", "")
                full_link = f"https://{c_host}{href}" if href.startswith("/") else href
                deals.append(f"[알뜰구매] {t} | 링크: {full_link}")
    except Exception:
        pass

    # 2. 구글 뉴스/쇼핑 특가 속보 보강
    try:
        g_host = "news" + ".google.com"
        q = urllib.parse.quote("역대가 OR 초특가 OR 타임세일")
        r = requests.get(f"https://{g_host}/rss/search?q={q}&hl=ko&gl=KR&ceid=KR:ko", headers=HEADERS, timeout=10)
        r.encoding = "utf-8"
        soup = BeautifulSoup(r.text, "html.parser")
        for item in soup.find_all("item")[:15]:
            t = item.find("title")
            l = item.find("link")
            if t and l:
                deals.append(f"[특가뉴스] {t.get_text(strip=True).rsplit(' - ', 1)[0]} | 링크: {l.get_text(strip=True)}")
    except Exception:
        pass

    return deals

def format_deal_html(raw_text: str):
    raw_tags = re.findall(r"#([가-힣a-zA-Z0-9_]{1,20})", raw_text)
    labels = []
    for t in raw_tags:
        if t not in labels:
            labels.append(t)
    labels = labels[:10]

    lines_html = []
    for line in raw_text.split("\n"):
        s = line.strip()
        if not s or "추천 해시태그" in s or "해시태그" in s:
            continue
        if s.startswith("#") and not s.startswith("##"):
            continue
        s = re.sub(r"\*\*(.*?)\*\*", r"<b>\1</b>", s)

        if s.startswith("## "):
            title_txt = s[3:].replace("#", "").replace("*", "").strip()
            lines_html.append(f"<h2 style='margin-top:32px; margin-bottom:12px; font-size:21px; color:#111; border-left:4px solid #ff4b4b; padding-left:10px; font-weight:700;'>{title_txt}</h2>")
        elif s.startswith("- ") or s.startswith("* "):
            item_txt = s[2:].replace("*", "").strip()
            lines_html.append(f"<p style='line-height:1.8; font-size:16px; color:#333; margin-left:12px; margin-bottom:8px;'>• {item_txt}</p>")
        elif s.startswith("http://") or s.startswith("https://"):
            lines_html.append(f"<p style='margin:10px 0 20px 0;'><a href='{s}' target='_blank' style='display:inline-block; background:#ff4b4b; color:#fff; padding:10px 18px; border-radius:8px; text-decoration:none; font-weight:bold; font-size:15px;'>👉 실시간 특가 좌표 바로가기</a></p>")
        else:
            lines_html.append(f"<p style='line-height:1.85; font-size:16px; color:#333; margin-bottom:12px;'>{s.replace('##','').replace('**','').strip()}</p>")

    return "".join(lines_html), labels

def main():
    kst_now = datetime.utcnow() + timedelta(hours=9)
    date_str = kst_now.strftime("%Y년 %m월 %d일")
    time_slot = "오전" if kst_now.hour < 14 else "저녁"

    deals = fetch_real_hotdeals()
    if not deals:
        raise RuntimeError("수집된 핫딜 데이터가 없습니다.")

    prompt = f"""
    당신은 대한민국 최고의 가성비 쇼핑 큐레이터이자 파워블로거입니다.
    오늘({date_str} {time_slot}) 실시간으로 올라온 아래 핫딜 목록에서 **할인율이 높고 대중이 가장 좋아할 만한 진짜 초특가 상품 TOP 5**만 엄선해 블로그 포스팅을 작성하세요.

    [작성 규칙]
    1. 첫 줄은 반드시 'TITLE: {date_str} {time_slot} 놓치면 후회하는 실시간 초특가 핫딜 TOP 5' 형태로 작성하세요.
    2. 서론: 오늘 특가 트렌드 2~3줄 요약
    3. 본론: 엄선한 5개 상품 각각에 대해 아래 형식으로 작성하세요.
       ## 1. [쇼핑몰명] 상품명 — 특가 가격
       - **추천 이유 & 할인 포인트:** 왜 지금 사야 하는지, 체감 할인 혜택 설명 (2~3줄)
       - **추천 대상:** 이런 분께 추천합니다
       (바로 다음 줄에 해당 상품의 원래 링크 URL만 단독으로 한 줄 적으세요. 예: https://...)
    4. 결론: 조기 품절 주의 안내 및 마무리 인사
    5. 맨 마지막 줄: #오늘의핫딜 #특가정보 등 검색에 유리한 해시태그 10개를 한 줄로 정리하세요.

    [실시간 수집된 핫딜 원본 목록]
    {chr(10).join(deals)}
    """

    raw_post = ask_gemini(prompt)
    lines = raw_post.splitlines()
    title = f"{date_str} {time_slot} 실시간 초특가 핫딜 TOP 5 총정리"
    body = raw_post
    if lines and lines[0].upper().startswith("TITLE:"):
        title = lines[0].split(":", 1)[1].replace("#", "").replace("*", "").strip()
        body = "\n".join(lines[1:]).strip()

    html_body, labels = format_deal_html(body)
    access_token = get_access_token()

    api_host = "www" + ".googleapis.com"
    post_url = f"https://{api_host}/blogger/v3/blogs/{BLOG_ID}/posts/"
    res = requests.post(
        post_url,
        headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
        json={"kind": "blogger#post", "blog": {"id": BLOG_ID}, "title": title, "content": html_body, "labels": labels},
        timeout=15
    )

    if res.status_code in (200, 201):
        live_url = res.json().get("url", "")
        send_telegram(
            f"🛍️ [{time_slot} 초특가 핫딜 TOP 5 블로그 자동 발행 완료]\n"
            f"• 제목: {title}\n"
            f"• 등록 태그: {', '.join(labels)}\n"
            f"🔗 {live_url}"
        )
    else:
        send_telegram(f"⚠️ [핫딜 블로그 발행 실패]\n{res.text}")
        raise RuntimeError(res.text)

if __name__ == "__main__":
    main()
