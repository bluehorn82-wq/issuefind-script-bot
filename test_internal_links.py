"""internal_links.py + 해결형 제목 규칙 검증 (네트워크·AI·Blogger 호출 없음)

- Blogger 피드 파싱, 같은 언어(국문/영문) 글끼리만 매칭
- 자기 자신(URL·제목) 제외, 2~3개 제한, 겹침 큰 순 정렬
- 피드 실패(429·예외·깨진 JSON) 시 예외 없이 빈 문자열 폴백
- 국문 "함께 보면 좋은 글" / 영문 "Related Guides" 박스 HTML 렌더링·이스케이프
- seo_guide 해결형/질문형/혜택형 제목 규칙이 지시서와 각 프롬프트에 들어갔는지
- 4개 발행 스크립트 모두 내부 링크를 붙이는지
"""
import os
import unittest
from datetime import datetime
from unittest import mock

import internal_links as il
import seo_guide
import auto_en_blog as en
import auto_economy_blog as econ

HERE = os.path.dirname(os.path.abspath(__file__))


def entry(title, url, labels=(), published="2027-01-01T09:00:00+09:00"):
    return {
        "title": {"$t": title},
        "link": [{"rel": "alternate", "type": "text/html", "href": url}],
        "category": [{"term": l} for l in labels],
        "published": {"$t": published},
    }


def feed(*entries):
    return {"feed": {"entry": list(entries)}}


POSTS = [
    {"title": "전국 휘발유 1800원대 육박", "url": "https://hotissuefind.blogspot.com/2027/01/1800.html",
     "labels": ["휘발유가격", "주유소가격", "생활정보"], "published": "2027-01-01T09:00:00+09:00"},
    {"title": "환율 전망과 원화 강세 배경 핵심 분석", "url": "https://hotissuefind.blogspot.com/2027/01/fx.html",
     "labels": ["환율", "원달러환율", "환율전망"], "published": "2027-01-01T08:00:00+09:00"},
    {"title": "휘발유 최고가격제 해제와 서울 아파트값 하락", "url": "https://hotissuefind.blogspot.com/2026/12/12-31.html",
     "labels": ["경제브리핑", "휘발유가격", "기름값"], "published": "2026-12-31T21:00:00+09:00"},
    {"title": "주유소 알뜰주유소 찾는 방법", "url": "https://hotissuefind.blogspot.com/2026/12/gas.html",
     "labels": ["주유소가격", "알뜰주유소"], "published": "2026-12-30T10:00:00+09:00"},
    {"title": "Korea Exports Hit Record on Chip Sales", "url": "https://hotissuefind.blogspot.com/2027/01/en1.html",
     "labels": ["English", "Korea Economy"], "published": "2027-01-01T07:00:00+09:00"},
    {"title": "Seoul Winter Festival Guide", "url": "https://hotissuefind.blogspot.com/2027/01/en2.html",
     "labels": ["English", "Korea Guide"], "published": "2026-12-31T07:00:00+09:00"},
]


class TestParseAndLang(unittest.TestCase):
    def test_parse_feed_extracts_fields(self):
        posts = il.parse_feed(feed(entry("제목 하나", "https://b/1", ["환율", "경제브리핑"])))
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["title"], "제목 하나")
        self.assertEqual(posts[0]["url"], "https://b/1")
        self.assertEqual(posts[0]["labels"], ["환율", "경제브리핑"])
        self.assertEqual(posts[0]["published"], "2027-01-01T09:00:00+09:00")

    def test_parse_feed_broken_is_empty(self):
        self.assertEqual(il.parse_feed({}), [])
        self.assertEqual(il.parse_feed(None), [])
        self.assertEqual(il.parse_feed({"feed": {}}), [])
        self.assertEqual(il.parse_feed({"feed": {"entry": [{"title": {"$t": "x"}}]}}), [])

    def test_detect_lang(self):
        self.assertEqual(il.detect_lang("휘발유값 오르나"), "ko")
        self.assertEqual(il.detect_lang("Korea Exports Hit Record", ["English", "Korea Economy"]), "en")
        self.assertEqual(il.detect_lang("Korea Exports Hit Record"), "en")  # 한글 없는 제목
        self.assertEqual(il.detect_lang("Seoul Festival Guide", []), "en")


