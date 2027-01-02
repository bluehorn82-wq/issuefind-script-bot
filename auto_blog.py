import os, re, time, urllib.parse
from datetime import datetime, timedelta
import requests
from bs4 import BeautifulSoup
from google import genai
from chat_signals import fetch_signals, prompt_block
import naver_trend
import seo_guide
import internal_links

API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
CLIENT_ID = os.environ.get("BLOGGER_CLIENT_ID", "").strip()
CLIENT_SECRET = os.environ.get("BLOGGER_CLIENT_SECRET", "").strip()
REFRESH_TOKEN = os.environ.get("BLOGGER_REFRESH_TOKEN", "").strip()
BLOG_ID = os.environ.get("BLOGGER_BLOG_ID", "").strip()
TG_TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
TG_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
MODELS = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
G_HOST = "news" + ".google.com"
Y_HOST = "www" + ".yna.co.kr"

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
    """AI 서버가 붐비면 기다렸다가 다시 시도 (최대 4번, 총 약 6분)"""
    client = genai.Client(api_key=API_KEY)
    last_err = None
    for wait in (0, 30, 90, 240):
        time.sleep(wait)
        for m in MODELS:
            try:
                text = (client.models.generate_content(model=m, contents=prompt).text or "").strip()
                if text:
                    return text
                last_err = RuntimeError(f"{m}: 빈 응답")
            except Exception as e:
                last_err = e
            print(f"[AI 호출 실패] {m}: {str(last_err)[:150]}", flush=True)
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

def get_recent_post_titles(access_token: str) -> list:
    try:
        api_host = "www" + ".googleapis.com"
        url = f"https://{api_host}/blogger/v3/blogs/{BLOG_ID}/posts?maxResults=12"
        res = requests.get(url, headers={"Authorization": f"Bearer {access_token}"}, timeout=10).json()
        return [item.get("title", "") for item in res.get("items", [])]
    except Exception:
        return []

def fetch_hot_trends():
    """구글 트렌드 한국 실시간 급상승 검색어 + 경제/IT 주요 헤드라인 교차 수집"""
    trends = []
    try:
        t_host = "trends" + ".google.co.kr"
        t_url = f"https://{t_host}/trending/rss?geo=KR"
        r = requests.get(t_url, headers=HEADERS, timeout=10)
        r.encoding = "utf-8"
        soup = BeautifulSoup(r.text, "html.parser")
        for item in soup.find_all("item")[:15]:
            title = item.find("title")
            traffic = item.find("ht:approx_traffic")
            if title:
                t_str = f" (검색량 {traffic.get_text(strip=True)})" if traffic else ""
                trends.append(f"[실시간급상승] {title.get_text(strip=True)}{t_str}")
    except Exception:
        pass

    for sec in ["economy", "industry"]:
        try:
            r = requests.get(f"https://{Y_HOST}/rss/{sec}.xml", headers=HEADERS, timeout=10)
            r.encoding = "utf-8"
            soup = BeautifulSoup(r.text, "html.parser")
            for item in soup.find_all("item")[:10]:
                t = item.find("title")
                if t:
                    trends.append(f"[주요뉴스] {t.get_text(strip=True)}")
        except Exception:
            pass
    return trends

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

