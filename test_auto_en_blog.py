"""auto_en_blog.py 검증 (네트워크·AI·Blogger 호출 없음)

- RSS 파싱, 요일별 주제 순환, 최근 영문 글과 겹치는 주제 회피, 오늘 영문 글 중복 발행 방지
- 영어 출력 지시 프롬프트와 SEO 메타 분리·누수 방지
- auto_life_blog.py MODE=issue 위임
"""
import unittest
from datetime import datetime
from unittest import mock

import auto_en_blog as en
import auto_life_blog as life
import seo_guide

KST = en.KST

RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><title>Test</title>
<item><title>Korea's December exports hit record on chip sales</title>
<link>https://en.yna.co.kr/view/AEN1</link><pubDate>Fri, 01 Jan 2027 09:10:46 +0900</pubDate>
<description><![CDATA[<p>South Korea's exports reached US$141.3 billion in December, driven by record chip sales.</p>]]></description></item>
<item><title>Seoul to host winter festival at Han River</title>
<link>https://en.yna.co.kr/view/AEN2</link><pubDate>Thu, 31 Dec 2026 10:00:00 +0900</pubDate>
<description><![CDATA[<p>Seoul will host a winter festival with lights and food stalls.</p>]]></description>
<content:encoded><![CDATA[<p>Seoul will host a winter festival from January 6 to 15 at the Han River park, featuring light shows and winter snacks.</p>]]></content:encoded></item>
<item><title>N. Korean leader visits mausoleum</title>
<link>https://en.yna.co.kr/view/AEN3</link><pubDate>Sat, 02 Jan 2027 09:00:00 +0900</pubDate>
<description>North Korea state media report.</description></item>
</channel></rss>"""


class TestFeedAndTopics(unittest.TestCase):
    def test_parse_feed_fields(self):
        items = en.parse_feed(RSS, "Yonhap News Agency")
        self.assertEqual(len(items), 3)
        first = items[0]
        self.assertEqual(first["source"], "Yonhap News Agency")
        self.assertEqual(first["url"], "https://en.yna.co.kr/view/AEN1")
        self.assertIn("141.3", first["text"])
        self.assertNotIn("<p>", first["text"])
        self.assertEqual(first["dt"].utcoffset().total_seconds(), 9 * 3600)
        second = items[1]
        self.assertIn("winter snacks", second["text"])  # description이 짧으면 content:encoded도 합친다

    def test_parse_feed_broken_xml_is_empty(self):
        self.assertEqual(en.parse_feed(b"not xml", "x"), [])

    def test_category_for_weekday_rotation(self):
        self.assertEqual(en.category_for(datetime(2027, 1, 2, 6, 40, tzinfo=KST)), "economy")  # 토
        self.assertEqual(en.category_for(datetime(2027, 1, 3, 6, 40, tzinfo=KST)), "travel")   # 일
        self.assertEqual(en.category_for(datetime(2027, 1, 4, 6, 40, tzinfo=KST)), "travel")   # 월
        self.assertEqual(en.category_for(datetime(2027, 1, 5, 6, 40, tzinfo=KST)), "economy")  # 화

    def arts(self):
        now = datetime(2027, 1, 2, 6, 40, tzinfo=KST)
        return [
            {"source": "Yonhap News Agency", "title": "Korea's monthly exports hit record on chip sales",
             "url": "https://a/1", "dt": now, "text": "Exports reached US$141.3 billion on record chip sales."},
            {"source": "Yonhap News Agency", "title": "Korea's chip boom to continue in 2027",
             "url": "https://a/2", "dt": now, "text": "Semiconductor exports will stay strong."},
            {"source": "The Korea Times", "title": "Watching your waistline? Tips for enjoying Korea's classic winter snacks",
             "url": "https://a/3", "dt": now, "text": "Hotteok and fish cake are classic winter snacks."},
        ]

    def test_choose_topic_economy_picks_exports(self):
        now = datetime(2027, 1, 2, 6, 40, tzinfo=KST)
        topic, chosen = en.choose_topic(self.arts(), "economy", [], now)
        self.assertEqual(topic["key"], "exports-chips")
        self.assertEqual(topic["mark"], "Korea Economy")
        self.assertEqual([a["url"] for a in chosen[:2]], ["https://a/1", "https://a/2"])
        self.assertIn("plain-English", topic["angle"])

    def test_choose_topic_travel(self):
        now = datetime(2027, 1, 3, 6, 40, tzinfo=KST)
        topic, chosen = en.choose_topic(self.arts(), "travel", [], now)
        self.assertEqual(topic["key"], "winter-food")
        self.assertEqual(topic["mark"], "Korea Guide")
        self.assertEqual(chosen[0]["url"], "https://a/3")

    def test_choose_topic_avoids_recent_title_topic(self):
        now = datetime(2027, 1, 2, 6, 40, tzinfo=KST)
        topic, _ = en.choose_topic(self.arts(), "economy", ["Korea Exports Hit Record on Chip Sales"], now)
        self.assertNotEqual(topic["key"], "exports-chips")

    def test_choose_topic_none_when_no_match(self):
        now = datetime(2027, 1, 2, 6, 40, tzinfo=KST)
        arts = [{"source": "X", "title": "Local bakery wins award", "url": "https://a/9", "dt": now, "text": "A bakery won."}]
        self.assertEqual(en.choose_topic(arts, "economy", [], now), (None, []))

    def test_posted_today_and_recent_titles(self):
        now = datetime(2027, 1, 2, 12, 0, tzinfo=KST)
        today_en = {"title": "Korea Exports Hit Record", "labels": ["English", "Korea Economy"], "published": "2027-01-02T06:40:00+09:00"}
        today_ko = {"title": "환율 전망", "labels": ["생활정보"], "published": "2027-01-02T09:50:00+09:00"}
        yday_en = {"title": "Korea Travel Tips", "labels": ["English", "Korea Guide"], "published": "2027-01-01T06:40:00+09:00"}
        self.assertTrue(en.posted_today([today_ko, today_en], now.date()))
        self.assertFalse(en.posted_today([today_ko, yday_en], now.date()))
        self.assertEqual(en.recent_english_titles([today_en, today_ko, yday_en], 4),
                         ["Korea Exports Hit Record", "Korea Travel Tips"])


class TestEnglishWriting(unittest.TestCase):
    def test_prompt_is_english_output_with_seo_meta(self):
        now = datetime(2027, 1, 2, 6, 40, tzinfo=KST)
        arts = [{"source": "Yonhap News Agency", "title": "Korea's monthly exports hit record on chip sales",
                 "url": "https://a/1", "dt": now, "text": "Exports reached US$141.3 billion."}]
        topic = {"key": "exports-chips", "name": "Korean exports", "mark": en.MARK_ECONOMY, "angle": en.TOPIC_ANGLES["economy"]}
        source = en.build_source(arts, now)
        prompt = en.build_prompt(topic, arts, source, now)
        for want in ("Write the entire post in natural English", seo_guide.SEO_PRINCIPLES, seo_guide.SEO_HEADER_GUIDE,
                     "TITLE:", "SEO_TITLES:", "SEARCH_DESC:", "KEYWORDS:", "## Frequently Asked Questions",
                     "## Official Sources", "[Source 1] Yonhap News Agency", "US$141.3 billion", "Korea Economy"):
            self.assertIn(want, prompt)

    def test_compose_strips_meta_and_unknown_number_lines(self):
        source = "[Source 1] Yonhap News Agency — Korea's monthly exports hit record on chip sales (2027-01-01)\n" \
                 "Korea's exports reached US$141.3 billion in December on record chip sales.\n\nToday's date: 2027-01-02 (KST)"
        raw = """TITLE: Korea Exports Hit Record on Chip Sales
SEO_TITLES: Korea Exports Record | Korea Chip Exports | Korea Trade December
SEARCH_DESC: Korea's December exports hit a record on chip sales.
KEYWORDS: Korea exports, chips, trade

Korea's exports reached US$141.3 billion in December.
Exports jumped 99.9 percent on a number nobody reported.
## Chip Sales Drive Exports
Korea's chip exports led the way.
#KoreaExports #ChipSales
"""
        with mock.patch.object(en, "ask_gemini", side_effect=[raw, raw, raw, raw]):
            title, body, meta = en.compose("prompt", source, "default")
        self.assertEqual(title, "Korea Exports Hit Record on Chip Sales")
        self.assertEqual(meta["keywords"], ["Korea exports", "chips", "trade"])
        self.assertIn("## Chip Sales Drive Exports", body)
        self.assertIn("US$141.3 billion", body)
        self.assertNotIn("99.9", body)
        for leak in ("SEO_TITLES", "SEARCH_DESC", "KEYWORDS", "TITLE:"):
            self.assertNotIn(leak, body)

    def test_english_labels_and_html(self):
        text = "Korea's exports reached US$141.3 billion.\n\n## Chip Sales Drive Exports\nKorea's chip exports led.\n\n- [ ] Check the trade data\n#KoreaExports #ChipSales"
        labels = en.build_labels([en.LABEL, en.MARK_ECONOMY] + __import__("re").findall(r"#([A-Za-z0-9_]{1,20})", text))
        self.assertEqual(labels[:2], ["English", "Korea Economy"])
        html_body = en.body_html(text, [])
        self.assertIn("<h2", html_body)
        self.assertIn("☐ Check the trade data", html_body)
        self.assertNotIn("#KoreaExports", html_body)

    def test_main_skips_when_today_english_post_exists(self):
        now = datetime.now(KST)
        items = [{"title": "Korea Exports Hit Record", "labels": ["English", "Korea Economy"], "published": now.isoformat()}]
        with mock.patch.object(en, "DRY_RUN", True), mock.patch.object(en, "recent_items", return_value=items), \
             mock.patch.object(en, "collect_articles", side_effect=AssertionError("should not collect")):
            en._main()  # 예외 없이 건너뛰면 통과

    def test_main_failure_sends_telegram_unless_dry_run(self):
        with mock.patch.object(en, "DRY_RUN", False), mock.patch.object(en, "_main", side_effect=RuntimeError("boom")), \
             mock.patch.object(en, "send_telegram") as tg:
            with self.assertRaises(RuntimeError):
                en.main()
        self.assertIn("English Blog 글 발행 실패", tg.call_args[0][0])
        with mock.patch.object(en, "DRY_RUN", True), mock.patch.object(en, "_main", side_effect=RuntimeError("boom")), \
             mock.patch.object(en, "send_telegram") as tg:
            with self.assertRaises(RuntimeError):
                en.main()
        tg.assert_not_called()


class TestLifeBlogDelegation(unittest.TestCase):
    def test_issue_mode_delegates_to_en_blog(self):
        with mock.patch.object(life, "MODE", "issue"), mock.patch.object(en, "main", return_value={"ok": True}) as em:
            self.assertEqual(life.main(), {"ok": True})
        em.assert_called_once_with()

    def test_life_and_issue_modes_still_defined(self):
        self.assertEqual("life", "life")
        self.assertIn("label", life.MODES["life"])
        self.assertIn("label", life.MODES["issue"])


if __name__ == "__main__":
    unittest.main()
