"""구글 블로그 SEO 콘텐츠 작성 지시서를 모든 글쓰기 프롬프트에 넣고,
AI가 함께 출력한 SEO 메타 4줄(최종 제목·제목 후보 3개·검색 설명문·핵심 키워드)을
본문과 안전하게 분리하는 공통 모듈.

기존 출력 계약 유지:
- 글의 첫 줄은 지금처럼 'TITLE: 최종 추천 제목'
- 본문은 기존처럼 '## ' 소제목, 해시태그 줄, [NEWS_ID: n] 줄을 그대로 사용
- SEO 메타 줄은 본문에 남기지 않는다(공개 글로 새지 않게 파싱 단계에서 제거)
"""
import html
import re

# 정민님이 보내주신 구글 블로거 SEO 콘텐츠 작성 지시서 (원문)
SEO_PRINCIPLES = """[구글 SEO 콘텐츠 작성 지시서]
너는 구글 검색 SEO에 최적화된 전문 콘텐츠 작가다.
다음 주제로 독자에게 실질적인 도움을 주는 블로그 글을 작성한다.
작성 원칙
1. 검색자의 궁금증을 첫 부분에서 해결한다.
2. 검색 키워드를 자연스럽게 제목과 본문에 배치한다.
3. 도입부, 본문, 결론 구조로 작성한다.
4. H2, H3 제목을 적절하게 활용한다.
5. 실제 사용 상황과 구체적인 사례를 포함한다.
6. 표와 체크리스트를 활용해 가독성을 높인다.
7. 자주 묻는 질문 4~5개를 추가한다.
8. 사실이 확인되지 않은 내용은 추측하지 않는다.
9. 공식 자료를 우선 확인하고 출처를 표시한다.
10. 기존 인터넷 글을 단순 재작성하지 말고 독자에게 새로운 가치를 제공한다.
[출력 결과]
SEO 제목 3개 / 최종 추천 제목 / 검색 설명문 / 핵심 키워드 / 블로그 본문 / FAQ / 참고한 공식 자료
단순히 검색엔진 노출을 위한 글이 아니라 실제 독자가 문제를 해결할 수 있는 완성도 높은 글을 작성한다."""

# 프롬프트가 요구하는 글 맨 앞 메타 4줄. 기존 TITLE: 첫 줄 계약을 그대로 첫 줄로 둔다.
SEO_OUTPUT_FIELDS = """TITLE: 최종 추천 제목 (검색 키워드를 앞쪽에 넣고 35자 안, 날짜 금지)
SEO_TITLES: SEO 제목 후보 1 | SEO 제목 후보 2 | SEO 제목 후보 3
SEARCH_DESC: 검색 설명문 (150자 안, 글의 핵심 답을 담은 한두 문장)
KEYWORDS: 핵심 키워드1, 핵심 키워드2, 핵심 키워드3"""

# 제목 작성 규칙 (국문) — 뉴스 요약형 대신 검색 의도에 직격하는 해결형·질문형·혜택형 롱테일 제목
TITLE_RULES_KO = """[제목 작성 규칙 - 검색 의도에 직격하는 질문형·해결형·혜택형 제목]
- 뉴스 제목을 그대로 줄인 요약형 제목(예: "전국 휘발유 1800원대 육박", "코스피 3,000 돌파")은 쓰지 않는다.
- 독자가 검색창에 실제로 입력할 말(대상 + 무엇/얼마/언제/어떻게/방법/기준/신청/기한/비교/혜택)을 제목 앞쪽에 넣는다.
- 다음 셋 중 하나의 형태로 쓴다: 질문형("휘발유값 왜 오르나? 얼마까지 오르나"), 해결형("휘발유값 상승, 절약 방법과 알뜰주유소 찾는 법"), 혜택형("새해 혼인신고 지원금 100만원, 대상과 신청 방법"). 위 예시는 형태를 보여 주는 예일 뿐이며 사실과 숫자를 베끼지 않는다.
- 제목만 읽어도 나에게 해당되는지, 무엇을 얻을 수 있는지가 보이게 쓰고, 핵심 검색어를 앞쪽에 둔 35자 안의 제목으로 쓴다.
- 과장·낚시 금지: 자료에 없는 숫자·기한·혜택·방법을 쓰지 않고, 최상급("최초·최고·완벽")이나 보장("무조건·확정") 같은 단정 표현을 쓰지 않는다.
- TITLE과 SEO_TITLES 3개 모두 이 규칙으로 쓰고, 세 후보는 질문형·해결형·혜택형처럼 서로 다른 검색 의도를 겨냥한다."""

