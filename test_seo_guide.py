"""SEO 지시서 반영 검증 (네트워크·AI·블로그 호출 없음)

- seo_guide.parse_output: 메타 4줄 분리, 본문 누수 방지, 기존 TITLE: 형식 호환
- auto_blog.clean_and_format_post / auto_economy_blog.body_html: H3·표·체크리스트 렌더링
- auto_economy_blog.write_post: 메타 줄이 본문에 남지 않고 LAST_SEO_META로 분리되는지
- 프롬프트에 SEO 지시서 원문 10원칙과 출력 요소가 들어갔는지
"""
import os
import unittest
from datetime import datetime
from unittest import mock

import seo_guide
import auto_blog
import auto_economy_blog as econ
import auto_naver_idea as naver

SAMPLE = """TITLE: 코스피 3,000 돌파, 지금 확인할 것
SEO_TITLES: 코스피 3,000 돌파 의미 | 코스피 사상 최고 정리 | 오늘 코스피 3,000 이유
SEARCH_DESC: 코스피가 3,000을 넘어선 배경과 환율·수출 영향을 한눈에 정리했습니다.
KEYWORDS: 코스피, 환율, 수출

코스피가 3,000을 넘었습니다.

## 오늘의 한 줄 요약
- 코스피가 올랐습니다.
- 수출이 늘었습니다.

## 코스피 사상 최고
코스피가 3,000을 넘었습니다.
[NEWS_ID: 1]

| 항목 | 값 |
| --- | --- |
| 코스피 | 3,000 |

- [ ] 내 계좌 확인
- [x] 환율 확인

## 자주 묻는 질문
### Q1. 코스피가 왜 올랐나요?
수출이 늘었습니다.

## 참고한 공식 자료
- 연합뉴스 기사

#경제 #코스피 #환율"""


class TestParseOutput(unittest.TestCase):
    def test_separates_meta_and_body(self):
        p = seo_guide.parse_output(SAMPLE, default_title="기본")
        self.assertEqual(p["title"], "코스피 3,000 돌파, 지금 확인할 것")
        self.assertEqual(p["seo_titles"], ["코스피 3,000 돌파 의미", "코스피 사상 최고 정리", "오늘 코스피 3,000 이유"])
        self.assertIn("코스피가 3,000을 넘어선", p["description"])
        self.assertEqual(p["keywords"], ["코스피", "환율", "수출"])
        self.assertTrue(p["has_seo_meta"])
        self.assertTrue(p["body"].startswith("코스피가 3,000을 넘었습니다."))
        for leak in ("SEO_TITLES", "SEARCH_DESC", "KEYWORDS", "TITLE:"):
            self.assertNotIn(leak, p["body"])

    def test_legacy_title_only_output(self):
        raw = "TITLE: 예전 제목\n\n## 소제목\n본문\n#태그"
        p = seo_guide.parse_output(raw, default_title="기본")
        self.assertEqual(p["title"], "예전 제목")
        self.assertFalse(p["has_seo_meta"])
        self.assertTrue(p["body"].startswith("## 소제목"))
        self.assertNotIn("TITLE:", p["body"])

    def test_korean_labels_and_numbered_titles(self):
        raw = """TITLE: 제목
SEO 제목 3개:
1. 후보 하나
2. 후보 둘
3. 후보 셋
검색 설명문: 설명입니다.
핵심 키워드: 물가, 금리 · 환율

## 본문
내용"""
        p = seo_guide.parse_output(raw)
        self.assertEqual(p["seo_titles"], ["후보 하나", "후보 둘", "후보 셋"])
        self.assertEqual(p["description"], "설명입니다.")
        self.assertEqual(p["keywords"], ["물가", "금리", "환율"])
        self.assertTrue(p["body"].startswith("## 본문"))

    def test_meta_line_inside_body_is_removed(self):
        raw = "TITLE: 제목\n\n본문\nSEO_TITLES: 새어나온 제목\nSEARCH_DESC: 새어나온 설명\n끝"
        p = seo_guide.parse_output(raw)
        self.assertNotIn("새어나온", p["body"])
        self.assertIn("끝", p["body"])

    def test_code_fence_removed(self):
        raw = "```\nTITLE: 제목\nKEYWORDS: a, b\n\n## 본문\n내용\n```"
        p = seo_guide.parse_output(raw)
        self.assertEqual(p["title"], "제목")
        self.assertEqual(p["keywords"], ["a", "b"])
        self.assertNotIn("```", p["body"])