def clean_and_format_post(content_text: str):
    raw_tags = re.findall(r"#([가-힣a-zA-Z0-9_]{1,20})", content_text)
    labels = build_labels(raw_tags)

    lines = content_text.split("\n")
    lines_html = []
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        i += 1
        if not s or "추천 해시태그" in s or "해시태그 10개" in s or seo_guide.is_meta_leak_line(s):
            continue
        if seo_guide.is_table_row(s):
            block = [s]
            while i < len(lines) and seo_guide.is_table_row(lines[i].strip()):
                block.append(lines[i].strip())
                i += 1
            lines_html.append(seo_guide.table_html(
                block,
                table_style="width:100%; border-collapse:collapse; font-size:15px; margin:16px 0; color:inherit;",
                cell_style="padding:8px 10px; border:1px solid rgba(150,150,150,.45); text-align:left; vertical-align:top;",
                head_style="padding:8px 10px; border:1px solid rgba(150,150,150,.45); text-align:left; font-weight:700; background:rgba(150,150,150,.12);",
            ))
            continue
        if s.startswith("#") and not s.startswith("##"):
            continue
        s = re.sub(r"\*\*(.*?)\*\*", r"<b>\1</b>", s)
        check = seo_guide.parse_checklist(s)
        if check:
            lines_html.append(f"<p style='line-height:1.8; font-size:16px; margin-left:12px; margin-bottom:8px;'>{check[0]} {check[1]}</p>")
        elif s.startswith("### "):
            lines_html.append(f"<h3 style='margin-top:26px; margin-bottom:10px; font-size:19px; font-weight:700;'>{s[4:].replace('#','').replace('*','').strip()}</h3>")
        elif s.startswith("## "):
            lines_html.append(f"<h2 style='margin-top:32px; margin-bottom:12px; font-size:22px; border-bottom:2px solid rgba(255,255,255,.25); padding-bottom:6px; font-weight:700;'>{s[3:].replace('#','').replace('*','').strip()}</h2>")
        elif s.startswith("- ") or s.startswith("* "):
            lines_html.append(f"<p style='line-height:1.8; font-size:16px; margin-left:12px; margin-bottom:8px;'>• {s[2:].replace('*','').strip()}</p>")
        else:
            lines_html.append(f"<p style='line-height:1.85; font-size:16px; margin-bottom:14px;'>{s.replace('##','').replace('**','').strip()}</p>")
    return "".join(lines_html), labels