class TestPickRelated(unittest.TestCase):
    def test_korean_picks_overlapping_only_and_english_posts(self):
        links = il.pick_related("휘발유값 왜 오르나? 얼마까지 오르나", posts=POSTS, lang="ko")
        urls = [l["url"] for l in links]
        self.assertTrue(2 <= len(urls) <= 3)
        self.assertIn("https://hotissuefind.blogspot.com/2027/01/1800.html", urls)
        self.assertIn("https://hotissuefind.blogspot.com/2026/12/12-31.html", urls)
        self.assertNotIn("https://hotissuefind.blogspot.com/2027/01/fx.html", urls)  # 환율 글은 무관
        for u in urls:
            self.assertNotIn("en1.html", u)
            self.assertNotIn("en2.html", u)  # 영문 글은 국문 글에 섞지 않는다

    def test_english_matches_only_english_posts(self):
        posts = POSTS + [{"title": "Korea Exports and Chip Sales Explained", "url": "https://b/en3",
                          "labels": ["English", "Korea Economy"], "published": "2026-12-30T07:00:00+09:00"}]
        links = il.pick_related("Korea Chip Exports: What the Record Means", posts=posts, lang="en")
        urls = [l["url"] for l in links]
        self.assertEqual(urls[0], "https://hotissuefind.blogspot.com/2027/01/en1.html")
        self.assertIn("https://b/en3", urls)
        self.assertTrue(all("en" in u for u in urls))
        self.assertNotIn("https://hotissuefind.blogspot.com/2027/01/1800.html", urls)  # 국문 글 제외

    def test_excludes_self_url_and_self_title(self):
        posts = [{"title": "휘발유값 해결 방법", "url": "https://hotissuefind.blogspot.com/2027/01/self.html?m=1",
                  "labels": ["휘발유가격"], "published": "2027-01-02T09:00:00+09:00"},
                 {"title": "휘발유값 해결 방법", "url": "https://hotissuefind.blogspot.com/2027/01/other.html",
                  "labels": ["휘발유가격"], "published": "2027-01-01T09:00:00+09:00"},
                 {"title": "휘발유 절약 방법", "url": "https://hotissuefind.blogspot.com/2027/01/keep.html",
                  "labels": ["휘발유가격"], "published": "2026-12-31T09:00:00+09:00"}]
        links = il.pick_related("휘발유값 해결 방법", current_url="https://hotissuefind.blogspot.com/2027/01/self.html",
                                posts=posts, lang="ko")
        urls = [l["url"] for l in links]
        self.assertNotIn("https://hotissuefind.blogspot.com/2027/01/self.html?m=1", urls)  # 쿼리 붙은 자기 URL
        self.assertNotIn("https://hotissuefind.blogspot.com/2027/01/other.html", urls)  # 같은 제목
        self.assertEqual(urls, ["https://hotissuefind.blogspot.com/2027/01/keep.html"])

    def test_limit_three_and_sorted_by_overlap(self):
        posts = [
            {"title": "환율 글", "url": "https://b/1", "labels": ["환율"], "published": "2027-01-01T00:00:00+09:00"},
            {"title": "환율과 코스피", "url": "https://b/2", "labels": ["환율", "코스피"], "published": "2026-12-01T00:00:00+09:00"},
            {"title": "환율 전망", "url": "https://b/3", "labels": ["환율", "코스피", "수출"], "published": "2026-11-01T00:00:00+09:00"},
            {"title": "환율과 물가", "url": "https://b/4", "labels": ["환율", "물가"], "published": "2026-10-01T00:00:00+09:00"},
        ]
        links = il.pick_related("환율 코스피 수출 전망", posts=posts, lang="ko")
        self.assertEqual(len(links), 3)
        self.assertEqual(links[0]["url"], "https://b/3")  # 겹침 3개로 가장 높음
        self.assertEqual(links[1]["url"], "https://b/2")  # 겹침 2개, b/4보다 최신

    def test_no_match_returns_empty(self):
        self.assertEqual(il.pick_related("날씨와 미세먼지", posts=POSTS, lang="ko"), [])