class TestRenderers(unittest.TestCase):
    def test_auto_blog_renders_h2_h3_table_checklist(self):
        body = "도입\n\n## 큰 제목\n### 작은 제목\n| 항목 | 값 |\n| --- | --- |\n| 코스피 | 3,000 |\n- [ ] 확인\n- [x] 완료\n#태그"
        html_body, labels = auto_blog.clean_and_format_post(body)
        self.assertIn("<h2", html_body)
        self.assertIn("큰 제목", html_body)
        self.assertIn("<h3", html_body)
        self.assertIn("작은 제목", html_body)
        self.assertIn("<table", html_body)
        self.assertIn("코스피", html_body)
        self.assertNotIn("| --- |", html_body)
        self.assertIn("☐ 확인", html_body)
        self.assertIn("☑ 완료", html_body)
        self.assertEqual(labels, ["태그"])

    def test_auto_blog_never_renders_meta_lines(self):
        html_body, _ = auto_blog.clean_and_format_post("본문\nTITLE: 이상한 제목\nSEO_TITLES: a | b\nSEARCH_DESC: x")
        self.assertNotIn("이상한 제목", html_body)
        self.assertNotIn("SEO_TITLES", html_body)
        self.assertNotIn("SEARCH_DESC", html_body)

    def test_economy_body_html_renders_new_blocks_and_escapes(self):
        text = "도입\n## 요약\n### 소제목\n| 항목 | 값 |\n| --- | --- |\n| 수출 | 6% |\n- [ ] 확인\n<script>x</script>\n[NEWS_ID: 1]"
        news = [{"url": "https://yna.test/1"}]
        html_body = econ.body_html(text, news)
        self.assertIn("<h2", html_body)
        self.assertIn("<h3", html_body)
        self.assertIn("<table", html_body)
        self.assertIn("수출", html_body)
        self.assertIn("☐ 확인", html_body)
        self.assertIn("&lt;script&gt;", html_body)
        self.assertIn("https://yna.test/1", html_body)