def main():
    kst_now = datetime.utcnow() + timedelta(hours=9)
    time_label = "아침" if kst_now.hour < 12 else "저녁"

    access_token = get_access_token()
    recent_titles = get_recent_post_titles(access_token)
    hot_list = fetch_hot_trends()

    chat_block = prompt_block(fetch_signals(), related_only=True, indent="    ")
    chat_tail = f"\n\n{chat_block}\n" if chat_block else ""
    print(f"[수집] 단톡방 참고 소재 {'포함' if chat_block else '없음'}", flush=True)

    kw_prompt = f"""
    아래는 지금 대한민국에서 실시간으로 검색량이 급상승 중인 키워드와 주요 경제/IT 뉴스입니다.
    {chr(10).join(hot_list)}

    [최근 이미 작성한 글 제목 (아래 주제와 겹치는 키워드는 절대 제외)]
    {chr(10).join(recent_titles)}
{chat_tail}
    위 목록에서 1) 오늘 대중의 검색 관심이 가장 뜨겁고, 2) 구글 애드센스 정책에 안전하며(범죄/사고/자극적 가십 제외), 3) 사람들이 정보를 찾아 읽을 만한 최고의 핵심 키워드 단 1개만 뽑아 출력하세요. 다른 설명이나 기호는 절대 쓰지 마세요.
    """
    best_kw = re.sub(r"[\n\r\d\.\-\*\#]", "", ask_gemini(kw_prompt)).strip()

    trend_block = naver_trend.format_trend_block(naver_trend.fetch_search_trend([best_kw])) if best_kw else ""
    if naver_trend.is_configured():
        print(f"[수집] 데이터랩 검색 추이 {'포함' if trend_block else '없음'}", flush=True)
    trend_tail = f"\n\n{trend_block}\n" if trend_block else ""

    search_url = f"https://{G_HOST}/rss/search?q={urllib.parse.quote(best_kw)}&hl=ko&gl=KR&ceid=KR:ko"
    r = requests.get(search_url, headers=HEADERS, timeout=10)
    r.encoding = "utf-8"
    soup = BeautifulSoup(r.text, "html.parser")
    articles = [f"- {i.find('title').get_text(strip=True)}" for i in soup.find_all("item")[:8] if i.find("title")]

    default_title = f"{best_kw} 핵심 정리 및 최신 이슈 전망"
    blog_prompt = f"""
    {seo_guide.SEO_PRINCIPLES}

    '{best_kw}' 관련 아래 최신 뉴스를 바탕으로 구글 SEO 최적화 블로그 포스팅을 작성하세요.
    {seo_guide.SEO_HEADER_GUIDE}

    [본문 구성]
    - 도입부: 검색자의 궁금증을 첫 부분에서 해결하도록 핵심 결론부터 2~3문장.
    - 본문: '## ' H2 소제목 3~4개로 핵심 팩트, 배경 및 원인, 시장/대중 반응, 향후 전망을 쓰고, 필요하면 '### ' H3 소제목으로 세부 항목을 나누세요.
    - 실제 사용 상황과 구체적인 사례: 아래 [참고 뉴스]에 근거가 있을 때만 넣으세요(근거가 없으면 지어내지 마세요).
    - 표: 비교·정리가 필요할 때만 '| 항목 | 내용 |' 형식으로 쓰고 둘째 줄은 '| --- | --- |'로 구분하세요. 표의 숫자는 자료에 있는 것만 쓰세요.
    - 체크리스트: 독자가 확인할 점을 '- [ ] 내용' 형식으로 2~4개.
    - 결론 및 요약: 핵심 3줄 요약.
    - '## 자주 묻는 질문' 아래 '### Q1. 질문'과 답변 형식으로 4~5개. 앞 본문에 쓴 내용만으로 만드세요.
    - '## 참고한 공식 자료': 아래 [참고 뉴스]의 제목만 근거로 적으세요. 없는 기관명·URL·통계는 지어내지 마세요.
    - 맨 마지막 줄: #키워드 형태의 추천 해시태그 10개 한 줄 정리.
    {seo_guide.SEO_SOURCE_RULE}

    [참고 뉴스]
    {chr(10).join(articles)}{chat_tail}{trend_tail}
    """
    raw_post = ask_gemini(blog_prompt)
    parsed = seo_guide.parse_output(raw_post, default_title=default_title)
    seo_guide.print_seo_meta("핫이슈", parsed)
    title = parsed["title"] or default_title
    title = title.replace("#", "").replace("*", "").strip()
    body = parsed["body"]

    from review import review
    title, body = review(title, body, f"오늘: {kst_now.year}년 {kst_now.month}월 {kst_now.day}일\n" + "\n".join(articles),
                         note="자료는 뉴스 제목뿐입니다. 제목에서 확인되지 않는 구체적 사실은 문제로 보고, 일반적인 배경 설명은 괜찮습니다.")
    if len(body) < 300:
        raise RuntimeError("검수 뒤 남은 내용이 부족합니다.")
    html_body, labels = clean_and_format_post(body)
    from images import image_html_list, place_images
    figs = image_html_list(title, count=3)
    html_body = place_images(html_body, figs)
    related_html = internal_links.related_links_html(title, current_labels=labels)
    html_body += related_html
    if os.environ.get("DRY_RUN", "").lower() in ("1", "true"):
        meta_txt = "".join(f"[{line}]\n" for line in seo_guide.format_meta_lines(parsed))
        print(f"===== 시험 실행 (발행 안 함) =====\n제목: {title}\n{meta_txt}{body}\n사진: {' / '.join(figs) or '없음'}\n내부링크: {related_html or '없음'}\n===== 끝 =====", flush=True)
        return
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
        top_preview = ", ".join([x.replace("[실시간급상승] ", "").replace("[주요뉴스] ", "")[:12] for x in hot_list[:5]])
        send_telegram(
            f"✍️ [{time_label} 무인 블로그 자동 발행 완료]\n"
            f"• 선별 키워드: {best_kw}\n"
            f"• 제목: {title}\n"
            f"• 자동 태그: {', '.join(labels) if labels else '없음'}\n"
            f"• 수집 트렌드 후보: {top_preview}\n"
            f"🔗 {live_url}"
        )
    else:
        send_telegram(f"⚠️ [블로거 자동 발행 실패] (status {res.status_code})\n{res.text}")
        raise RuntimeError(f"Blogger API {res.status_code}: {res.text}")

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        if os.environ.get("DRY_RUN", "").lower() not in ("1", "true"):
            send_telegram(f"⚠️ [핫이슈 글 발행 안 됨]\n{str(e)[:400]}")
        raise
