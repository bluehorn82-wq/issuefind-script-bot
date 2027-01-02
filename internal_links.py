"""글 하단에 같은 언어의 관련 글 내부 링크 2~3개를 자동으로 붙인다.

- Blogger 공개 피드(hotissuefind.blogspot.com/feeds/posts/default?alt=json&max-results=25)에서
  이미 발행된 글의 제목·라벨·주소를 읽는다.
- 현재 글과 같은 언어(국문↔국문, 영문↔영문)의 글 중 라벨/제목 키워드가 겹치는 글을
  겹치는 정도가 큰 순서로 최대 3개 고른다. 자기 자신(같은 URL/제목)은 뺀다.
- 국문 제목: "함께 보면 좋은 글" / 영문 제목: "Related Guides"
- 피드 조회가 실패(429 등)하거나 형식이 깨져도 예외를 밖으로 내보내지 않고 빈 문자열을
  돌려줘 글 발행은 그대로 진행된다(내부 링크만 조용히 생략).
"""
import html
import re

import requests

FEED_URL = "https://hotissuefind.blogspot.com/feeds/posts/default?alt=json&max-results=25"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
TIMEOUT = 10
DEFAULT_LIMIT = 3
HEADING = {"ko": "함께 보면 좋은 글", "en": "Related Guides"}
ENGLISH_LABEL = "English"

# 흔히 겹치지만 주제 구분에는 쓸모없는 낱말(이걸로는 관련 글로 고르지 않는다)
STOPWORDS = {
    # 국문
    "오늘", "내일", "어제", "정리", "총정리", "방법", "이유", "전망", "기준", "확인", "최신", "핵심",
    "관련", "주요", "대한", "위한", "얼마", "언제", "어떻게", "무엇", "좋은", "함께", "완벽", "한눈에",
    "놓치면", "손해", "대상", "신청", "기한", "비교", "혜택", "생활정보", "핫이슈", "경제브리핑",
    "경제뉴스", "경제소식", "경제이슈", "국내경제", "생활경제", "금융뉴스", "금융정보", "재테크",
    "투자", "투자전략", "주식", "증시", "영어", "뉴스", "분석", "배경", "변화", "영향", "정보",
    "새해", "올해", "내년", "작년", "이번", "원대", "만원", "억원", "정도", "가운데", "통해",
    "따라", "위해", "대비", "이상", "이하", "모두", "다시", "아직", "이미", "가장", "매우",
    # 영문
    "english", "korea", "korean", "guide", "related", "post", "blog", "news", "tips", "best", "how",
    "why", "what", "when", "where", "who", "for", "and", "the", "with", "from", "your", "you", "are",
    "this", "that", "into", "about", "will", "can", "its", "has", "have", "was", "were", "not", "but",
}


def _has_hangul(text: str) -> bool:
    return bool(re.search(r"[가-힣]", text or ""))


def detect_lang(title: str, labels=()) -> str:
    """영문 글 판별: English 라벨이 있거나 제목에 한글이 없으면 'en', 아니면 'ko'."""
    if ENGLISH_LABEL.lower() in [str(l).strip().lower() for l in (labels or [])]:
        return "en"
    return "en" if (title or "").strip() and not _has_hangul(title) else "ko"


def _norm_url(url: str) -> str:
    u = str(url or "").strip().lower()
    u = re.sub(r"^https?://", "", u)
    u = re.sub(r"^www\.", "", u)
    u = u.split("#", 1)[0].split("?", 1)[0]
    return u.rstrip("/")


def _norm_title(title: str) -> str:
    return re.sub(r"[\s\W_]+", "", str(title or "").lower())


_PARTICLE = re.compile(r"(?:에서|으로|까지|부터|보다|은|는|이|가|을|를|의|에|로|과|와|도|만)$")


def _clean_term(raw) -> str:
    """낱말 끝의 흔한 조사를 떼어 낸다(환율과→환율, 대상과→대상)."""
    t = str(raw or "").strip().lower()
    if _has_hangul(t) and len(t) >= 3:
        cut = _PARTICLE.sub("", t)
        if len(cut) >= 2:
            t = cut
    return t


def _terms(title: str, labels=()) -> set:
    """제목 낱말 + 라벨에서 주제 키워드 추출(2글자 이상, 흔한 낱말 제외)."""
    out = set()
    for raw in list(labels or []) + re.findall(r"[가-힣]{2,}|[A-Za-z][A-Za-z0-9]{2,}", title or ""):
        t = _clean_term(raw)
        if not t or t in STOPWORDS or re.fullmatch(r"\d+", t):
            continue
        if len(t) < 2:
            continue
        out.add(t)
    return out


def _search_text(title: str, labels=()) -> str:
    return (str(title or "") + " " + " ".join(str(l or "") for l in (labels or []))).lower().replace(" ", "")