# 제목 작성 규칙 (영문)
TITLE_RULES_EN = """[Title rules - search-intent long-tail titles in question, how-to or benefit form]
- Do NOT write a news-headline summary title (e.g. "Korea Exports Hit Record", "Seoul Prices Rise").
- Put what the reader actually types into Google near the front: the topic plus how/why/what/price/when/steps/eligibility/benefit.
- Use one of these three forms: question ("Is ... worth it?", "...: What to Know"), how-to ("...: How to ..., Steps and Tips"), benefit ("...: Who Qualifies and How to Apply"). The examples show the form only; never copy their facts or numbers.
- The title alone should tell the reader whether it applies to them and what they will get; keep the main search keyword near the front, under 60 characters.
- No exaggeration or clickbait: never put numbers, dates, benefits or steps that are not in the source material in the title, and avoid superlatives ("best", "first ever", "perfect") and guarantees ("guaranteed", "confirmed").
- Write TITLE and all three SEO_TITLES with these rules, with each option aimed at a different search intent (question / how-to / benefit)."""

SEO_HEADER_GUIDE = """[SEO 메타 줄 - 본문 맨 앞에 정확히 이 4줄을 한 줄씩 쓰고, 빈 줄 하나 뒤에 본문을 시작하세요. 이 4줄은 본문에 다시 쓰지 마세요]
""" + SEO_OUTPUT_FIELDS + "\n\n" + TITLE_RULES_KO

SEO_SOURCE_RULE = """[사실·출처 규칙]
- 위에 제공된 자료에 있는 사실과 숫자만 쓰고, 확인되지 않은 내용은 추측하거나 지어내지 않는다.
- 공식 자료는 제공된 자료에 나온 기관·보도자료·공시·발표만 인용한다. 제공된 자료에 없는 기관명, 통계, URL, 자료명은 만들어 내지 않는다.
- '참고한 공식 자료'에는 실제로 참고한 자료(제공된 기사 제목·기관·발표)만 적는다."""


# --- 메타 4줄 파싱 ---

_META_PATTERNS = (
    ("title", re.compile(r"^(?:TITLE|최종\s*추천\s*제목|추천\s*제목)\s*[:：]\s*(.*)$", re.I)),
    ("seo_titles", re.compile(
        r"^(?:SEO[_\s-]?TITLES?|SEO\s*제목(?:\s*(?:3|세)\s*개)?|제목\s*후보(?:\s*(?:3|세)\s*개)?)\s*[:：]\s*(.*)$", re.I)),
    ("description", re.compile(
        r"^(?:SEARCH[_\s-]?DESC(?:RIPTION)?|META[_\s-]?DESCRIPTION|검색\s*설명문?|메타\s*설명)\s*[:：]\s*(.*)$", re.I)),
    ("keywords", re.compile(r"^(?:KEYWORDS?|핵심\s*키워드)\s*[:：]\s*(.*)$", re.I)),
)

# 본문 안에 남아 있을 수 있는 SEO 메타 라벨 줄(누수 방지용). 콜론이 있거나 라벨만 있는 줄만 지운다.
_LEAK_RE = re.compile(
    r"^(?:TITLE|SEO[_\s-]?TITLES?|SEO\s*제목(?:\s*(?:3|세)\s*개)?|SEARCH[_\s-]?DESC(?:RIPTION)?|"
    r"META[_\s-]?DESCRIPTION|검색\s*설명문?|메타\s*설명|KEYWORDS?|핵심\s*키워드|최종\s*추천\s*제목)\s*(?:[:：].*)?$",
    re.I)

_TABLE_SEP_RE = re.compile(r"^\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?$")
_CHECK_RE = re.compile(r"^[-*]\s+\[([ xX✓])\]\s*(.*)$")


def _strip_fences(text: str) -> str:
    lines = text.split("\n")
    while lines and lines[0].strip().startswith("```"):
        lines.pop(0)
    while lines and lines[-1].strip().startswith("```"):
        lines.pop()
    return "\n".join(lines)


def _clean_value(v: str) -> str:
    v = (v or "").strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'“”‘’":
        v = v[1:-1].strip()
    return v


def _split_titles(value: str) -> list:
    value = _clean_value(value).strip("[]{}")
    if not value:
        return []
    if "|" in value:
        parts = value.split("|")
    elif re.search(r"(?:^|\s)\d+\s*[.)]\s", value):
        parts = re.split(r"(?:^|\s)(?=\d+\s*[.)]\s)", value)
    elif " / " in value:
        parts = value.split(" / ")
    else:
        parts = [value]
    out = []
    for p in parts:
        p = re.sub(r"^\s*(?:\d+\s*[.)]|[-•*])\s*", "", p).strip()
        p = _clean_value(p).strip("[]")
        if p:
            out.append(p)
    return out


def _split_keywords(value: str) -> list:
    value = _clean_value(value).strip("[]{}")
    if not value:
        return []
    out, seen = [], set()
    for part in re.split(r"\s*[,·•|;]\s*", value):
        k = _clean_value(part).lstrip("#").strip()
        if k and k.lower() not in seen:
            seen.add(k.lower())
            out.append(k)
    return out


def _match_meta(line: str):
    for key, pattern in _META_PATTERNS:
        m = pattern.match(line)
        if m:
            return key, m.group(1)
    return None


def is_meta_leak_line(line: str) -> bool:
    """본문에 새어 나온 SEO 메타 라벨(예: 'SEO_TITLES: ...', 'TITLE: ...')인지"""
    return bool(_LEAK_RE.match((line or "").strip()))


