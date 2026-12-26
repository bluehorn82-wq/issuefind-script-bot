import os, re, urllib.parse
import xml.etree.ElementTree as ET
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
        requests.post(f"https://{host}/bot{TG_TOKEN}/sendMessage", data={"chat_id": TG_CHAT_ID, "text": msg, "disable_web_page_preview": True}, timeout=10)
    except Exception:
        pass

def ask_gemini(prompt: str) -> str:
    client = genai.Client(api_key=API_KEY)
    last_err = None
    for m in MODELS:
        try:
            return client.models.generate_content(model=m, contents=prompt).text.strip()
        except Exception as e:
            last_err = e
    raise last_err

def get_access_token() -> str:
    auth_host = "oauth2" + ".googleapis.com"
    res = requests.post(f"https://{auth_host}/token", data={
        "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
        "refresh_token": REFRESH_TOKEN, "grant_type": "refresh_token"
    }, timeout=10).json()
    if not res.get("access_token"):
        raise RuntimeError(f"토큰 발급 실패: {res}")
    return res["access_token"]

def fetch_real_hotdeals():
    """번호표(ID)와 실제 URL을 매핑하여 반환"""
    deal_map = {}
    deal_lines = []
    idx = 1

    # 1. 클리앙 알뜰구매 수집
    try:
        c_host = "www" + ".clien.net"
        r = requests.get(f"https://{c_host}/service/board/jirum", headers=HEADERS, timeout=10)
        r.encoding = "utf-8"
        soup = BeautifulSoup(r.text, "html.parser")
        for item in soup.select("div.list_item.symph_row")[:25]:
            if item.select_one("span.icon_info"):
                continue
            title_el = item.select_one("span.subject_fixed")
            link_el = item.select_one("a.list_subject")
            if title_el and link_el:
                t = title_el.get_text(strip=True)
                href = link_el.get("href", "").split("?")[0]
                full_link = f"https://{c_host}{href}" if href.startswith("/") else href
                deal_map[str(idx)] = {"title": t, "url": full_link}
                deal_lines.append(f"[번호 {idx}] {t}")
                idx += 1
    except Exception:
        pass

    # 2. 구글 뉴스 특가/역대가 XML 표준 파서로 정확한 링크 추출
    try:
        g_host = "news" + ".google.com"
        q = urllib.parse.quote("역대가 OR 초특가 OR 타임세일")
        r = requests.get(f"https://{g_host}/rss/search?q={q}&hl=ko&gl=KR&ceid=KR:ko", headers=HEADERS, timeout=10)
        root = ET.fromstring(r.content)
        for item in root.findall("./channel/item")[:15]:
            t_el = item.find("title")
            l_el = item.find("link")
            if t_el is not None and l_el is not None and l_el.text:
                t = t_el.text.rsplit(" - ", 1)[0].strip()
                url = l_el.text.strip()
                deal_map[str(idx)] = {"title": t, "url": url}
                deal_lines.append(f"[번호 {idx}] {t}")
                idx += 1
    except Exception:
        pass

    return deal_map, deal_lines

def build_labels(raw_tags: list) -> list:
    """해시태그 중복 제거 후 최대 10개, Blogger 라벨 합계 190 UTF-8 바이트 이하로 제한 (구분자 콤마 1바이트 포함)"""
    labels = []
    total_bytes = 0
    for t in raw_tags:
        if t in labels:
            continue
        if len(labels) >= 10:
            break
        size = len(t.encode("utf-8")) + 1
        if total_bytes + size > 190:
            continue
        labels.append(t)
        total_bytes += size
    return labels

def build_html_from_json_style(raw_text: str, deal_map: dict):
    raw_tags = re.findall(r"#([가-힣a-zA-Z0-9_]{1,20})", raw_text)
    labels = build_labels(raw_tags)

    lines_html = []
    n_host = "search.shopping" + ".naver.com"

    for line in raw_text.split("\n"):
        s = line.strip()
        if not s or "추천 해시태그" in s or "해시태그" in s:
            continue
        if s.startswith("#") and not s.startswith("##"):
            continue
        if s == "https://" or s == "http://":
            continue

        # AI가 [DEAL_ID: 숫자 | 검색어: 상품명] 형태로 남긴 태그를 실제 버튼 2개로 치환
        id_match = re.search(r"\[DEAL_ID:\s*(\d+)\s*\|\s*검색어:\s*(.*?)\]", s)
        if id_match:
            d_id = id_match.group(1)
            kw = id_match.group(2).strip()
            real_url = deal_map.get(d_id, {}).get("url", "")
            naver_shop_url = f"https://{n_host}/search/all?query={urllib.parse.quote(kw)}"

            btns = "<div style='margin:14px 0 28px 0; display:flex; gap:10px; flex-wrap:wrap;'>"
            if real_url:
                btns += (
                    f"<a href='{real_url}' target='_blank' rel='noopener noreferrer' "
                    f"style='display:inline-block; background:#ff4b4b; color:#ffffff; padding:10px 18px; border-radius:8px; text-decoration:none; font-weight:bold; font-size:14px;'>"
                    f"👉 특가 정보 바로가기</a>"
                )
            btns += (
                f"<a href='{naver_shop_url}' target='_blank' rel='noopener noreferrer' "
                f"style='display:inline-block; background:#03c75a; color:#ffffff; padding:10px 18px; border-radius:8px; text-decoration:none; font-weight:bold; font-size:14px;'>"
                f"🛒 최저가 가격비교 보기</a></div>"
            )
            lines_html.append(btns)
            continue

        s = re.sub(r"\*\*(.*?)\*\*", r"<b>\1</b>", s)
        if s.startswith("## "):
            title_txt = s[3:].replace("#", "").replace("*", "").strip()
            lines_html.append(f"<h2 style='margin-top:32px; margin-bottom:12px; font-size:21px; color:#111; border-left:4px solid #ff4b4b; padding-left:10px; font-weight:700;'>{title_txt}</h2>")
        elif s.startswith("- ") or s.startswith("* "):
            item_txt = s[2:].replace("*", "").strip()
            lines_html.append(f"<p style='line-height:1.8; font-size:16px; color:#333; margin-left:12px; margin-bottom:8px;'>• {item_txt}</p>")
        else:
            lines_html.append(f"<p style='line-height:1.85; font-size:16px; color:#333; margin-bottom:12px;'>{s.replace('##','').replace('**','').strip()}</p>")

    return "".join(lines_html), labels

