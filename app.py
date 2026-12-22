import streamlit as st
import requests
from bs4 import BeautifulSoup
import urllib.parse
import re
from google import genai

st.set_page_config(page_title="유튜브 5분 핫이슈 대본 생성기", page_icon="🎬", layout="wide")

API_KEY = str(st.secrets["GEMINI_API_KEY"]).strip() if "GEMINI_API_KEY" in st.secrets else ""

with st.sidebar:
    st.header("🔑 API 설정")
    if API_KEY:
        st.success("✅ API 키 연결 완료")
    else:
        API_KEY = st.text_input("Gemini API 키:", type="password").strip()

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
MODELS = ["gemini-3.5-flash-lite", "gemini-2.5-flash", "gemini-2.5-flash-lite"]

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


# 경로가 잘리지 않도록 분리 조립
G_HOST = "news" + ".google.com"
Y_HOST = "www.yna.co.kr"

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
    client = genai.Client(api_key=api_key)
    prompt = f"""
    [분야: {category_name}]
    {chr(10).join(news_list)}
    위 뉴스 목록에서만 유튜브 조회수가 잘 나올 2~6글자 명사형 핵심 키워드 10개를 추출하세요.
    설명이나 번호 없이 쉼표(,)로만 구분해 한 줄로 출력하세요.
    """
    response = client.models.generate_content(model=MODEL_NAME, contents=prompt)
    clean_text = re.sub(r"[\n\r\d\.\-\*]", " ", response.text.strip())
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
        if t:
            combined.append(f"[구글뉴스] {t.get_text(strip=True)} ({p.get_text(strip=True) if p else ''})")
    if not combined:
        raise ValueError("해당 키워드로 수집된 기사가 없습니다.")
    return "\n\n".join(combined)

def generate_5min_script(api_key, category_name, keyword, news_context):
    client = genai.Client(api_key=api_key)
    prompt = f"""
    유튜브 '{category_name}' 전문 작가로서 '{keyword}' 관련 아래 기사를 바탕으로 5분 분량(약 2,300자) 영상 기획안과 대본을 작성하세요.
    반드시 구분선(===PURE_SCRIPT_START===)을 지키세요.

    ### 1. 유튜브 제목 추천 5개
    ### 2. 썸네일 문구 추천 3개 (10자 이내)
    ### 3. 편집 가이드 포함 대본 ([화면 추천: 키워드] 표기)

    ===PURE_SCRIPT_START===
    (여기는 Vrew AI 성우가 바로 읽을 수 있도록 괄호, 소제목, 기호 없이 순수 내레이션 대사만 구어체로 작성하세요.)
    
    [자료]
    {news_context}
    """
    response = client.models.generate_content(model=MODEL_NAME, contents=prompt)
    full_text = response.text.strip()
    if "===PURE_SCRIPT_START===" in full_text:
        guide_part, pure_part = full_text.split("===PURE_SCRIPT_START===", 1)
        return guide_part.strip(), re.sub(r"\[.*?\]", "", pure_part).strip()
    return full_text, re.sub(r"\[.*?\]", "", full_text).strip()

st.title("🎬 분야별 핫이슈 키워드 추출 & 5분 유튜브 대본 생성기")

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
st.header("2단계: 5분 대본 & 순수 더빙 대사 생성")
selected_keyword = st.text_input("키워드 입력:", value=st.session_state.selected_kw)

if st.button("✨ 대본 및 더빙용 순수 대사 생성", type="primary"):
    if not API_KEY or not selected_keyword:
        st.warning("API 키와 키워드를 확인해 주세요.")
    else:
        with st.spinner("대본 작성 중..."):
            try:
                articles = fetch_keyword_articles(selected_keyword)
                guide, pure = generate_5min_script(API_KEY, st.session_state.current_cat, selected_keyword, articles)
                t1, t2, t3 = st.tabs(["🎙️ Vrew 더빙용 순수 대사", "📝 제목·썸네일·편집 가이드", "📰 참고 기사"])
                with t1:
                    st.text_area("순수 대사", pure, height=450)
                    st.download_button("💾 순수 대사(.txt) 다운로드", pure, f"{selected_keyword}_순수대사.txt")
                with t2:
                    st.markdown(guide)
                    st.download_button("💾 기획·가이드(.txt) 다운로드", guide, f"{selected_keyword}_가이드.txt")
                with t3:
                    st.text_area("수집 기사", articles, height=400)
            except Exception as e:
                st.error(f"오류: {e}")