def parse_output(raw: str, default_title: str = "") -> dict:
    """AI 출력에서 맨 앞 메타 4줄을 떼어내고 본문과 분리해 돌려준다.
    반환: {"title", "seo_titles", "description", "keywords", "body", "has_seo_meta"}
    - 메타 줄이 없는 기존 형식 출력이면 본문 전체를 body로 두고 title은 default_title.
    - 'TITLE:' 줄은 기존과 똑같이 첫 줄에서 제목을 꺼내 본문에서는 뺀다.
    """
    text = (raw or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    text = _strip_fences(text)
    lines = text.split("\n")
    meta = {"title": "", "seo_titles": [], "description": "", "keywords": []}
    idx, found_title = 0, False

    while idx < len(lines):
        s = lines[idx].strip()
        if not s:
            idx += 1
            continue
        matched = _match_meta(s)
        if not matched:
            break
        key, value = matched
        idx += 1
        value = _clean_value(value)
        if key == "seo_titles":
            items = _split_titles(value)
            # 값이 비어 있고 다음 줄들이 번호 목록이면 이어서 모은다
            while len(items) < 3 and idx < len(lines):
                m = re.match(r"^\s*(?:\d+\s*[.)]|[-•*])\s+(.*)$", lines[idx])
                if not m:
                    break
                item = _clean_value(m.group(1))
                if item:
                    items.append(item)
                idx += 1
            meta["seo_titles"] = items[:3]
        elif key == "keywords":
            meta["keywords"] = _split_keywords(value)
        elif key == "title":
            if value:
                meta["title"] = value
                found_title = True
        else:
            if value:
                meta["description"] = value

    body_lines = []
    for line in lines[idx:]:
        if is_meta_leak_line(line):
            continue
        body_lines.append(line)
    # TITLE: 줄이 본문 앞쪽에 남아 있으면(헤더 순서가 어긋난 경우) 제거
    body = "\n".join(body_lines).strip("\n")
    body = re.sub(r"^(?:TITLE|최종\s*추천\s*제목)\s*[:：][^\n]*\n+", "", body).strip("\n")
    if not meta["title"]:
        meta["title"] = default_title
    meta["body"] = body
    meta["has_seo_meta"] = bool(meta["seo_titles"] or meta["description"] or meta["keywords"])
    return meta


def title_rules(lang: str = "ko") -> str:
    """언어별 제목 작성 규칙(ko/en)."""
    return TITLE_RULES_EN if str(lang or "").lower().startswith("en") else TITLE_RULES_KO


def format_meta_lines(parsed: dict) -> list:
    """로그·시험 출력용 SEO 메타 안내 줄"""
    out = []
    if parsed.get("seo_titles"):
        out.append("SEO 제목 후보: " + " / ".join(parsed["seo_titles"]))
    if parsed.get("description"):
        out.append("검색 설명문: " + parsed["description"])
    if parsed.get("keywords"):
        out.append("핵심 키워드: " + ", ".join(parsed["keywords"]))
    return out


def print_seo_meta(label: str, parsed: dict):
    """발행 로그(stdout)에 SEO 메타를 남긴다. 공개 글 본문에는 넣지 않는다."""
    lines = format_meta_lines(parsed or {})
    if not lines:
        print(f"[SEO] {label} 메타 줄 없음", flush=True)
        return
    for line in lines:
        print(f"[SEO] {label} {line}", flush=True)


# --- 표·체크리스트 렌더링 도우미 ---

def is_table_row(s: str) -> bool:
    t = (s or "").strip()
    return t.startswith("|") and t.count("|") >= 2


def is_table_sep(s: str) -> bool:
    return bool(_TABLE_SEP_RE.match((s or "").strip()))


def split_table_row(s: str) -> list:
    return [c.strip() for c in (s or "").strip().strip("|").split("|")]


def _cell_html(c: str) -> str:
    cell = html.escape(c.strip())
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", cell)


def table_html(rows: list, table_style: str, cell_style: str, head_style: str) -> str:
    """'| a | b |' 줄 목록을 HTML 표로. 구분선(| --- |) 줄은 건너뛴다."""
    clean = [r for r in rows if not is_table_sep(r)]
    if not clean:
        return ""
    out = []
    for i, row in enumerate(clean):
        cells = split_table_row(row)
        tag = "th" if i == 0 else "td"
        style = head_style if i == 0 else cell_style
        out.append("<tr>" + "".join(f"<{tag} style='{style}'>{_cell_html(c)}</{tag}>" for c in cells) + "</tr>")
    return f"<table style='{table_style}'>" + "".join(out) + "</table>"


def parse_checklist(s: str):
    """'- [ ] 내용' / '- [x] 내용' → ('☐'/'☑', '내용'). 아니면 None"""
    m = _CHECK_RE.match((s or "").strip())
    if not m:
        return None
    mark = "☑" if m.group(1).lower() in ("x", "✓") else "☐"
    return mark, m.group(2).strip()