class TestFeedFailureAndRender(unittest.TestCase):
    def test_429_returns_empty_without_raising(self):
        resp = mock.Mock(status_code=429, text="Too Many Requests")
        with mock.patch.object(il.requests, "get", return_value=resp) as get:
            out = il.related_links_html("휘발유값 오르나")
        get.assert_called_once()
        self.assertEqual(out, "")

    def test_exception_returns_empty_without_raising(self):
        with mock.patch.object(il.requests, "get", side_effect=OSError("network down")):
            self.assertEqual(il.related_links_html("휘발유값 오르나"), "")

    def test_broken_json_returns_empty(self):
        resp = mock.Mock(status_code=200)
        resp.json.side_effect = ValueError("bad json")
        with mock.patch.object(il.requests, "get", return_value=resp):
            self.assertEqual(il.related_links_html("휘발유값 오르나"), "")

    def test_feed_ok_renders_korean_box(self):
        resp = mock.Mock(status_code=200)
        resp.json.return_value = feed(*[
            entry(p["title"], p["url"], p["labels"], p["published"]) for p in POSTS
        ])
        with mock.patch.object(il.requests, "get", return_value=resp):
            out = il.related_links_html("휘발유값 왜 오르나? 얼마까지 오르나")
        self.assertIn("함께 보면 좋은 글", out)
        self.assertIn("https://hotissuefind.blogspot.com/2027/01/1800.html", out)
        self.assertIn("<ul", out)
        self.assertNotIn("Related Guides", out)

    def test_render_english_heading_and_escape(self):
        out = il.render_links_html([{"title": "Korea <Tips> & Guide", "url": "https://b/1?a=1&b=2"}], "en")
        self.assertIn("Related Guides", out)
        self.assertNotIn("함께 보면 좋은 글", out)
        self.assertIn("Korea &lt;Tips&gt; &amp; Guide", out)
        self.assertIn("https://b/1?a=1&amp;b=2", out)
        self.assertIn("target='_blank'", out)
        self.assertIn("rel='noopener noreferrer'", out)

    def test_render_no_links_is_empty(self):
        self.assertEqual(il.render_links_html([], "ko"), "")
        self.assertEqual(il.render_links_html([{"title": "", "url": ""}], "en"), "")

    def test_empty_feed_returns_empty(self):
        resp = mock.Mock(status_code=200)
        resp.json.return_value = {"feed": {}}
        with mock.patch.object(il.requests, "get", return_value=resp):
            self.assertEqual(il.related_links_html("휘발유값 오르나"), "")


class TestTitleRulesAndWiring(unittest.TestCase):
    def test_title_rules_text(self):
        ko, en_txt = seo_guide.TITLE_RULES_KO, seo_guide.TITLE_RULES_EN
        for phrase in ("질문형", "해결형", "혜택형", "과장·낚시 금지", "자료에 없는 숫자", "35자 안"):
            self.assertIn(phrase, ko)
        for phrase in ("question", "how-to", "benefit", "clickbait", "not in the source material", "under 60 characters"):
            self.assertIn(phrase, en_txt)
        self.assertIn("전국 휘발유 1800원대 육박", ko)  # 나쁜 예(뉴스 요약형) 명시
        self.assertIn(seo_guide.TITLE_RULES_KO, seo_guide.SEO_HEADER_GUIDE)
        self.assertEqual(seo_guide.title_rules("ko"), ko)
        self.assertEqual(seo_guide.title_rules("en"), en_txt)

    def test_korean_prompts_include_title_rules(self):
        now = datetime(2026, 12, 29, 22, 0, tzinfo=econ.KST)
        news = [{"title": "코스피 3,000", "desc": "코스피가 3,000을 넘었습니다.", "url": "https://yna.test/1"}]
        prompt, _ = econ.build_prompt_source(now, "- 코스피: 3,000", "오늘 국내 시장", news, "")
        self.assertIn(seo_guide.TITLE_RULES_KO, prompt)
        # auto_blog / auto_life_blog 프롬프트도 SEO_HEADER_GUIDE(제목 규칙 포함)를 그대로 쓴다
        for name in ("auto_blog.py", "auto_life_blog.py"):
            src = open(os.path.join(HERE, name), encoding="utf-8").read()
            self.assertIn("seo_guide.SEO_HEADER_GUIDE", src)

    def test_english_prompt_includes_english_title_rules(self):
        now = datetime(2027, 1, 2, 6, 40, tzinfo=econ.KST)
        arts = [{"source": "Yonhap News Agency", "title": "Korea exports hit record", "url": "https://a/1",
                 "dt": now, "text": "Exports reached US$141.3 billion."}]
        topic = {"key": "exports-chips", "name": "Korean exports", "mark": en.MARK_ECONOMY, "angle": en.TOPIC_ANGLES["economy"]}
        prompt = en.build_prompt(topic, arts, en.build_source(arts, now), now)
        self.assertIn(seo_guide.TITLE_RULES_EN, prompt)
        self.assertIn("not a news-headline summary", prompt)

    def test_all_four_publishers_wire_internal_links(self):
        for name, lang in (("auto_blog.py", None), ("auto_life_blog.py", "ko"),
                           ("auto_economy_blog.py", "ko"), ("auto_en_blog.py", "en")):
            src = open(os.path.join(HERE, name), encoding="utf-8").read()
            self.assertIn("import internal_links", src, name)
            self.assertIn("internal_links.related_links_html(", src, name)
            if lang:
                self.assertIn(f'lang="{lang}"', src, name)
            self.assertIn("내부링크:", src, name)  # 시험 실행 출력에도 관련 글 HTML을 남긴다


if __name__ == "__main__":
    unittest.main(verbosity=2)
