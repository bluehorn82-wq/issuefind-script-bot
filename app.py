import streamlit as st
import requests
from bs4 import BeautifulSoup
import urllib.parse
import re
from google import genai

st.set_page_config(page_title="유튜브 5분 핫이슈 대본 생성기", page_icon="🎬", layout="wide")

# 1. Secrets에서 API 키 불러오기
API_KEY = ""
if "GEMINI_API_KEY" in st.secrets:
    API_KEY = str(st.secrets["GEMINI_API_KEY"]).strip()

with st.sidebar:
    st.header("🔑 API 설정")
    if API_KEY:
        st.success("✅ 서버 금고(Secrets)에 API 키가 정상 연결되었습니다.")
    else:
        API_KEY = st.text_input("Gemini API 키를 입력하세요:", type="password").strip()
        st.info("Secrets 설정이 안 되어 있을 때만 여기에 입력하세요.")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}
MODEL_NAME = "gemini-3.5-flash-lite"

# 2. 분야별 공식 RSS 전체 경로 매핑 (경로 잘림 원천 방지)
G_BASE = "https://google.com"
G_TAIL = "?hl=ko&gl=KR&ceid=KR:ko"
Y_BASE = "https://yna.co.kr"
S_BASE = "https://sbs.co.kr"

CATEGORY_FEEDS = {
    "🔥 종합 (전체 핫이슈)": {
        "google": f"{G_BASE}{G_TAIL}",
        "korea": f"{Y_BASE}/news.xml",
        "backup": f"{S_BASE}01"
    },
    "💰 경제 / 재테크 / 부동산": {
        "google": f"{G_BASE}/headlines/section/topic/BUSINESS{G_TAIL}",
        "korea": f"{Y_BASE}/economy.xml",
        "backup": f"{S_BASE}02"
    },
    "💻 IT / 과학 / 인공지능": {
        "google": f"{G_BASE}/headlines/section/topic/TECHNOLOGY{G_TAIL}",
        "korea": f"{Y_BASE}/industry.xml",
        "backup": f"{S_BASE}08"
    },
    "🏛️ 사회 / 생활 / 사건사고": {
        "google": f"{G_BASE}/headlines/section/topic/NATION{G_TAIL}",
        "korea": f"{Y_BASE}/society.xml",
        "backup": f"{S_BASE}03"
    },
    "🎬 연예 / 대중문화": {
        "google": f"{G_BASE}/headlines/section/topic/ENTERTAINMENT{G_TAIL}",
        "korea": f"{Y_BASE}/entertainment.xml",
        "backup": f"{S_BASE}14"
    },
    "⚽ 스포츠": {
        "google": f"{G_BASE}/headlines/section/topic/SPORTS{G_TAIL}",
        "korea": f"{Y_BASE}/sports.xml",
        "backup": f"{S_BASE}09"
    }
}

# 3. 실시간 뉴스 수집 & 키워드 10개 추출 함수
def parse_feed(url, limit=12):
    res = requests.get(url, headers=HEADERS, timeout=10)
    res.encoding = "utf-8"
    soup = BeautifulSoup(res.text, "html.parser")
    results = []
    for item in soup.find_all("item")[:limit]:
        title_tag = item.find("title")
        if title_tag:
            text = title_tag.get_text(strip=True)
            if text:
                results.append(text)
    return results

def fetch_category_news(category_name):
    feeds = CATEGORY_FEEDS[category_name]
    google_list = []
    korea_list = []

    try:
        google_list = [t.rsplit(" - ", 1)[0] for t in parse_feed(feeds["google"], limit=12)]
    except Exception:
        pass

    try:
        korea_list = parse_feed(feeds["korea"], limit=12)
    except Exception:
        pass

    if not google_list and not korea_list:
        try:
            korea_list = parse_feed(feeds["backup"], limit=12)
        except Exception:
            pass

    return google_list, korea_list

def extract_top10_keywords(api_key, category_name, news_list):
    valid_news = [n for n in news_list if not n.startswith("[")]
    if not valid_news:
        raise ValueError("해당 분야의 실시간 뉴스 헤드라인을 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.")

    client = genai.Client(api_key=api_key)
    joined_news = "\n".join(valid_news)
    prompt = f"""
    [선택된 분야: {category_name}]
    [오늘의 실시간 뉴스 헤드라인 목록]
    {joined_news}

    위 '{category_name}' 분야의 뉴스 헤드라인 목록만을 기반으로, 지금 유튜브 영상으로 만들었을 때 조회수가 가장 잘 나올 핵심 키워드 10개를 추출하세요.
    인사말, 설명, 번호, 줄바꿈을 절대 쓰지 말고 오직 2~6글자 내외의 명사형 키워드 10개만 쉼표(,)로 구분해서 한 줄로 출력하세요.
    """
    response = client.models.generate_content(
        model=MODEL_NAME,
        contents=prompt,
    )
    raw_text = response.text.strip()
    clean_text = re.sub(r"[\n\r\d\.\-\*]", " ", raw_text)
    keywords = [kw.strip() for kw in clean_text.split(",") if 1 <= len(kw.strip()) <= 15]
    return keywords[:10]
