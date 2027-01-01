import streamlit as st
import requests
from bs4 import BeautifulSoup
import urllib.parse
import re
import time
from google import genai
import chat_signals
import naver_trend
import seo_guide

st.set_page_config(page_title="유튜브 & 블로그 핫이슈 자동 생성기", page_icon="🎬", layout="wide")

from auth import require_password
require_password()

@st.cache_data(ttl=300)
def load_chat_signals():
    """단톡방 공개 파생 집계. 실패하면 빈 dict를 돌려주고 앱은 계속 돈다."""
    return chat_signals.fetch_signals()

def render_chat_signals(data):
    """💬 오늘의 단톡방 키워드 섹션. 데이터가 없거나 실패해도 조용히 안내만 한다."""
    if not data or (not data.get("stocks") and not data.get("keywords")):
        st.caption("단톡방 요약을 아직 불러오지 못했어요. 잠시 뒤 다시 열어 주세요.")
        return
    updated = (data.get("updated_at") or data.get("date") or "").replace("T", " ")[:16]
    st.caption((f"업데이트 {updated} · " if updated else "") + chat_signals.DISCLAIMER)
    col_s, col_k = st.columns(2)
    with col_s:
        st.markdown("**종목 언급**")
        stocks = data.get("stocks") or []
        if not stocks:
            st.caption("최근 하루 종목 언급이 없었어요.")
        for s in stocks:
            tone = chat_signals.TONE.get(s.get("tone"), s.get("tone") or "분위기 미상")
            label = f"{s.get('name', '')} ({s.get('code', '')})" if s.get("name") and s.get("code") else (s.get("name") or s.get("code") or "")
            st.markdown(f"**{label}** · {s.get('mentions', 0)}회 · {tone}  \n{s.get('summary_1line', '')}")
    with col_k:
        st.markdown("**화제 키워드**")
        keywords = data.get("keywords") or []
        if not keywords:
            st.caption("최근 하루 화제 키워드가 없었어요.")
        for k in chat_signals.ordered_keywords(keywords):
            cat = chat_signals.CATEGORY.get(k.get("category"), k.get("category") or "기타")
            st.markdown(f"**{k.get('keyword', '')}** · {cat} · {k.get('mentions', 0)}회  \n{k.get('summary_1line', '')}")

TREND_ANCHOR = "네이버"  # 데이터랩 요청을 여러 번 나눠 보낼 때 기준(100)을 맞추는 공용 키워드

@st.cache_data(ttl=900, show_spinner=False)
def load_search_trend(keywords_tuple, days=90):
    """데이터랩 검색어 추이 조회. 실패해도 빈 dict. 결과는 실행 중 메모리에만 잠깐 캐시한다."""
    keywords = [k for k in keywords_tuple if k]
    if not keywords:
        return {}
    # 5개를 넘으면 여러 요청으로 나뉘어 비교 기준이 달라지므로 공용 기준 키워드를 함께 넣는다
    anchor = TREND_ANCHOR if len(keywords) > naver_trend.MAX_GROUPS_PER_REQUEST else None
    return naver_trend.fetch_search_trend(keywords, days=days, anchor=anchor)

def expand_related_keywords(api_key, keyword):
    """Gemini로 현재 키워드의 파생·세부 후보 10~12개를 만든다."""
    prompt = f"""
    '{keyword}'를 네이버 블로그 글감으로 쓸 때 함께 검색할 만한 연관·세부 키워드 후보 10~12개를 만드세요.
    - '{keyword}' 자체와 띄어쓰기만 다른 말은 빼세요.
    - 사람들이 실제로 검색할 만한 2~12글자의 짧은 말로 쓰세요. (시기, 대상, 방법, 제품, 지역, 비교 대상 등)
    - 설명, 번호, 따옴표 없이 쉼표(,)로만 구분해 한 줄로 출력하세요.
    """
    raw = ask_gemini(api_key, prompt).strip()
    base = " ".join(keyword.split()).lower()
    out = []
    for kw in naver_trend.parse_manual_keywords(raw):
        if kw.lower() == base or not (1 <= len(kw) <= 20) or kw in out:
            continue
        out.append(kw)
    return out[:12]

API_KEY = str(st.secrets["GEMINI_API_KEY"]).strip() if "GEMINI_API_KEY" in st.secrets else ""
BLOGGER_CLIENT_ID = str(st.secrets.get("BLOGGER_CLIENT_ID", "")).strip()
BLOGGER_CLIENT_SECRET = str(st.secrets.get("BLOGGER_CLIENT_SECRET", "")).strip()
BLOGGER_REFRESH_TOKEN = str(st.secrets.get("BLOGGER_REFRESH_TOKEN", "")).strip()
BLOGGER_BLOG_ID = str(st.secrets.get("BLOGGER_BLOG_ID", "")).strip()

