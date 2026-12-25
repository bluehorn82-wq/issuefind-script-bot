import streamlit as st
import requests
from bs4 import BeautifulSoup
import urllib.parse
import re
import time
from google import genai

st.set_page_config(page_title="유튜브 & 블로그 핫이슈 자동 생성기", page_icon="🎬", layout="wide")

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

def clean_and_format_post(content_text: str):
    """본문에서 해시태그를 추출해 Labels 리스트로 분리하고, 본문 기호를 깔끔한 HTML로 변환"""
    # 1. 해시태그 추출 (최대 10개, 중복 제거)
    raw_tags = re.findall(r"#([가-힣a-zA-Z0-9_]{1,20})", content_text)
    labels = []
    for t in raw_tags:
        if t not in labels:
            labels.append(t)
    labels = labels[:10]

    # 2. 본문 줄별 정제 및 HTML 변환
    lines_html = []
    for line in content_text.split("\n"):
        s = line.strip()
        if not s:
            continue
        # '추천 해시태그' 안내 줄 및 해시태그 나열 줄 제거
        if "추천 해시태그" in s or "해시태그 10개" in s:
            continue
        if s.startswith("#") and not s.startswith("##"):
            continue

        # 마크다운 굵은 글씨(**텍스트**) -> <b>텍스트</b>
        s = re.sub(r"\*\*(.*?)\*\*", r"<b>\1</b>", s)

        if s.startswith("### "):
            title_txt = s[4:].replace("#", "").replace("*", "").strip()
            lines_html.append(f"<h3 style='margin-top:26px; margin-bottom:10px; font-size:19px; color:#222; font-weight:700;'>{title_txt}</h3>")
        elif s.startswith("## "):
            title_txt = s[3:].replace("#", "").replace("*", "").strip()
            lines_html.append(f"<h2 style='margin-top:32px; margin-bottom:12px; font-size:22px; color:#111; border-bottom:2px solid #eee; padding-bottom:6px; font-weight:700;'>{title_txt}</h2>")
        elif s.startswith("- ") or s.startswith("* "):
            item_txt = s[2:].replace("*", "").strip()
            lines_html.append(f"<p style='line-height:1.8; font-size:16px; color:#333; margin-left:12px; margin-bottom:8px;'>• {item_txt}</p>")
        else:
            clean_p = s.replace("##", "").replace("**", "").strip()
            lines_html.append(f"<p style='line-height:1.85; font-size:16px; color:#333; margin-bottom:14px;'>{clean_p}</p>")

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
        if res.status_code in (200, 201):
            live_url = res.json().get("url", "")
            tag_str = ", ".join(labels) if labels else "없음"
            return True, f"✅ 구글 블로거 게시 완료! (자동 등록된 태그: {tag_str})\n🔗 바로 보기: {live_url}"
        else:
            return False, f"API 발행 오류 ({res.status_code}): {res.text}"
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
    (여기는 검색 상위 노출에 가장 유리한 대표 블로그 제목 단 1개만 기호 없이 한 줄로 출력하세요.)

    ===BLOG_POST_START===
    (여기는 구글 블로거·네이버 블로그에 바로 올릴 수 있는 검색 상위노출(SEO) 최적화 블로그 본문입니다. 아래 형식을 반드시 지키세요.)
    - **서론:** 독자의 공감을 이끌어내는 도입부
    - **본론 (## 소제목 3~4개 구성):** 핵심 팩트 정리, 배경 및 원인, 전문가/대중 반응, 향후 전망을 가독성 좋게 문단으로 작성.
    - **결론 및 요약:** 핵심 3줄 요약 및 댓글 유도 멘트
    - **추천 해시태그 10개:** #키워드 형태로 맨 마지막 줄에 한 줄로 정리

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
            blog_title = t_part.strip().splitlines()[0].replace("#", "").replace("*", "").strip()
        else:
            p2, p3 = rest.split("===BLOG_POST_START===", 1)
        guide_part = p1.strip()
        pure_part = re.sub(r"\[.*?\]", "", p2).strip()
        blog_part = p3.strip()
    else:
        pure_part = re.sub(r"\[.*?\]", "", full_text).strip()
        blog_part = full_text

    return guide_part, pure_part, blog_title, blog_part

st.title("🎬 유튜브 & 블로그 핫이슈 원스톱 자동 생성기")

defaults = {
    "trends": [], "breaking": [], "top10_keywords": [], "selected_kw": "",
    "current_cat": "🔥 종합 (전체 핫이슈)", "generated": None
}
for key, default in defaults.items():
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
                guide, pure, b_title, blog = generate_all_contents(API_KEY, st.session_state.current_cat, selected_keyword, articles)
                st.session_state.generated = {
                    "kw": selected_keyword, "guide": guide, "pure": pure,
                    "b_title": b_title, "blog": blog, "articles": articles
                }
            except Exception as e:
                st.error(f"오류: {e}")

if st.session_state.generated:
    gen = st.session_state.generated
    t1, t2, t3, t4 = st.tabs([
        "🎙️ Vrew 순수 더빙 대사",
        "✍️ 블로그 포스팅 & 자동발행",
        "📝 유튜브 제목·썸네일·가이드",
        "📰 참고 기사 및 원문 링크"
    ])
    with t1:
        st.text_area("순수 대사 (복사해서 Vrew에 붙여넣기)", gen["pure"], height=450)
        st.download_button("💾 순수 더빙 대사(.txt) 다운로드", gen["pure"], f"{gen['kw']}_유튜브순수대사.txt")
    with t2:
        st.subheader("🚀 구글 블로거 원클릭 자동 발행")
        edit_title = st.text_input("블로그 포스팅 제목 (수정 가능):", value=gen["b_title"])
        edit_body = st.text_area("블로그 본문 내용 (수정 가능):", value=gen["blog"], height=400)
        
        c_pub1, c_pub2 = st.columns(2)
        if c_pub1.button("📤 구글 블로거 즉시 자동 업로드", type="primary", use_container_width=True):
            with st.spinner("태그 추출 및 구글 블로거 업로드 중..."):
                ok, res_msg = publish_to_blogger(edit_title, edit_body)
            if ok:
                st.success(res_msg)
            else:
                st.error(res_msg)
        c_pub2.download_button("💾 블로그 포스팅(.txt) 다운로드", f"{edit_title}\n\n{edit_body}", f"{gen['kw']}_블로그포스팅.txt", use_container_width=True)
    with t3:
        st.markdown(gen["guide"])
        st.download_button("💾 유튜브 기획·가이드(.txt) 다운로드", gen["guide"], f"{gen['kw']}_유튜브가이드.txt")
    with t4:
        st.text_area("수집된 최신 기사 및 출처 링크", gen["articles"], height=400)