def fetch_keyword_articles(keyword):
    enc_text = urllib.parse.quote(keyword)
    combined = []

    try:
        g_url = f"{G_BASE}/search?q={enc_text}&hl=ko&gl=KR&ceid=KR:ko"
        res = requests.get(g_url, headers=HEADERS, timeout=10)
        res.encoding = "utf-8"
        soup = BeautifulSoup(res.text, "html.parser")
        for item in soup.find_all("item")[:8]:
            title_tag = item.find("title")
            pub_tag = item.find("pubdate")
            if title_tag:
                t_txt = title_tag.get_text(strip=True)
                p_txt = pub_tag.get_text(strip=True) if pub_tag else ""
                combined.append(f"[구글뉴스] {t_txt} ({p_txt})")
    except Exception:
        pass

    if not combined:
        raise ValueError("해당 키워드로 수집된 기사가 없습니다. 다른 키워드를 선택하거나 직접 입력해 주세요.")

    return "\n\n".join(combined)

# 4. 5분 유튜브 대본 & 순수 더빙용 대사 동시 생성 함수
def generate_5min_script(api_key, category_name, keyword, news_context):
    client = genai.Client(api_key=api_key)
    prompt = f"""
    당신은 구독자 100만 명을 보유한 대한민국 최고의 유튜브 '{category_name}' 전문 크리에이터 겸 작가입니다.
    다음은 '{keyword}'에 관한 실시간 최신 뉴스 기사 목록입니다.

    [수집된 최신 뉴스 자료]
    {news_context}

    이 자료를 바탕으로 유튜브에 업로드할 5분 분량(공백 포함 약 2,200~2,500자)의 영상 기획안과 전체 대본을 작성해 주세요.
    반드시 아래 구분선(===PURE_SCRIPT_START===)을 정확히 지켜서 작성하세요.

    ### 1. 클릭을 부르는 유튜브 제목 추천 5개
    - 호기심 자극, 숫자 활용, 위기감/혜택 강조 스타일로 5개 제안

    ### 2. 썸네일 문구 추천 3개
    - 10자 이내의 강렬하고 직관적인 카피

    ### 3. 편집 가이드 포함 전체 대본
    - 각 문단 시작에 [화면 추천: 검색할 이미지/영상 키워드]를 표기하여 전체 흐름을 정리하세요.

    ===PURE_SCRIPT_START===
    (여기 아래부터는 AI 성우(Vrew 등)가 그대로 읽을 수 있도록 [화면 추천], 괄호 지시문, 소제목, 번호, 기호를 단 하나도 넣지 말고 오직 순수 내레이션 대사 문장만 줄바꿈으로 작성하세요. 분량은 공백 포함 약 2,200~2,500자, 말투는 친근하고 신뢰감 있는 구어체로 작성하세요.)
    """
    response = client.models.generate_content(
        model=MODEL_NAME,
        contents=prompt,
    )
    full_text = response.text.strip()
    
    if "===PURE_SCRIPT_START===" in full_text:
        parts = full_text.split("===PURE_SCRIPT_START===")
        guide_part = parts[0].strip()
        pure_part = parts[1].strip()
        # 혹시 남은 대괄호 지시문 제거
        pure_part = re.sub(r"\[.*?\]", "", pure_part).strip()
    else:
        guide_part = full_text
        pure_part = re.sub(r"\[.*?\]", "", full_text).strip()

    return guide_part, pure_part

# 5. 웹 화면 (UI) 구성
st.title("🎬 분야별 실시간 핫이슈 키워드 추출 & 5분 유튜브 대본 생성기")

if "trends" not in st.session_state:
    st.session_state.trends = []
if "breaking" not in st.session_state:
    st.session_state.breaking = []
if "top10_keywords" not in st.session_state:
    st.session_state.top10_keywords = []
if "selected_kw" not in st.session_state:
    st.session_state.selected_kw = ""
if "current_cat" not in st.session_state:
    st.session_state.current_cat = "🔥 종합 (전체 핫이슈)"

st.header("1단계: 분야 선택 & 실시간 핫이슈 키워드 TOP 10 추출")

