"""images.py: 서로 다른 사진 2장 이상, 중복 제거, 보조 검색어 폴백, H2 분산 삽입, 1장/0장 안전 처리."""
import unittest
from unittest import mock
import images as img


def photo(n, site="Wikimedia Commons", lic="CC BY-SA 4.0"):
    return {
        "url": f"https://upload.wikimedia.org/w/thumb/{n}.jpg/1280px-{n}.jpg",
        "check": f"https://upload.wikimedia.org/w/thumb/{n}.jpg/640px-{n}.jpg",
        "page": f"https://commons.wikimedia.org/wiki/File:{n}.jpg",
        "by": f"작가{n}", "site": site, "lic": lic,
        "lic_url": "https://creativecommons.org/licenses/by-sa/4.0",
        "title": f"File:{n}.jpg",
    }


def body_with_h2(n):
    parts = ["<p>도입 문단입니다.</p>"]
    for i in range(1, n + 1):
        parts.append(f"<h2 style='x'>소제목 {i}</h2><p>본문 {i} 내용</p>")
    return "".join(parts)


class TestFindImages(unittest.TestCase):
    def run_find(self, queries, search_map, count=3, used="", suitable=None, extra=None):
        calls = []

        def fake_search(q):
            calls.append(q)
            return [dict(p) for p in search_map.get(q, [])]

        with mock.patch.object(img, "_queries", return_value=list(queries)), \
             mock.patch.object(img, "PEXELS_KEY", ""), \
             mock.patch.object(img, "_commons", side_effect=fake_search), \
             mock.patch.object(img, "_suitable", side_effect=suitable or (lambda p, t: "")):
            got = img.find_images("테스트 글", used=used, count=count, fallback_queries=extra)
        return got, calls

    def test_two_distinct_images(self):
        got, calls = self.run_find(["market"], {"market": [photo("a"), photo("b"), photo("c")]}, count=2)
        self.assertEqual([p["page"] for p in got], [photo("a")["page"], photo("b")["page"]])
        self.assertEqual(calls, ["market"])

    def test_dedup_same_url_or_title(self):
        dup_url = dict(photo("a"), title="File:other.jpg")
        dup_title = dict(photo("aa"), title=photo("a")["title"])
        got, _ = self.run_find(["market"], {"market": [photo("a"), dup_url, dup_title, photo("b")]}, count=3)
        self.assertEqual([p["page"] for p in got], [photo("a")["page"], photo("b")["page"]])

    def test_used_image_skipped(self):
        used = f"<img src='{photo('a')['url']}'/>"
        got, _ = self.run_find(["market"], {"market": [photo("a"), photo("b")]}, count=3, used=used)
        self.assertEqual([p["page"] for p in got], [photo("b")["page"]])

    def test_fallback_queries_when_primary_short(self):
        # q1에서 1장뿐 → 보조 검색어(호출자 관련어 + 낱말)로 넘어가 2장째 확보
        got, calls = self.run_find(
            ["Korean eomuk", "fish cake"],
            {"Korean eomuk": [photo("a")], "fish cake": [photo("a")], "winter snack": [photo("b")]},
            count=2, extra=["winter snack"])
        self.assertEqual(len(got), 2)
        self.assertEqual([p["page"] for p in got], [photo("a")["page"], photo("b")["page"]])
        self.assertIn("winter snack", calls)
        # 보조 검색어는 기본 검색어 뒤에만 나온다
        self.assertGreater(calls.index("winter snack"), calls.index("fish cake"))

    def test_fallback_word_split_when_no_extra(self):
        got, calls = self.run_find(
            ["gas station"], {"gas station": [photo("a")], "gas": [photo("b")]}, count=2)
        self.assertEqual(len(got), 2)
        self.assertIn("gas", calls)

    def test_only_one_image_is_safe(self):
        got, _ = self.run_find(["market"], {"market": [photo("a")]}, count=3)
        self.assertEqual(len(got), 1)

    def test_zero_images_is_safe(self):
        got, _ = self.run_find(["market"], {}, count=3)
        self.assertEqual(got, [])

    def test_inappropriate_topic_returns_empty_without_search(self):
        calls = []
        with mock.patch.object(img, "_queries", return_value=[]), \
             mock.patch.object(img, "_commons", side_effect=lambda q: calls.append(q) or []):
            self.assertEqual(img.find_images("사망 사고", count=3), [])
        self.assertEqual(calls, [])

    def test_suitable_rejection_still_fills_from_next(self):
        def suitable(p, t):
            return "소재가 전혀 다름" if p["title"].endswith("bad.jpg") else ""
        bad = dict(photo("bad"))
        got, _ = self.run_find(["market"], {"market": [bad, photo("b")]}, count=1, suitable=suitable)
        self.assertEqual([p["page"] for p in got], [photo("b")["page"]])

    def test_count_one_matches_legacy(self):
        with mock.patch.object(img, "_queries", return_value=["market"]), \
             mock.patch.object(img, "PEXELS_KEY", ""), \
             mock.patch.object(img, "_commons", return_value=[photo("a"), photo("b")]), \
             mock.patch.object(img, "_suitable", return_value=""):
            self.assertEqual(img.image_html("제목"), img.image_html_list("제목", count=1)[0])