with st.sidebar:
    st.header("🔑 API 및 블로그 설정")
    if API_KEY:
        st.success("✅ Gemini API 연결 완료")
    else:
        API_KEY = st.text_input("Gemini API 키:", type="password").strip()
        
    if all([BLOGGER_CLIENT_ID, BLOGGER_CLIENT_SECRET, BLOGGER_REFRESH_TOKEN, BLOGGER_BLOG_ID]):
        st.success("✅ 구글 블로거 API 연결 완료")
    else:
        st.warning("⚠️ 구글 블로거 Secrets 미설정")

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
MODELS = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]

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
            title_txt = s[4:].replace("#", "").replace("*", "").strip()
            lines_html.append(f"<h3 style='margin-top:26px; margin-bottom:10px; font-size:19px; font-weight:700;'>{title_txt}</h3>")
        elif s.startswith("## "):
            title_txt = s[3:].replace("#", "").replace("*", "").strip()
            lines_html.append(f"<h2 style='margin-top:32px; margin-bottom:12px; font-size:22px; border-bottom:2px solid rgba(255,255,255,.25); padding-bottom:6px; font-weight:700;'>{title_txt}</h2>")
        elif s.startswith("- ") or s.startswith("* "):
            item_txt = s[2:].replace("*", "").strip()
            lines_html.append(f"<p style='line-height:1.8; font-size:16px; margin-left:12px; margin-bottom:8px;'>• {item_txt}</p>")
        else:
            clean_p = s.replace("##", "").replace("**", "").strip()
            lines_html.append(f"<p style='line-height:1.85; font-size:16px; margin-bottom:14px;'>{clean_p}</p>")

    return "".join(lines_html), labels

def publish_to_blogger(title: str, content_text: str):
    if not all([BLOGGER_CLIENT_ID, BLOGGER_CLIENT_SECRET, BLOGGER_REFRESH_TOKEN, BLOGGER_BLOG_ID]):
        return False, "스트림릿 Secrets에 BLOGGER_CLIENT_ID, SECRET, REFRESH_TOKEN, BLOG_ID 4개를 등록해 주세요."

    try:
        auth_host = "oauth2" + ".googleapis.com"
        token_url = f"https://{auth_host}/token"
        token_res = requests.post(token_url, data={
            "client_id": BLOGGER_CLIENT_ID,
            "client_secret": BLOGGER_CLIENT_SECRET,
            "refresh_token": BLOGGER_REFRESH_TOKEN,
            "grant_type": "refresh_token"
        }, timeout=10).json()

        access_token = token_res.get("access_token")
        if not access_token:
            return False, f"인증 토큰 갱신 실패: {token_res}"

        clean_title = title.replace("#", "").replace("*", "").strip()
        html_body, labels = clean_and_format_post(content_text)

        api_host = "www" + ".googleapis.com"
        post_url = f"https://{api_host}/blogger/v3/blogs/{BLOGGER_BLOG_ID}/posts/"
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json"
        }
        payload = {
            "kind": "blogger#post",
            "blog": {"id": BLOGGER_BLOG_ID},
            "title": clean_title,
            "content": html_body,
            "labels": labels
        }

        res = requests.post(post_url, headers=headers, json=payload, timeout=15)
        if res.status_code not in (200, 201):
            print(f"[Blogger posts.insert 실패] status_code={res.status_code}, labels={labels}, len(title)={len(clean_title)}, res.text={res.text}", flush=True)
            if res.status_code == 400 and labels:
                retry_payload = {**payload, "labels": []}
                res = requests.post(post_url, headers=headers, json=retry_payload, timeout=15)
                print(f"[Blogger posts.insert 라벨 제외 재시도] status_code={res.status_code}, labels=[], len(title)={len(clean_title)}, res.text={res.text}", flush=True)
                if res.status_code in (200, 201):
                    labels = []
        if res.status_code in (200, 201):
            live_url = res.json().get("url", "")
            tag_str = ", ".join(labels) if labels else "없음"
            return True, f"✅ 구글 블로거 게시 완료! (자동 등록된 태그: {tag_str})\n🔗 바로 보기: {live_url}"
        else:
            raise RuntimeError(f"Blogger API {res.status_code}: {res.text}")
    except RuntimeError as e:
        return False, f"API 발행 오류: {e}"
    except Exception as e:
        return False, f"연결 오류: {e}"
def ask_gemini(api_key, prompt):
    client = genai.Client(api_key=api_key)
    last_err = None
    for m in MODELS:
        try:
            res = client.models.generate_content(model=m, contents=prompt)
            return res.text
        except Exception as e:
            last_err = e
            continue
    raise last_err

def render_seo_meta(seo):
    """화면에 SEO 메타(제목 후보 3개·검색 설명문·핵심 키워드)를 보여 준다"""
    if not seo:
        return
    if seo.get("seo_titles"):
        st.caption("SEO 제목 후보: " + " / ".join(seo["seo_titles"]))
    if seo.get("description"):
        st.caption("검색 설명문: " + seo["description"])
    if seo.get("keywords"):
        st.caption("핵심 키워드: " + ", ".join(seo["keywords"]))

