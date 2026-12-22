import streamlit as st
import requests
from bs4 import BeautifulSoup
import urllib.parse
import re
import time
from google import genai

st.set_page_config(page_title="유튜브 & 블로그 핫이슈 자동 생성기", page_icon="🎬", layout="wide")

API_KEY = str(st.secrets["GEMINI_API_KEY"]).strip() if "GEMINI_API_KEY" in st.secrets else ""

with st.sidebar:
    st.header("🔑 API 설정")
    if API_KEY:
        st.success("✅ API 키 연결 완료")
    else:
        API_KEY = st.text_input("Gemini API 키:", type="password").strip()

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
MODELS = ["gemini-3.5-flash-lite", "gemini-2.5-flash", "gemini-2.5-pro"]

def ask_gemini(api_key, prompt):
    client = genai.Client(api_key=api_key)
    last_err = None
    for m in MODELS:
        for _ in range(2):
            try:
                res = client.models.generate_content(model=m, contents=prompt)
                return res.text
            except Exception as e:
                last_err = e
                time.sleep(1.5)
    raise last_err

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
    반드시 아래 두 개의 구분선(===PURE_SCRIPT_START===, ===BLOG_POST_START===)을 정확히 지키세요.

    ### 1. 유튜브 제목 추천 5개
    ### 2. 유튜브 썸네일 문구 추천 3개 (10자 이내)
    ### 3. 유튜브 편집 가이드 포함 대본 ([화면 추천: 키워드] 표기)

    ===PURE_SCRIPT_START===
    (여기는 Vrew AI 성우가 바로 읽을 수 있도록 괄호, 소제목, 기호 없이 순수 내레이션 대사만 5분 분량(약 2,300자) 구어체로 작성하세요.)

    ===BLOG_POST_START===
    (여기는 네이버 블로그·티스토리에 바로 복사해 올릴 수 있는 검색 상위노출(SEO) 최적화 블로그 글입니다. 아래 형식을 반드시 지키세요.)
    - **추천 블로그 제목 3개** (검색 키워드 '{keyword}'를 앞쪽에 배치)
    - **서론:** 독자의 공감을 이끌어내는 도입부
    - **본론 (소제목 3~4개 구성):** 핵심 팩트 정리, 배경 및 원인, 전문가/대중 반응, 향후 전망을 가독성 좋게 문단으로 작성. 각 문단 사이에 `[사진 첨부 추천: 검색할 이미지 키워드 및 캡션 문구]` 표기
    - **결론 및 요약:** 핵심 3줄 요약 및 댓글 유도 멘트
    - **추천 해시태그 10개:** #키워드 형태로 한 줄 정리

    [참고 뉴스 자료]
    {news_context}
    """
    full_text = ask_gemini(api_key, prompt).strip()
    
    guide_part, pure_part, blog_part = full_text, "", ""
    if "===PURE_SCRIPT_START===" in full_text and "===BLOG_POST_START===" in full_text:
        p1, rest = full_text.split("===PURE_SCRIPT_START===", 1)
        p2, p3 = rest.split("===BLOG_POST_START===", 1)
        guide_part = p1.strip()
        pure_part = re.sub(r"\[.*?\]", "", p2).strip()
        blog_part = p3.strip()
    else:
        pure_part = re.sub(r"\[.*?\]", "", full_text).strip()
        blog_part = full_text

    return guide_part, pure_part, blog_part

st.title("🎬 유튜브 & 블로그 핫이슈 원스톱 자동 생성기")

for key, default in [("trends", []), ("breaking", []), ("top10_keywords", []), ("selected_kw", ""), ("current_cat", "🔥 종합 (전체 핫이슈)")]:
    if key not in st.session_state:
        st.session_state[key] = default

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

if st.button("✨ 유튜브 대본 + 블로그 글 한 번에 생성하기", type="primary"):
    if not API_KEY or not selected_keyword:
        st.warning("API 키와 키워드를 확인해 주세요.")
    else:
        with st.spinner("유튜브 5분 대본과 블로그 포스팅을 동시에 작성 중..."):
            try:
                articles = fetch_keyword_articles(selected_keyword)
                guide, pure, blog = generate_all_contents(API_KEY, st.session_state.current_cat, selected_keyword, articles)
                
                t1, t2, t3, t4 = st.tabs([
                    "🎙️ Vrew 순수 더빙 대사",
                    "✍️ 블로그 포스팅 글",
                    "📝 유튜브 제목·썸네일·가이드",
                    "📰 참고 기사 및 원문 링크"
                ])
                with t1:
                    st.text_area("순수 대사 (복사해서 Vrew에 붙여넣기)", pure, height=450)
                    st.download_button("💾 순수 더빙 대사(.txt) 다운로드", pure, f"{selected_keyword}_유튜브순수대사.txt")
                with t2:
                    st.markdown(blog)
                    st.download_button("💾 블로그 포스팅(.txt) 다운로드", blog, f"{selected_keyword}_블로그포스팅.txt")
                with t3:
                    st.markdown(guide)
                    st.download_button("💾 유튜브 기획·가이드(.txt) 다운로드", guide, f"{selected_keyword}_유튜브가이드.txt")
                with t4:
                    st.text_area("수집된 최신 기사 및 출처 링크", articles, height=400)
            except Exception as e:
                st.error(f"오류: {e}")