selected_category = st.selectbox(
    "뉴스를 수집할 분야(카테고리)를 선택하세요:",
    options=list(CATEGORY_FEEDS.keys()),
    index=0
)

if st.button(f"🔄 [{selected_category}] 최신 뉴스 긁어오고 핵심 키워드 10개 뽑기", type="primary"):
    if not API_KEY:
        st.warning("⚠️ API 키가 없습니다. 왼쪽 사이드바에 키를 입력하거나 Secrets를 설정해 주세요.")
    else:
        with st.spinner(f"'{selected_category}' 분야 실시간 뉴스를 수집하고 핵심 키워드 10개를 추출 중입니다..."):
            try:
                g_list, k_list = fetch_category_news(selected_category)
                st.session_state.trends = g_list
                st.session_state.breaking = k_list
                st.session_state.current_cat = selected_category
                
                all_headlines = g_list + k_list
                st.session_state.top10_keywords = extract_top10_keywords(API_KEY, selected_category, all_headlines)
                st.success(f"[{selected_category}] 뉴스 {len(all_headlines)}건 수집 및 핵심 키워드 10개 추출 완료!")
            except Exception as e:
                st.error(f"오류가 발생했습니다: {e}")

if st.session_state.top10_keywords:
    st.subheader(f"🔥 [{st.session_state.current_cat}] AI 선정 핫 키워드 TOP 10 (클릭 시 자동 입력)")
    cols = st.columns(5)
    for idx, kw in enumerate(st.session_state.top10_keywords):
        with cols[idx % 5]:
            if st.button(f"#{idx+1} {kw}", key=f"kw_btn_{idx}", use_container_width=True):
                st.session_state.selected_kw = kw

if st.session_state.trends or st.session_state.breaking:
    with st.expander(f"📰 수집된 [{st.session_state.current_cat}] 실시간 뉴스 원문 펼쳐보기"):
        col_t, col_b = st.columns(2)
        with col_t:
            st.markdown("**🌐 구글 뉴스 해당 분야 헤드라인**")
            for idx, kw in enumerate(st.session_state.trends, 1):
                st.write(f"{idx}. {kw}")
        with col_b:
            st.markdown("**⚡ 연합뉴스/국내 해당 분야 속보**")
            for idx, news in enumerate(st.session_state.breaking, 1):
                st.write(f"{idx}. {news}")

st.divider()

st.header("2단계: 선택된 키워드로 5분 대본 & 순수 더빙 대사 생성")
selected_keyword = st.text_input(
    "위에서 키워드 버튼을 누르거나, 직접 원하는 주제를 입력하세요:",
    value=st.session_state.selected_kw
)

if st.button("✨ 5분 유튜브 대본 & 더빙용 순수 대사 생성하기", type="primary"):
    if not API_KEY:
        st.warning("⚠️ API 키가 없습니다. 왼쪽 사이드바에 키를 입력하거나 Secrets를 설정해 주세요.")
    elif not selected_keyword:
        st.warning("⚠️ 대본을 만들 키워드를 선택하거나 입력해 주세요!")
    else:
        with st.spinner(f"'{selected_keyword}' 관련 최신 기사를 모으고 5분 대본과 순수 더빙 대사를 작성 중입니다..."):
            try:
                related_articles = fetch_keyword_articles(selected_keyword)
                guide_script, pure_dubbing = generate_5min_script(API_KEY, st.session_state.current_cat, selected_keyword, related_articles)
                
                tab1, tab2, tab3 = st.tabs(["🎙️ Vrew 더빙용 순수 대사 (복사/다운로드)", "📝 제목·썸네일·편집 가이드", "📰 참고한 최신 기사"])
                
                with tab1:
                    st.subheader("🎙️ 성우 더빙용 순수 내레이션 대본 (지시문 제거 완료)")
                    st.info("아래 내용을 그대로 복사하거나 다운로드해 Vrew(브루)의 [텍스트로 비디오 만들기]에 붙여넣으세요.")
                    st.text_area("순수 대사 전체", pure_dubbing, height=450)
                    st.download_button(
                        label="💾 순수 더빙용 대본(.txt) 다운로드",
                        data=pure_dubbing,
                        file_name=f"{selected_keyword}_더빙용순수대본.txt",
                        mime="text/plain"
                    )
                    
                with tab2:
                    st.markdown(guide_script)
                    st.download_button(
                        label="💾 기획안 및 편집 가이드(.txt) 다운로드",
                        data=guide_script,
                        file_name=f"{selected_keyword}_기획및편집가이드.txt",
                        mime="text/plain"
                    )
                    
                with tab3:
                    st.text_area("수집된 최신 기사 목록", related_articles, height=400)
                    
            except Exception as e:
                st.error(f"대본 생성 오류: {e}")