def rewrite_for_naver(api_key, keyword, articles, advisor_keywords=None, trend_block=""):
    extra_blocks = ""
    if trend_block:
        extra_blocks += "\n\n    " + trend_block.replace("\n", "\n    ")
    if advisor_keywords:
        extra_blocks += (
            "\n\n    [크리에이터 어드바이저 참고 트렌드 키워드]\n    "
            + ", ".join(str(k) for k in advisor_keywords[:15])
            + f"\n    이 중 '{keyword}' 글에 자연스럽게 어울리는 것이 있으면 소재로 참고하되, 주제를 벗어나게 억지로 넣지 마세요."
        )
    prompt = f"""
    {seo_guide.SEO_PRINCIPLES}

    당신은 일 방문자 3만 명의 친근하고 소통을 잘하는 네이버 파워블로거입니다.
    아래 '{keyword}' 관련 뉴스 자료를 바탕으로 **네이버 블로그 검색 상위 노출(C-Rank/DIA)에 최적화된 글**을 새롭게 작성하세요.

    {seo_guide.SEO_HEADER_GUIDE}

    [작성 규칙]
    1. 문체: 이웃에게 다정하게 이야기하듯 부드러운 구어체('~해요', '~했어요', '~인데요')를 사용하세요.
    2. 가독성: 스마트폰으로 읽기 편하게 2~3문장마다 반드시 빈 줄(엔터)을 넣어 문단을 짧게 나누세요.
    3. 기호: 마크다운 제목 기호(#, ##, **)는 쓰지 마세요. 큰 소제목(H2)은 '■ '로 시작하고 2~4개, 세부 소제목(H3)은 '▪ '로 시작하세요.
    4. 구성:
       - 도입 2~3문장: 검색자의 궁금증을 첫 부분에서 바로 해결하도록 핵심부터
       - 본문: 공감형 인사말 -> 핵심 내용 3~4개 문단(중간에 [사진 추천: 검색할 이미지 설명] 표기). 실제 사용 상황과 구체적인 사례는 자료에 근거가 있을 때만 넣으세요(없으면 지어내지 마세요).
       - 표: 비교·정리에 필요할 때만 '| 항목 | 내용 |' 형식으로 쓰고 둘째 줄은 '| --- | --- |'로 구분하세요. 표의 숫자는 자료에 있는 것만 쓰세요.
       - 체크리스트: 독자가 확인할 점을 '□ 내용' 형식으로 2~4개.
       - 요약 및 이웃 소통 질문
       - '■ 자주 묻는 질문' 아래 '▪ Q1. 질문'과 답변 형식으로 4~5개. 앞 본문에 쓴 내용만으로 만드세요.
       - '■ 참고한 공식 자료': 자료에 나온 기관·보도자료만 적고, 올리기 전에 공식 기관 자료로 확인할 항목을 1~2줄로 안내하세요. 없는 기관명·URL·통계는 지어내지 마세요.
       - 맨 마지막 줄: #키워드 형태의 네이버 태그 10개 한 줄 정리
    {seo_guide.SEO_SOURCE_RULE}

    [참고 뉴스 자료]
    {articles}{extra_blocks}
    """
    raw = ask_gemini(api_key, prompt).strip()
    parsed = seo_guide.parse_output(raw, default_title=f"{keyword} 핵심 정리")
    naver_title = parsed["title"] or f"{keyword} 핵심 정리"
    naver_body = parsed["body"].replace("**", "").replace("##", "").replace("###", "")
    naver_body += "\n\n이 포스팅은 네이버 쇼핑 커넥트 활동의 일환으로, 판매 발생 시 수수료를 제공받습니다."
    return naver_title, naver_body, parsed

def generate_shopping_connect_review(api_key, product_name, product_features, target_audience, affiliate_link):
    prompt = f"""
    {seo_guide.SEO_PRINCIPLES}

    당신은 구매 전환율이 매우 높은 대한민국 최고의 쇼핑 리뷰 전문 네이버 파워블로거입니다.
    아래 상품 정보를 바탕으로 **네이버 블로그 검색 상위 노출과 실제 구매 클릭을 유도하는 리뷰/추천 글**을 작성하세요.

    {seo_guide.SEO_HEADER_GUIDE}

    [상품 정보]
    - 상품명: {product_name}
    - 핵심 특징 및 장점: {product_features}
    - 주요 추천 대상: {target_audience}

    [작성 규칙 - 반드시 지킬 것]
    1. 문체: 실제 사용해 보거나 꼼꼼히 비교 분석해 본 친근한 블로거의 구어체('~해요', '~더라고요', '~추천해요')를 사용하세요.
    2. 기호: 마크다운 제목 기호(#, ##, **)는 쓰지 마세요. 큰 소제목(H2)은 '■ '로 시작하고, 세부 소제목(H3)은 '▪ '로 시작하세요.
    3. 구성:
       - 도입 2~3문장: 검색자의 궁금증을 첫 부분에서 바로 해결하도록 가장 필요한 결론부터
       - '■ 핵심 장점 3가지' 아래 '▪ ' 세부 소제목으로 실생활 체감 혜택 위주로 설명(스펙 나열이 아닌) [사진 첨부: 제품 이미지]
       - 표: 비교·정리에 필요할 때만 '| 항목 | 내용 |' 형식으로 쓰고 둘째 줄은 '| --- | --- |'로 구분하세요. 표의 숫자는 아래 상품 정보에 있는 것만 쓰세요.
       - '■ 이런 분들께 추천해요'와 '■ 구매 전 체크포인트': 독자가 확인할 점을 '□ 내용' 형식으로 2~4개
       - '■ 자주 묻는 질문' 아래 '▪ Q1. 질문'과 답변 형식으로 4~5개. 앞 본문과 상품 정보에 쓴 내용만으로 만드세요.
       - '■ 참고한 공식 자료': 아래 상품 정보에 있는 내용만 적으세요. 없는 스펙·가격·인증·URL을 지어내지 마세요.
       - 마무리: 혜택가 및 상세 스펙 확인 유도 멘트
       - 맨 마지막 줄: #추천태그 10개 한 줄 정리
    {seo_guide.SEO_SOURCE_RULE}
    """
    raw = ask_gemini(api_key, prompt).strip()
    parsed = seo_guide.parse_output(raw, default_title=f"{product_name} 실사용 장점 및 가성비 추천 정리")
    s_title = parsed["title"] or f"{product_name} 실사용 장점 및 가성비 추천 정리"
    s_body = parsed["body"].replace("**", "").replace("##", "").replace("###", "")

    link_block = f"\n\n👉 {product_name} 상세 스펙 및 할인가 확인하기\n{affiliate_link}\n" if affiliate_link else "\n\n👉 [여기에 네이버 쇼핑 커넥트 링크를 붙여넣으세요]\n"
    disclaimer = "\n이 포스팅은 네이버 쇼핑 커넥트 활동의 일환으로, 판매 발생 시 수수료를 제공받습니다."
    
    body_lines = s_body.splitlines()
    if body_lines and body_lines[-1].strip().startswith("#"):
        tags_line = body_lines[-1]
        main_body = "\n".join(body_lines[:-1]).strip()
        final_body = f"{main_body}{link_block}{disclaimer}\n\n{tags_line}"
    else:
        final_body = f"{s_body}{link_block}{disclaimer}"

    return s_title, final_body, parsed