class TestPromptsAndWritePost(unittest.TestCase):
    def test_seo_principles_text_matches_instruction(self):
        for phrase in (
            "검색자의 궁금증을 첫 부분에서 해결한다",
            "H2, H3 제목을 적절하게 활용한다",
            "표와 체크리스트를 활용해 가독성을 높인다",
            "자주 묻는 질문 4~5개를 추가한다",
            "사실이 확인되지 않은 내용은 추측하지 않는다",
            "공식 자료를 우선 확인하고 출처를 표시한다",
            "SEO 제목 3개 / 최종 추천 제목 / 검색 설명문 / 핵심 키워드 / 블로그 본문 / FAQ / 참고한 공식 자료",
        ):
            self.assertIn(phrase, seo_guide.SEO_PRINCIPLES)
        for field in ("TITLE:", "SEO_TITLES:", "SEARCH_DESC:", "KEYWORDS:"):
            self.assertIn(field, seo_guide.SEO_OUTPUT_FIELDS)

    def test_economy_prompt_has_seo_sections(self):
        now = datetime(2026, 12, 29, 22, 0, tzinfo=econ.KST)
        news = [{"title": "코스피 3,000", "desc": "코스피가 3,000을 넘었습니다.", "url": "https://yna.test/1"}]
        prompt, source = econ.build_prompt_source(now, "- 코스피: 3,000", "오늘 국내 증시가 열렸습니다.", news, "")
        self.assertIn("구글 SEO 콘텐츠 작성 지시서", prompt)
        self.assertIn("SEO_TITLES:", prompt)
        self.assertIn("## 자주 묻는 질문", prompt)
        self.assertIn("참고한 공식 자료", prompt)
        self.assertIn("## 오늘의 한 줄 요약", prompt)
        self.assertIn("[NEWS_ID: 번호]", prompt)
        self.assertIn("코스피가 3,000을 넘었습니다.", source)

    def test_write_post_strips_meta_and_keeps_news_id(self):
        fake = SAMPLE.replace("코스피가 3,000을 넘어선 배경과 환율·수출 영향을 한눈에 정리했습니다.", "코스피가 3,000을 넘었습니다.")
        with mock.patch.object(econ, "ask_gemini", return_value=fake):
            title, text = econ.write_post("prompt", "코스피 3,000을 넘었습니다. 수출이 늘었습니다.", "[12월 29일 경제 브리핑]")
        self.assertEqual(title, "[12월 29일 경제 브리핑] 코스피 3,000 돌파, 지금 확인할 것")
        for leak in ("SEO_TITLES", "SEARCH_DESC", "KEYWORDS", "TITLE:"):
            self.assertNotIn(leak, text)
        self.assertIn("[NEWS_ID: 1]", text)
        self.assertIn("| 항목 | 값 |", text)
        self.assertEqual(econ.LAST_SEO_META["keywords"], ["코스피", "환율", "수출"])
        self.assertEqual(econ.LAST_SEO_META["title"], "코스피 3,000 돌파, 지금 확인할 것")

    def test_naver_draft_message_contains_seo_block(self):
        parsed = seo_guide.parse_output(SAMPLE)
        msg = naver.format_draft_message(parsed, "본문입니다.\n■ 자주 묻는 질문", "#태그", "https://yna.test/1")
        self.assertIn("최종 추천 제목: 코스피", msg)
        self.assertIn("SEO 제목 3개", msg)
        self.assertIn("검색 설명문:", msg)
        self.assertIn("핵심 키워드: 코스피, 환율, 수출", msg)
        self.assertIn("본문입니다.", msg)
        self.assertIn("참고 기사 원문", msg)

    def test_naver_write_draft_keeps_naver_sections(self):
        out = """TITLE: 호떡 가격 인상 총정리
SEO_TITLES: 호떡 가격 인상 | 호떡 값 오른 이유 | 겨울 간식 호떡
SEARCH_DESC: 호떡 가격이 11.6% 오른 배경을 정리했습니다.
KEYWORDS: 호떡 가격, 호떡

호떡 가격이 11.6% 올랐어요.

■ 호떡 가격이 오른 이유
▪ 원재료
설명입니다.
| 항목 | 내용 |
| --- | --- |
| 호떡 | 11.6% |
□ 가격 확인하기

■ 자주 묻는 질문
▪ Q1. 얼마나 올랐나요?
11.6% 올랐어요.

■ 참고한 공식 자료
- 연합뉴스 기사

#호떡 #호떡가격"""
        pick = {"topic": "호떡 가격", "keyword": "호떡 가격", "titles": ["기본 제목"],
                "art": {"title": "호떡 가격 상승", "desc": "11.6% 올랐습니다.", "url": "https://yna.test/1", "cat": "생활정보"}}
        with mock.patch.object(naver, "ask_gemini", return_value=out):
            msg = naver.write_draft(pick, "호떡 가격이 11.6% 올랐습니다. " * 5, datetime(2026, 12, 29, tzinfo=econ.KST))
        self.assertIn("최종 추천 제목: 호떡 가격 인상 총정리", msg)
        self.assertIn("1. 호떡 가격 인상\n2. 호떡 값 오른 이유\n3. 겨울 간식 호떡", msg)
        self.assertIn("■ 자주 묻는 질문", msg)
        self.assertIn("▪ Q1. 얼마나 올랐나요?", msg)
        self.assertIn("| 호떡 | 11.6% |", msg)
        self.assertIn("□ 가격 확인하기", msg)
        self.assertIn("#호떡 #호떡가격", msg)
        self.assertNotIn("SEO_TITLES", msg)
        self.assertNotIn("KEYWORDS:", msg)


class TestAppSourcePrompts(unittest.TestCase):
    def test_app_content_prompts_include_seo_guide(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.py")
        src = open(path, encoding="utf-8").read()
        for fn in ("def rewrite_for_naver", "def generate_shopping_connect_review", "def generate_all_contents"):
            body = src.split(fn, 1)[1].split("\ndef ", 1)[0]
            self.assertIn("seo_guide.SEO_PRINCIPLES", body)
            self.assertIn("seo_guide.parse_output", body)
        self.assertIn("===BLOG_TITLE_START===", src)
        self.assertIn("===BLOG_POST_START===", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