class TestYesParsing(unittest.TestCase):
    def test_markdown_bold_yes_is_accepted(self):
        self.assertTrue(img._is_yes("YES"))
        self.assertTrue(img._is_yes("**YES**"))
        self.assertTrue(img._is_yes(" yes, suitable"))
        self.assertFalse(img._is_yes("NO"))
        self.assertFalse(img._is_yes("**NO**"))
        self.assertFalse(img._is_yes(""))


class TestFigureHtml(unittest.TestCase):
    def test_korean_caption_and_license(self):
        html = img._figure_html(photo("a"), "제목", "ko")
        self.assertIn("<img src='", html)
        self.assertIn("자료사진 · 작가a", html)
        self.assertIn("Wikimedia Commons", html)
        self.assertIn("CC BY-SA 4.0", html)
        self.assertIn("creativecommons.org", html)

    def test_english_caption(self):
        html = img._figure_html(photo("a", site="Pexels", lic=""), "Korea travel", "en")
        self.assertIn("Photo · 작가a", html)
        self.assertNotIn("자료사진", html)
        self.assertIn("photo'", html)

    def test_image_html_list_zero_and_one(self):
        with mock.patch.object(img, "find_images", return_value=[]):
            self.assertEqual(img.image_html_list("제목"), [])
            self.assertEqual(img.image_html("제목"), "")
        with mock.patch.object(img, "find_images", return_value=[photo("a")]):
            figs = img.image_html_list("제목")
            self.assertEqual(len(figs), 1)
            self.assertEqual(img.image_html("제목"), figs[0])


class TestInsertion(unittest.TestCase):
    def test_first_at_top_rest_between_h2(self):
        figs = [f"<div>F{i}</div>" for i in range(3)]
        body = body_with_h2(4)
        out = img.place_images(body, figs)
        self.assertTrue(out.startswith(figs[0]))
        self.assertEqual(out.count("<h2"), 4)
        # 남은 두 장은 H2 섹션 사이에 분산(첫 H2 앞 도입부에는 안 들어감)
        p1, p2 = out.index(figs[1]), out.index(figs[2])
        self.assertLess(out.index("<h2"), p1)
        self.assertLess(p1, p2)
        h2_positions = [i for i in range(len(out)) if out.startswith("<h2", i)]
        self.assertTrue(any(h < p1 for h in h2_positions) and any(h > p1 for h in h2_positions))
        self.assertTrue(any(h < p2 for h in h2_positions) and any(h > p2 for h in h2_positions))
        # 원문 본문은 손상되지 않음
        self.assertEqual(out.replace(figs[0], "").replace(figs[1], "").replace(figs[2], ""), body)

    def test_two_images_one_mid(self):
        body = body_with_h2(2)
        out = img.place_images(body, ["<div>TOP</div>", "<div>MID</div>"])
        self.assertTrue(out.startswith("<div>TOP</div>"))
        h2_2 = out.index("<h2", out.index("<h2") + 1)
        self.assertLess(out.index("<div>MID</div>"), h2_2)
        self.assertGreater(out.index("<div>MID</div>"), out.index("</h2>"))

    def test_no_h2_appends_remaining(self):
        body = "<p>한 문단뿐</p>"
        out = img.place_images(body, ["<div>TOP</div>", "<div>MID</div>"])
        self.assertEqual(out, "<div>TOP</div><p>한 문단뿐</p><div>MID</div>")

    def test_one_h2_appends_remaining(self):
        body = body_with_h2(1)
        out = img.place_images(body, ["<div>TOP</div>", "<div>MID</div>"])
        self.assertTrue(out.endswith("</p><div>MID</div>"))

    def test_empty_figures_returns_body(self):
        body = body_with_h2(3)
        self.assertEqual(img.place_images(body, []), body)
        self.assertEqual(img.place_images(body, ["", None]), body)

    def test_more_figures_than_gaps_uses_every_gap_then_appends(self):
        body = body_with_h2(2)  # 경계 1개
        figs = [f"<div>F{i}</div>" for i in range(4)]
        out = img.place_images(body, figs)
        self.assertEqual(out.count("<div>F"), 4)
        self.assertTrue(out.startswith(figs[0]))
        self.assertTrue(out.endswith(figs[2] + figs[3]))


if __name__ == "__main__":
    unittest.main()