G_HOST = "news" + ".google.com"
Y_HOST = "www" + ".yna.co.kr"

CATEGORY_MAP = {
    "🔥 종합 (전체 핫이슈)": {
        "google": f"https://{G_HOST}/rss?hl=ko&gl=KR&ceid=KR:ko",
        "yna": f"https://{Y_HOST}/rss/news.xml"
    },
    "💰 경제 / 재테크 / 부동산": {
        "google": f"https://{G_HOST}/rss/search?q={urllib.parse.quote('경제')}&hl=ko&gl=KR&ceid=KR:ko",
        "yna": f"https://{Y_HOST}/rss/economy.xml"
    },
    "💻 IT / 과학 / 인공지능": {
        "google": f"https://{G_HOST}/rss/search?q={urllib.parse.quote('인공지능')}&hl=ko&gl=KR&ceid=KR:ko",
        "yna": f"https://{Y_HOST}/rss/industry.xml"
    },
    "🏛️ 사회 / 생활 / 사건사고": {
        "google": f"https://{G_HOST}/rss/search?q={urllib.parse.quote('사회')}&hl=ko&gl=KR&ceid=KR:ko",
        "yna": f"https://{Y_HOST}/rss/society.xml"
    },
    "🎬 연예 / 대중문화": {
        "google": f"https://{G_HOST}/rss/search?q={urllib.parse.quote('연예')}&hl=ko&gl=KR&ceid=KR:ko",
        "yna": f"https://{Y_HOST}/rss/entertainment.xml"
    },
    "⚽ 스포츠": {
        "google": f"https://{G_HOST}/rss/search?q={urllib.parse.quote('스포츠')}&hl=ko&gl=KR&ceid=KR:ko",
        "yna": f"https://{Y_HOST}/rss/sports.xml"
    }
}

def parse_feed(url, limit=12):
    res = requests.get(url, headers=HEADERS, timeout=10)
    res.encoding = "utf-8"
    soup = BeautifulSoup(res.text, "html.parser")
    return [item.find("title").get_text(strip=True) for item in soup.find_all("item")[:limit] if item.find("title")]

def fetch_category_news(category_name):
    google_list, korea_list = [], []
    urls = CATEGORY_MAP[category_name]
    try:
        google_list = [t.rsplit(" - ", 1)[0] for t in parse_feed(urls["google"], limit=12)]
    except Exception:
        pass
    try:
        korea_list = parse_feed(urls["yna"], limit=12)
    except Exception:
        pass
    return google_list, korea_list

def extract_top10_keywords(api_key, category_name, news_list):
    if not news_list:
        raise ValueError("실시간 뉴스 헤드라인을 불러오지 못했습니다.")
    prompt = f"""
    [분야: {category_name}]
    {chr(10).join(news_list)}
    위 뉴스 목록에서만 유튜브와 블로그 조회수가 잘 나올 2~6글자 명사형 핵심 키워드 10개를 추출하세요.
    설명이나 번호 없이 쉼표(,)로만 구분해 한 줄로 출력하세요.
    """
    raw_text = ask_gemini(api_key, prompt).strip()
    clean_text = re.sub(r"[\n\r\d\.\-\*]", " ", raw_text)
    return [kw.strip() for kw in clean_text.split(",") if 1 <= len(kw.strip()) <= 15][:10]

def fetch_keyword_articles(keyword):
    search_url = f"https://{G_HOST}/rss/search?q={urllib.parse.quote(keyword)}&hl=ko&gl=KR&ceid=KR:ko"
    res = requests.get(search_url, headers=HEADERS, timeout=10)
    res.encoding = "utf-8"
    soup = BeautifulSoup(res.text, "html.parser")
    combined = []
    for item in soup.find_all("item")[:8]:
        t = item.find("title")
        p = item.find("pubdate")
        l = item.find("link")
        if t:
            pub_str = f" ({p.get_text(strip=True)})" if p else ""
            link_str = f"\n  └ 참고링크: {l.get_text(strip=True)}" if l else ""
            combined.append(f"[구글뉴스] {t.get_text(strip=True)}{pub_str}{link_str}")
    if not combined:
        raise ValueError("해당 키워드로 수집된 기사가 없습니다.")
    return "\n\n".join(combined)