def main():
    kst_now = datetime.utcnow() + timedelta(hours=9)
    date_str = kst_now.strftime("%Y년 %m월 %d일")
    time_slot = "오전" if kst_now.hour < 14 else "저녁"

    deal_map, deal_lines = fetch_real_hotdeals()
    if not deal_lines:
        raise RuntimeError("수집된 핫딜 데이터가 없습니다.")

    prompt = f"""
    당신은 대한민국 최고의 가성비 쇼핑 큐레이터입니다.
    오늘({date_str} {time_slot}) 아래 번호가 매겨진 실시간 핫딜 목록에서 **가장 인기 있고 혜택이 좋은 진짜 초특가 TOP 5**만 골라 블로그 포스팅을 작성하세요.

    [작성 규칙 - 반드시 지킬 것]
    1. 첫 줄은 'TITLE: {date_str} {time_slot} 놓치면 후회하는 실시간 초특가 핫딜 TOP 5' 형식으로 적으세요.
    2. 서론: 오늘 특가 트렌드 2줄 요약
    3. 본론 (선택한 5개 상품 각각 아래 형식 정확히 준수):
       ## 1. [쇼핑몰/브랜드] 상품명 — 특가 혜택 요약
       - **추천 이유 & 할인 포인트:** 체감 할인 혜택 설명 (2줄)
       - **추천 대상:** 이런 분께 추천합니다
       [DEAL_ID: 선택한원본번호숫자 | 검색어: 핵심상품명2단어]
    4. 결론: 조기 품절 주의 안내
    5. 맨 마지막 줄: #오늘의핫딜 #특가정보 등 해시태그 10개 한 줄 정리

    [실시간 핫딜 원본 목록]
    {chr(10).join(deal_lines)}
    """

    raw_post = ask_gemini(prompt)
    lines = raw_post.splitlines()
    title = f"{date_str} {time_slot} 실시간 초특가 핫딜 TOP 5 총정리"
    body = raw_post
    if lines and lines[0].upper().startswith("TITLE:"):
        title = lines[0].split(":", 1)[1].replace("#", "").replace("*", "").strip()
        body = "\n".join(lines[1:]).strip()

    html_body, labels = build_html_from_json_style(body, deal_map)
    access_token = get_access_token()

    api_host = "www" + ".googleapis.com"
    post_url = f"https://{api_host}/blogger/v3/blogs/{BLOG_ID}/posts/"
    body_payload = {"kind": "blogger#post", "blog": {"id": BLOG_ID}, "title": title, "content": html_body, "labels": labels}
    res = requests.post(
        post_url,
        headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
        json=body_payload,
        timeout=15
    )
    if res.status_code not in (200, 201):
        print(f"[Blogger posts.insert 실패] status_code={res.status_code}, labels={labels}, len(title)={len(title)}, res.text={res.text}", flush=True)
        if res.status_code == 400 and labels:
            retry_payload = {**body_payload, "labels": []}
            res = requests.post(
                post_url,
                headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
                json=retry_payload,
                timeout=15
            )
            print(f"[Blogger posts.insert 라벨 제외 재시도] status_code={res.status_code}, labels=[], len(title)={len(title)}, res.text={res.text}", flush=True)
            if res.status_code in (200, 201):
                labels = []

    if res.status_code in (200, 201):
        live_url = res.json().get("url", "")
        send_telegram(f"🛍️ [{time_slot} 초특가 핫딜 TOP 5 발행 완료]\n• 제목: {title}\n🔗 {live_url}")
    else:
        raise RuntimeError(f"Blogger API {res.status_code}: {res.text}")

if __name__ == "__main__":
    main()