def parse_feed(data: dict) -> list:
    """Blogger JSON 피드에서 글 목록 추출. 형식이 이상하면 빈 목록."""
    try:
        entries = data["feed"].get("entry", [])
    except (KeyError, TypeError, AttributeError):
        return []
    out = []
    for e in entries:
        try:
            title = (e.get("title") or {}).get("$t", "").strip()
            url = ""
            for link in e.get("link", []):
                if link.get("rel") == "alternate" and link.get("href"):
                    url = link["href"].strip()
                    break
            labels = [str(c.get("term", "")).strip() for c in (e.get("category") or []) if c.get("term")]
            published = str((e.get("published") or {}).get("$t", ""))
        except (AttributeError, TypeError):
            continue
        if not title or not url:
            continue
        out.append({"title": title, "url": url, "labels": labels, "published": published})
    return out


def fetch_posts(timeout: int = TIMEOUT) -> list:
    """공개 피드에서 최근 글 목록을 읽는다. 실패하면 빈 목록(발행은 계속)."""
    try:
        r = requests.get(FEED_URL, headers=HEADERS, timeout=timeout)
        if r.status_code != 200:
            print(f"[내부 링크] 피드 조회 실패 status={r.status_code} - 내부 링크 생략", flush=True)
            return []
        return parse_feed(r.json())
    except Exception as e:
        print(f"[내부 링크] 피드 조회 실패 {type(e).__name__}: {str(e)[:120]} - 내부 링크 생략", flush=True)
        return []


def pick_related(current_title: str, current_url: str = "", current_labels=(), lang: str = None,
                 posts: list = None, limit: int = DEFAULT_LIMIT) -> list:
    """같은 언어의 후보 글 중 키워드가 겹치는 글을 최대 limit개 고른다(겹침 큰 순, 최신 순)."""
    posts = posts or []
    lang = lang or detect_lang(current_title, current_labels)
    cur_terms = _terms(current_title, current_labels)
    cur_text = _search_text(current_title, current_labels)
    cur_url = _norm_url(current_url)
    cur_title_key = _norm_title(current_title)
    scored = []
    for p in posts:
        if detect_lang(p.get("title", ""), p.get("labels", ())) != lang:
            continue
        if cur_url and _norm_url(p.get("url", "")) == cur_url:
            continue  # 자기 자신 제외
        if cur_title_key and _norm_title(p.get("title", "")) == cur_title_key:
            continue
        p_terms = _terms(p.get("title", ""), p.get("labels", ()))
        p_text = _search_text(p.get("title", ""), p.get("labels", ()))
        matched = set()
        for t in cur_terms:
            if t in p_terms or t in p_text:
                matched.add(t)
        for t in p_terms:
            if t not in matched and t in cur_text:
                matched.add(t)  # 후보 쪽 키워드가 현재 글 제목에 들어 있는 경우(예: '휘발유' ↔ '휘발유값')
        if not matched:
            continue
        scored.append((len(matched), str(p.get("published", "")), p))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [p for _, _, p in scored[:max(0, limit)]]


def render_links_html(links: list, lang: str = "ko") -> str:
    """하단 관련 글 박스 HTML. 링크가 없으면 빈 문자열."""
    links = [l for l in (links or []) if l.get("url") and l.get("title")]
    if not links:
        return ""
    en = str(lang or "").lower().startswith("en")
    heading = HEADING["en"] if en else HEADING["ko"]
    items = "".join(
        f"<li style='margin-bottom:6px;'><a href='{html.escape(str(l['url']), quote=True)}' target='_blank' "
        f"rel='noopener noreferrer' style='color:#60a5fa; text-decoration:underline;'>{html.escape(str(l['title']))}</a></li>"
        for l in links)
    return (
        "<div style='margin-top:32px; padding:16px 18px; border:1px solid rgba(150,150,150,.4); "
        "border-radius:10px; background:rgba(150,150,150,.08);'>"
        f"<p style='margin:0 0 10px 0; font-size:18px; font-weight:700; color:inherit;'>{heading}</p>"
        f"<ul style='margin:0; padding-left:18px; line-height:1.9; font-size:15px;'>{items}</ul></div>"
    )


def related_links_html(current_title: str, current_url: str = "", current_labels=(), lang: str = None,
                       limit: int = DEFAULT_LIMIT, posts: list = None, timeout: int = TIMEOUT) -> str:
    """발행 직전 글에 붙일 관련 글 내부 링크 HTML. 실패·후보 없음이면 빈 문자열."""
    try:
        lang = lang or detect_lang(current_title, current_labels)
        if posts is None:
            posts = fetch_posts(timeout=timeout)
        links = pick_related(current_title, current_url, current_labels, lang=lang, posts=posts, limit=limit)
        if not links:
            print(f"[내부 링크] 관련 글 없음 ({lang}) - 생략", flush=True)
            return ""
        print(f"[내부 링크] {len(links)}개 연결 ({lang}): " + " / ".join(l["title"][:40] for l in links), flush=True)
        return render_links_html(links, lang)
    except Exception as e:
        print(f"[내부 링크] 실패 {type(e).__name__}: {str(e)[:120]} - 생략", flush=True)
        return ""