def generate_all_contents(api_key, category_name, keyword, news_context):
    prompt = f"""
    당신은 구독자 100만 명을 보유한 '{category_name}' 전문 유튜버이자, 일 방문자 5만 명의 파워블로거입니다.
    '{keyword}' 관련 아래 최신 뉴스 자료를 바탕으로 **유튜브 콘텐츠**와 **블로그 포스팅**을 모두 작성하세요.
    반드시 아래 세 개의 구분선(===PURE_SCRIPT_START===, ===BLOG_TITLE_START===, ===BLOG_POST_START===)을 정확히 지키세요.

    ### 1. 유튜브 제목 추천 5개
    ### 2. 유튜브 썸네일 문구 추천 3개 (10자 이내)
    ### 3. 유튜브 편집 가이드 포함 대본 ([화면 추천: 키워드] 표기)

    ===PURE_SCRIPT_START===
    (여기는 Vrew AI 성우가 바로 읽을 수 있도록 괄호, 소제목, 기호 없이 순수 내레이션 대사만 5분 분량(약 2,300자) 구어체로 작성하세요.)

    ===BLOG_TITLE_START===
    (여기는 검색 상위 노출에 가장 유리한 최종 추천 블로그 제목 단 1개만 기호 없이 한 줄로 출력하세요. 검색 키워드를 앞쪽에 넣고 35자 안, 날짜는 쓰지 마세요.)

    ===BLOG_POST_START===
    (여기는 구글 블로거에 바로 올릴 수 있는 SEO 최적화 블로그 본문입니다. 아래 지시서와 형식을 반드시 지키세요.)
    {seo_guide.SEO_PRINCIPLES}

    [SEO 메타 줄 - 본문 맨 앞에 아래 3줄을 한 줄씩 쓰고, 빈 줄 하나 뒤에 본문을 시작하세요. TITLE 줄은 위 ===BLOG_TITLE_START===에 쓴 제목이 최종 추천 제목이므로 여기서는 쓰지 않습니다]
    SEO_TITLES: SEO 제목 후보 1 | SEO 제목 후보 2 | SEO 제목 후보 3
    SEARCH_DESC: 검색 설명문 (150자 안, 글의 핵심 답을 담은 한두 문장)
    KEYWORDS: 핵심 키워드1, 핵심 키워드2, 핵심 키워드3

    [본문 형식]
    - 도입부: 검색자의 궁금증을 첫 부분에서 해결하도록 핵심 결론부터 2~3문장.
    - **본론 (## 소제목 3~4개 구성):** 핵심 팩트 정리, 배경 및 원인, 전문가/대중 반응, 향후 전망을 가독성 좋게 문단으로 작성. 필요하면 '### ' H3 소제목으로 세부 항목을 나누세요.
    - 실제 사용 상황과 구체적인 사례는 아래 [참고 뉴스 자료]에 근거가 있을 때만 넣으세요(없으면 지어내지 마세요).
    - 표: 비교·정리가 필요할 때만 '| 항목 | 내용 |' 형식으로 쓰고 둘째 줄은 '| --- | --- |'로 구분하세요. 표의 숫자는 자료에 있는 것만 쓰세요.
    - 체크리스트: 독자가 확인할 점을 '- [ ] 내용' 형식으로 2~4개.
    - **결론 및 요약:** 핵심 3줄 요약 및 댓글 유도 멘트
    - '## 자주 묻는 질문' 아래 '### Q1. 질문'과 답변 형식으로 4~5개. 앞 본문에 쓴 내용만으로 만드세요.
    - '## 참고한 공식 자료': 아래 [참고 뉴스 자료]에 나온 자료만 적으세요. 없는 기관명·URL·통계는 지어내지 마세요.
    - **추천 해시태그 10개:** #키워드 형태로 맨 마지막 줄에 한 줄로 정리
    {seo_guide.SEO_SOURCE_RULE}

    [참고 뉴스 자료]
    {news_context}
    """
    full_text = ask_gemini(api_key, prompt).strip()
    
    guide_part, pure_part, blog_title, blog_part = full_text, "", f"{keyword} 총정리 및 최신 이슈 분석", ""
    if "===PURE_SCRIPT_START===" in full_text and "===BLOG_POST_START===" in full_text:
        p1, rest = full_text.split("===PURE_SCRIPT_START===", 1)
        if "===BLOG_TITLE_START===" in rest:
            p2, rest2 = rest.split("===BLOG_TITLE_START===", 1)
            t_part, p3 = rest2.split("===BLOG_POST_START===", 1)
            if t_part.strip():
                blog_title = t_part.strip().splitlines()[0].replace("#", "").replace("*", "").strip()
                blog_title = re.sub(r"^(?:TITLE|제목)\s*[:：]\s*", "", blog_title).strip() or blog_title
        else:
            p2, p3 = rest.split("===BLOG_POST_START===", 1)
        guide_part = p1.strip()
        pure_part = re.sub(r"\[.*?\]", "", p2).strip()
        blog_part = p3.strip()
    else:
        pure_part = re.sub(r"\[.*?\]", "", full_text).strip()
        blog_part = full_text

    parsed = seo_guide.parse_output(blog_part, default_title=blog_title)
    if parsed["title"]:
        blog_title = parsed["title"].replace("#", "").replace("*", "").strip() or blog_title
    blog_part = parsed["body"]
    seo_meta = {**parsed, "title": blog_title}
    seo_guide.print_seo_meta("블로그", seo_meta)

    return guide_part, pure_part, blog_title, blog_part, seo_meta

st.title("🎬 유튜브 & 블로그 핫이슈·쇼핑 커넥트 생성기")

defaults = {
    "trends": [], "breaking": [], "top10_keywords": [], "selected_kw": "",
    "current_cat": "🔥 종합 (전체 핫이슈)", "generated": None, "naver_post": None, "shop_review": None,
    "creator_advisor_keywords": [], "related_candidates": None
}
for key, default in defaults.items():
    if key not in st.session_state:
        st.session_state[key] = default

main_tab1, main_tab2 = st.tabs(["📰 핫이슈 콘텐츠 & 구글·네이버 자동발행", "🛍️ 네이버 쇼핑 커넥트 수익 리뷰 생성기"])

with main_tab1:
    with st.expander("📊 네이버 데이터랩 · 크리에이터 어드바이저", expanded=False):
        if naver_trend.is_configured():
            st.success("✅ 네이버 데이터랩 연결됨 (NAVER API HUB 검색어 트렌드)")
        else:
            st.warning("NCP 키 미설정 — Secrets에 NAVER_HUB_API_KEY_ID / NAVER_HUB_API_KEY 추가 시 활성화")
        st.caption("크리에이터 어드바이저 트렌드 탭의 키워드를 붙여넣거나 CSV/TXT/JSON 파일로 올린 뒤 저장을 누르면, 키워드 선택과 네이버 리라이팅에 참고해요.")
        advisor_text = st.text_area(
            "크리에이터 어드바이저 트렌드 키워드 붙여넣기:",
            height=90,
            placeholder="예: 환율, 김장, 연말정산 (쉼표나 줄바꿈으로 구분)",
            key="creator_advisor_text_input",
        )
        advisor_file = st.file_uploader(
            "또는 파일 올리기 (CSV / TXT / JSON)",
            type=["csv", "txt", "json"],
            key="creator_advisor_file",
        )
        adv_col1, adv_col2 = st.columns(2)
        if adv_col1.button("📥 입력·파일 키워드 저장", use_container_width=True):
            new_keywords = naver_trend.parse_manual_keywords(advisor_text)
            if advisor_file is not None:
                try:
                    uploaded_keywords = naver_trend.parse_uploaded_keywords(advisor_file.getvalue(), advisor_file.name)
                except Exception:
                    uploaded_keywords = []
                seen = {k.lower() for k in new_keywords}
                for k in uploaded_keywords:
                    if k.lower() not in seen:
                        seen.add(k.lower())
                        new_keywords.append(k)
            if new_keywords:
                st.session_state["creator_advisor_keywords"] = new_keywords[:100]
                st.success(f"크리에이터 어드바이저 키워드 {len(st.session_state['creator_advisor_keywords'])}개를 저장했어요.")
            else:
                st.warning("키워드를 찾지 못했어요. 쉼표나 줄바꿈으로 구분해 넣거나 CSV/TXT/JSON 파일을 올려 주세요.")
        if adv_col2.button("🗑 저장한 키워드 비우기", use_container_width=True):
            st.session_state["creator_advisor_keywords"] = []
        advisor_keywords = st.session_state.get("creator_advisor_keywords") or []
        if advisor_keywords:
            st.markdown(f"**저장된 트렌드 키워드 {len(advisor_keywords)}개** · 누르면 2단계 키워드 입력칸에 들어가요")
            chip_cols = st.columns(5)
            for idx, kw in enumerate(advisor_keywords[:30]):
                with chip_cols[idx % 5]:
                    if st.button(kw, key=f"advisor_kw_{idx}", use_container_width=True):
                        st.session_state.selected_kw = kw
    st.subheader("💬 오늘의 단톡방 키워드")
    render_chat_signals(load_chat_signals())
    st.divider()
    st.header("1단계: 분야 선택 & 핵심 키워드 TOP 10 추출")
    selected_category = st.selectbox("분야 선택:", list(CATEGORY_MAP.keys()))

    if st.button(f"🔄 [{selected_category}] 뉴스 수집 및 키워드 10개 뽑기", type="primary"):
        if not API_KEY:
            st.warning("API 키를 설정해 주세요.")
        else:
            with st.spinner("수집 및 분석 중..."):
                try:
                    g_list, k_list = fetch_category_news(selected_category)
                    st.session_state.trends, st.session_state.breaking = g_list, k_list
                    st.session_state.current_cat = selected_category
                    st.session_state.top10_keywords = extract_top10_keywords(API_KEY, selected_category, g_list + k_list)
                    st.success(f"뉴스 {len(g_list + k_list)}건 수집 및 키워드 10개 추출 완료")
                except Exception as e:
                    st.error(f"오류: {e}")

    if st.session_state.top10_keywords:
        cols = st.columns(5)
        for idx, kw in enumerate(st.session_state.top10_keywords):
            with cols[idx % 5]:
                if st.button(f"#{idx+1} {kw}", key=f"kw_{idx}", use_container_width=True):
                    st.session_state.selected_kw = kw
        if naver_trend.is_configured():
            top_trend = load_search_trend(tuple(st.session_state.top10_keywords), 90)
            if top_trend:
                ranked_top = naver_trend.rank_candidates(st.session_state.top10_keywords, top_trend)
                st.markdown("**📊 네이버 검색 관심도 (최근 90일 조회)**")
                st.caption("기간 내 최댓값=100 기준 상대 비율(절대 검색량 아님) · 최근 30일 평균이 높은 순 · 5개를 넘으면 기준 키워드를 함께 넣어 비교")
                st.dataframe(
                    [{
                        "순위": r["rank"],
                        "키워드": r["keyword"],
                        "최근 30일 평균(상대값)": r["avg_recent_30"] if r["has_data"] else "—",
                        "직전 대비 상승배수": f"{r['surge_ratio']:.2f}배" if r.get("surge_ratio") is not None else "—",
                        "최근값": r["latest_ratio"] if r.get("latest_ratio") is not None else "—",
                    } for r in ranked_top],
                    hide_index=True,
                    use_container_width=True,
                )
            else:
                st.caption("데이터랩에서 이번 키워드들의 관심도를 불러오지 못했어요.")
        else:
            st.caption("📊 네이버 데이터랩은 Secrets에 NAVER_HUB_API_KEY_ID / NAVER_HUB_API_KEY를 넣으면 최근 30일 평균·상승배수를 여기에 보여 줘요.")

    if st.session_state.trends or st.session_state.breaking:
        with st.expander("📰 수집된 실시간 뉴스 원문 보기"):
            c1, c2 = st.columns(2)
            with c1:
                for i, t in enumerate(st.session_state.trends, 1):
                    st.write(f"{i}. {t}")
            with c2:
                for i, k in enumerate(st.session_state.breaking, 1):
                    st.write(f"{i}. {k}")

    st.divider()
    st.header("2단계: 유튜브 대본 & 블로그 포스팅 동시 생성")
    selected_keyword = st.text_input("키워드 입력:", value=st.session_state.selected_kw)
    selected_keyword_clean = selected_keyword.strip()

    if selected_keyword_clean and naver_trend.is_configured():
        sel_trend = load_search_trend((selected_keyword_clean,), 90)
        sel_info = sel_trend.get(selected_keyword_clean)
        if sel_info and sel_info.get("points"):
            st.markdown(f"**📈 '{selected_keyword_clean}' 최근 90일 검색 관심도 추이**")
            st.caption("기간 내 최댓값=100 기준 상대 비율(절대 검색량 아님) · 세로축 0~100")
            st.line_chart(
                [{"기간": p["period"], "관심도(상대값 0~100)": p["ratio"]} for p in sel_info["points"]],
                x="기간",
                y="관심도(상대값 0~100)",
                height=220,
            )
        else:
            st.caption("데이터랩에서 이 키워드의 추이를 불러오지 못했어요.")

    if st.button("🔎 연관 키워드 후보 확장·검증", use_container_width=True):
        if not selected_keyword_clean:
            st.warning("먼저 2단계 키워드를 입력해 주세요.")
        elif not API_KEY:
            st.warning("Gemini API 키를 설정해 주세요.")
        else:
            with st.spinner("연관 후보를 만들고 데이터랩으로 비교 중..."):
                try:
                    cands = expand_related_keywords(API_KEY, selected_keyword_clean)
                    if not cands:
                        st.warning("후보 키워드를 만들지 못했어요. 잠시 뒤 다시 시도해 주세요.")
                    else:
                        cand_trend = load_search_trend(tuple(cands), 90) if naver_trend.is_configured() else {}
                        st.session_state.related_candidates = {
                            "kw": selected_keyword_clean, "candidates": cands, "trend": cand_trend
                        }
                except Exception as e:
                    st.error(f"연관 키워드 오류: {e}")

    rc = st.session_state.get("related_candidates")
    if rc and rc.get("kw") == selected_keyword_clean and rc.get("candidates"):
        st.markdown(f"**'{rc['kw']}' 연관 키워드 후보 {len(rc['candidates'])}개**")
        if rc.get("trend"):
            ranked_c = naver_trend.rank_candidates(rc["candidates"], rc["trend"])
            st.caption("데이터랩 공식 API 관심도 순위 · 기간 내 최댓값=100 기준 상대 비율(절대 검색량 아님)")
            st.dataframe(
                [{
                    "순위": r["rank"],
                    "후보 키워드": r["keyword"],
                    "최근 30일 평균(상대값)": r["avg_recent_30"] if r["has_data"] else "—",
                    "직전 대비 상승배수": f"{r['surge_ratio']:.2f}배" if r.get("surge_ratio") is not None else "—",
                    "최근값": r["latest_ratio"] if r.get("latest_ratio") is not None else "—",
                } for r in ranked_c],
                hide_index=True,
                use_container_width=True,
            )
        else:
            if not naver_trend.is_configured():
                st.caption("NCP 키(NAVER_HUB_API_KEY_ID / NAVER_HUB_API_KEY)를 넣으면 이 후보들의 데이터랩 관심도 순위를 비교해 줘요.")
            else:
                st.caption("데이터랩 관심도 비교는 불러오지 못했어요. 후보 목록만 보여 드려요.")
            st.markdown(" · ".join(rc["candidates"]))
        pick_cols = st.columns(4)
        for idx, kw in enumerate(rc["candidates"][:12]):
            with pick_cols[idx % 4]:
                if st.button(kw, key=f"rel_kw_{idx}", use_container_width=True):
                    st.session_state.selected_kw = kw

    if st.button("✨ 유튜브 대본 + 블로그 글 한 번에 생성하기", type="primary"):
        if not API_KEY or not selected_keyword:
            st.warning("API 키와 키워드를 확인해 주세요.")
        else:
            with st.spinner("유튜브 5분 대본과 블로그 포스팅을 동시에 작성 중..."):
                try:
                    articles = fetch_keyword_articles(selected_keyword)
                    guide, pure, b_title, blog, seo_meta = generate_all_contents(API_KEY, st.session_state.current_cat, selected_keyword, articles)
                    st.session_state.generated = {
                        "kw": selected_keyword, "guide": guide, "pure": pure,
                        "b_title": b_title, "blog": blog, "articles": articles, "seo": seo_meta
                    }
                    st.session_state.naver_post = None
                except Exception as e:
                    st.error(f"오류: {e}")

    if st.session_state.generated:
        gen = st.session_state.generated
        t1, t2, t3, t4, t5 = st.tabs([
            "✍️ 구글 블로거 자동발행",
            "🟢 네이버 블로그 전용 변환",
            "🎙️ Vrew 순수 더빙 대사",
            "📝 유튜브 제목·썸네일·가이드",
            "📰 참고 기사 및 원문 링크"
        ])
        with t1:
            st.subheader("🚀 구글 블로거 원클릭 자동 발행")
            render_seo_meta(gen.get("seo"))
            edit_title = st.text_input("구글 블로거 제목:", value=gen["b_title"])
            edit_body = st.text_area("구글 블로거 본문:", value=gen["blog"], height=380)
            
            c_pub1, c_pub2 = st.columns(2)
            if c_pub1.button("📤 구글 블로거 즉시 자동 업로드", type="primary", use_container_width=True):
                with st.spinner("태그 추출 및 구글 블로거 업로드 중..."):
                    ok, res_msg = publish_to_blogger(edit_title, edit_body)
                if ok:
                    st.success(res_msg)
                else:
                    st.error(res_msg)
            c_pub2.download_button("💾 구글 블로거 글(.txt) 다운로드", f"{edit_title}\n\n{edit_body}", f"{gen['kw']}_구글블로그.txt", use_container_width=True)

        with t2:
            st.subheader("🟢 네이버 블로그 상위노출 맞춤 리라이팅")
            st.caption("구글 블로거 글과 중복 문서로 걸리지 않도록 친근한 구어체(~해요)와 짧은 문단, 공정위 문구 포함 형식으로 새로 작성합니다.")
            if st.button("🔄 네이버 블로그 전용 글 새로 생성하기", type="primary", use_container_width=True):
                with st.spinner("네이버 블로그 스타일로 새롭게 작성 중..."):
                    try:
                        n_title, n_body, n_seo = rewrite_for_naver(
                            API_KEY, gen["kw"], gen["articles"],
                            advisor_keywords=st.session_state.get("creator_advisor_keywords") or [],
                            trend_block=naver_trend.format_trend_block(load_search_trend((gen["kw"],), 90)) if naver_trend.is_configured() else "",
                        )
                        st.session_state.naver_post = {"title": n_title, "body": n_body, "seo": n_seo}
                    except Exception as e:
                        st.error(f"변환 오류: {e}")

            if st.session_state.naver_post:
                np_data = st.session_state.naver_post
                render_seo_meta(np_data.get("seo"))
                st.markdown("**📌 네이버 제목 (오른쪽 복사 아이콘 클릭)**")
                st.code(np_data["title"], language=None)
                st.markdown("**📝 네이버 본문 + 공정위 문구 + 태그 (오른쪽 복사 아이콘 클릭 후 바로 붙여넣기)**")
                st.code(np_data["body"], language=None)
                st.download_button("💾 네이버 블로그 글(.txt) 다운로드", f"{np_data['title']}\n\n{np_data['body']}", f"{gen['kw']}_네이버블로그.txt")

        with t3:
            st.text_area("순수 대사 (복사해서 Vrew에 붙여넣기)", gen["pure"], height=450)
            st.download_button("💾 순수 더빙 대사(.txt) 다운로드", gen["pure"], f"{gen['kw']}_유튜브순수대사.txt")

        with t4:
            st.markdown(gen["guide"])
            st.download_button("💾 유튜브 기획·가이드(.txt) 다운로드", gen["guide"], f"{gen['kw']}_유튜브가이드.txt")

        with t5:
            st.text_area("수집된 최신 기사 및 출처 링크", gen["articles"], height=400)

with main_tab2:
    st.subheader("🛍️ 네이버 쇼핑 커넥트 고전환 리뷰 자동 생성기")
    st.caption("네이버 브랜드 커넥트에서 발급받은 상품명과 링크를 입력하면, 검색 상위 노출용 구어체 후기와 공정위 필수 문구가 완성됩니다.")

    sc_name = st.text_input("상품명 (예: 로보락 S8 MaxV Ultra 로봇청소기):", placeholder="검색 키워드가 될 정확한 상품명을 적어주세요")
    sc_feat = st.text_area("상품 핵심 특징 / 장점 / 가격 혜택 (간단히 메모):", placeholder="예: 자동 물걸레 세척 및 건조, 흡입력 10000Pa, 오늘 브랜드데이 20만원 할인 중", height=100)
    sc_col1, sc_col2 = st.columns(2)
    sc_target = sc_col1.text_input("추천 대상:", value="맞벌이 부부, 육아 가정, 집안일 시간을 줄이고 싶은 분")
    sc_link = sc_col2.text_input("네이버 쇼핑 커넥트 발급 링크:", placeholder="https://naver.me...")

    if st.button("✨ 쇼핑 커넥트 수익형 리뷰 생성하기", type="primary", use_container_width=True):
        if not API_KEY or not sc_name:
            st.warning("API 키와 상품명을 입력해 주세요.")
        else:
            with st.spinner("구매 전환율을 높이는 네이버 블로그 리뷰 작성 중..."):
                try:
                    r_title, r_body, r_seo = generate_shopping_connect_review(API_KEY, sc_name, sc_feat, sc_target, sc_link)
                    st.session_state.shop_review = {"title": r_title, "body": r_body, "name": sc_name, "seo": r_seo}
                except Exception as e:
                    st.error(f"생성 오류: {e}")

    if st.session_state.shop_review:
        sr = st.session_state.shop_review
        st.divider()
        render_seo_meta(sr.get("seo"))
        st.markdown("**📌 네이버 블로그 제목 (오른쪽 복사 아이콘 클릭)**")
        st.code(sr["title"], language=None)
        st.markdown("**📝 네이버 블로그 본문 + 상품 링크 + 공정위 문구 + 태그 (오른쪽 복사 아이콘 클릭)**")
        st.code(sr["body"], language=None)
        st.download_button("💾 리뷰 글(.txt) 다운로드", f"{sr['title']}\n\n{sr['body']}", f"{sr['name']}_쇼핑커넥트리뷰.txt")
