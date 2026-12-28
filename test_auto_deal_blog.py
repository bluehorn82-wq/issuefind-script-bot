"""auto_deal_blog.py 단위 테스트 (네트워크·텔레그램·블로그·Gemini 호출 없음)"""
import json, os, tempfile, unittest
from datetime import datetime
from unittest import mock

import auto_deal_blog as m


def mk_pick(src, name, price="", note="", url="https://example.com/1", title=None):
    deal = {"title": title or name, "url": url, "source": src, "detail": ""}
    return {"deal": deal, "name": name, "price": price, "note": note}


class TestNaverBlogCopy(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 28, 12, 30)
        self.picks = [
            mk_pick("클리앙", "아마존 에어팟 프로 3", "$149.00", "미국내 무료배송", "https://www.clien.net/service/board/jirum/19303302"),
            mk_pick("인벤", "제니퍼룸 BLDC 스탠딩 헤어드라이기", "199,000원", "배송 무료 / 네이버쇼핑", "https://party.inven.co.kr/hotdeal/view/360090"),
            mk_pick("개드립", "토스 2만원 받기", "20,000원", "", "https://www.dogdrip.net/hotdeal/740147186"),
            mk_pick("이토랜드", "99VITAL 비타민C 3000", "9,900원", "무료배송", "https://etoland.co.kr/hit/hotdeal/view/test-9695507"),
        ]

    def test_plain_text_no_markdown_or_html(self):
        picks = [dict(p, name="**강조** <b>상품</b> ##제목", note="<i>조건</i> **굵게**") for p in self.picks]
        text = m.build_naver_blog_copy(picks, self.now)
        self.assertNotIn("**", text)
        self.assertNotIn("##", text)
        self.assertNotRegex(text, r"<[^>]+>")

    def test_contains_title_source_link_hashtags(self):
        text = m.build_naver_blog_copy(self.picks, self.now)
        self.assertTrue(text.startswith("[오늘의 핫딜] 12월 28일 가성비 특가 TOP 4 ("))
        self.assertIn("1. [클리앙] 아마존 에어팟 프로 3", text)
        self.assertIn("2. [인벤] 제니퍼룸 BLDC 스탠딩 헤어드라이기", text)
        self.assertIn("자세히 보기: https://www.clien.net/service/board/jirum/19303302", text)
        self.assertIn("가격과 재고는 실시간으로 바뀔 수 있으니", text)
        self.assertIn("공감과 이웃추가", text)
        tag_line = text.strip().split("\n")[-1]
        tags = tag_line.split()
        self.assertTrue(5 <= len(tags) <= 8, tags)
        self.assertTrue(all(t.startswith("#") for t in tags))
        self.assertIn("#오늘의핫딜", tags)
        self.assertIn("#특가정보", tags)

    def test_clip_over_4096(self):
        long_picks = [mk_pick("클리앙", "아주 긴 상품명 " * 200, "9,900원", "조건 " * 300, f"https://example.com/{i}") for i in range(5)]
        text = m.build_naver_blog_copy(long_picks, self.now)
        self.assertLessEqual(len(text), 4096)
        self.assertTrue(text.endswith("…"))

    def test_clip_helper_keeps_lines(self):
        text = "\n".join("줄" * 20 for _ in range(500))
        clipped = m.clip_telegram_text(text, 4096)
        self.assertLessEqual(len(clipped), 4096)
        lines = clipped.split("\n")
        self.assertTrue(all(l == "줄" * 20 for l in lines[:-1]))
        self.assertTrue(lines[-1].endswith("…"))

    def test_empty_picks(self):
        self.assertEqual(m.build_naver_blog_copy([], self.now), "")


class TestFetchRealHotdeals(unittest.TestCase):
    def make_items(self, src, n, score_base=1):
        names = ["에어팟", "키보드", "마우스", "모니터", "냉장고", "청소기", "가습기", "선풍기", "토스터", "블렌더"]
        return [m.make_deal(f"{names[i]} {i}00원", f"https://ex.com/{src}/{i}", src,
                            reco=i * score_base) for i in range(n)]

    def test_per_source_limit_3_and_popularity_order(self):
        items = self.make_items("테스트", 10)  # reco 0..9
        with mock.patch.object(m, "fetch_clien", return_value=items), \
             mock.patch.object(m, "fetch_inven", return_value=[]), \
             mock.patch.object(m, "fetch_dogdrip", return_value=[]), \
             mock.patch.object(m, "fetch_etoland", return_value=[]):
            deal_map, lines = m.fetch_real_hotdeals()
        self.assertEqual(len(deal_map), 3)
        titles = [d["title"] for d in deal_map.values()]
        # 추천 수가 가장 높은 9, 8, 7 이 순서대로 뽑혀야 함
        self.assertEqual([t.split()[-1] for t in titles], ["900원", "800원", "700원"])
        self.assertTrue(all(d["source"] == "테스트" for d in deal_map.values()))
        self.assertTrue(lines[0].startswith("[번호 1] [테스트] "))

    def test_popularity_beats_newest_order(self):
        # 최신 글(0추천, 0댓글) 여러 개와, 묵은 글이지만 추천·댓글 높은 글이 함께 있을 때
        old_hot = m.make_deal("인기 상품 A 10,000원", "https://ex.com/a", "테스트", reco=5, cmt=20, views=100)
        newest = [m.make_deal(f"새 글 {i}", f"https://ex.com/n{i}", "테스트", reco=0, cmt=0, views=5) for i in range(10)]
        with mock.patch.object(m, "fetch_clien", return_value=newest + [old_hot]), \
             mock.patch.object(m, "fetch_inven", return_value=[]), \
             mock.patch.object(m, "fetch_dogdrip", return_value=[]), \
             mock.patch.object(m, "fetch_etoland", return_value=[]):
            deal_map, _ = m.fetch_real_hotdeals()
        self.assertIn("인기 상품 A 10,000원", [d["title"] for d in deal_map.values()])
        self.assertEqual(next(iter(deal_map.values()))["title"], "인기 상품 A 10,000원")

    def test_ended_and_duplicate_filtered(self):
        items = [
            m.make_deal("[종료] 끝난 특가", "https://ex.com/1", "테스트", reco=9),
            m.make_deal("품절된 특가", "https://ex.com/2", "테스트", reco=8),
            m.make_deal("마감 임박 특가", "https://ex.com/3", "테스트", reco=7),
            m.make_deal("살아있는 특가 하나 5,000원", "https://ex.com/4", "테스트", reco=3),
            m.make_deal("살아있는 특가 하나 5,000원", "https://ex.com/4", "테스트", reco=3),  # 같은 URL 중복
            m.make_deal("커피머신 6,000원", "https://ex.com/5", "테스트", reco=2),
        ]
        with mock.patch.object(m, "fetch_clien", return_value=items), \
             mock.patch.object(m, "fetch_inven", return_value=[]), \
             mock.patch.object(m, "fetch_dogdrip", return_value=[]), \
             mock.patch.object(m, "fetch_etoland", return_value=[]):
            deal_map, _ = m.fetch_real_hotdeals()
        self.assertEqual(sorted(d["title"] for d in deal_map.values()),
                         ["살아있는 특가 하나 5,000원", "커피머신 6,000원"])

    def test_cross_source_similar_title_and_failure_isolation(self):
        def boom():
            raise RuntimeError("blocked 403")
        dup = [m.make_deal("에어팟 프로 3 할인 149달러", "https://ex.com/dup1", "A", reco=5),
               m.make_deal("명품 사과 세트 20,000원", "https://ex.com/a1", "A", reco=4)]
        other = [m.make_deal("에어팟 프로 3 할인 149달러!!", "https://ex.com/dup2", "B", reco=3),
                 m.make_deal("비타민C 9,900원", "https://ex.com/b1", "B", reco=2)]
        with mock.patch.object(m, "fetch_clien", return_value=dup), \
             mock.patch.object(m, "fetch_inven", side_effect=boom), \
             mock.patch.object(m, "fetch_dogdrip", return_value=other), \
             mock.patch.object(m, "fetch_etoland", side_effect=boom):
            deal_map, lines = m.fetch_real_hotdeals()
        titles = [d["title"] for d in deal_map.values()]
        self.assertEqual(sum(1 for t in titles if "에어팟" in t), 1)
        self.assertIn("비타민C 9,900원", titles)
        self.assertEqual({d["source"] for d in deal_map.values()}, {"A", "B"})
        self.assertEqual(len(deal_map), 3)


class TestParsers(unittest.TestCase):
    def _resp(self, text):
        r = mock.Mock()
        r.text = text
        r.raise_for_status = lambda: None
        return r

    def test_parse_clien_fields(self):
        html = '''<div class="list_item symph_row jirum" data-comment-count="6" data-role="list-row">
          <div class="list_symph view_symph"><em class="none">0</em></div>
          <span class="list_subject"><a data-role="list-title-text" href="/service/board/jirum/123?po=0">보스 사운드링크 2세대 (10.7만)</a></span>
          <div class="list_hit"><span class="hit">15.2 k</span></div></div>
          <div class="list_item symph_row jirum sold_out" data-comment-count="4" data-role="list-row">
          <a data-role="list-title-text" href="/service/board/jirum/456?po=0">품절된 글</a><div class="list_hit"><span class="hit">4346</span></div></div>'''
        with mock.patch.object(m.requests, "get", side_effect=[self._resp(html), self._resp(html)]):
            items = m.fetch_clien()
        self.assertEqual(len(items), 2)  # 2쪽 모두 조회, sold_out은 제외되어 쪽당 1건
        d = items[0]
        self.assertEqual(d["title"], "보스 사운드링크 2세대 (10.7만)")
        self.assertEqual(d["url"], "https://www.clien.net/service/board/jirum/123")
        self.assertEqual(d["cmt"], 6)
        self.assertEqual(d["views"], 15200)
        self.assertEqual(d["source"], "클리앙")

    def test_parse_inven_fields(self):
        html = '''<div class="list-item"><a class="thumbnail" href="https://party.inven.co.kr/hotdeal/view/1"></a>
          <div class="text"><div class="top"><div class="title"><a href="https://party.inven.co.kr/hotdeal/view/1"><span class="category">[식품]</span> 고래사어묵 어묵떡볶이</a></div></div>
          <div class="bottom"><a class="left"><p class="price">6,210원</p><p class="delivery">배송 무료</p><p class="shop">쿠팡</p></a>
          <div class="right"><p class="date">19:15</p><p class="count">조회 120</p><p class="recommend">추천 3</p></div></div></div></div>'''
        with mock.patch.object(m.requests, "get", return_value=self._resp(html)):
            items = m.fetch_inven()
        self.assertEqual(len(items), 1)
        d = items[0]
        self.assertIn("고래사어묵", d["title"])
        self.assertEqual(d["views"], 120)
        self.assertEqual(d["reco"], 3)
        self.assertIn("6,210원", d["detail"])
        self.assertIn("쿠팡", d["detail"])

    def test_parse_dogdrip_fields(self):
        html = '''<ul class="ed list"><li class="notice"><a class="ed link-reset title-link" href="/hotdeal/1">공지</a></li>
          <li class="ed flex webzine popular-item"><div class="ed list-header"><h5 class="ed title"><a class="ed title-link" href="/hotdeal/741490325?sort_index=popular">[요기요] 5000원 쿠폰 .</a><span class="ed text-primary text-xxsmall">9</span></h5></div>
          <div class="ed list-meta"><span class="ed text-xxsmall text-muted">[식품]</span>
          <span class="ed text-xxsmall margin-right-xsmall"><span class="ed text-xxsmall text-primary"><i class="far fa-thumbs-up"></i></span><span class="ed text-xxsmall text-primary">5</span></span></div></div></li></ul>'''
        with mock.patch.object(m.requests, "get", return_value=self._resp(html)):
            items = m.fetch_dogdrip()
        self.assertEqual(len(items), 1)
        d = items[0]
        self.assertEqual(d["url"], "https://www.dogdrip.net/hotdeal/741490325")
        self.assertEqual(d["reco"], 5)
        self.assertEqual(d["cmt"], 9)

    def test_parse_etoland_fields(self):
        payload = (r'\"wrId\":10,\"category\":\"식품\",\"device\":\"pc\",\"subject\":\"사과 세트 10,000원\",\"isNew\":\"y\",'
                   r'\"isSecret\":false,\"isAnonymous\":false,\"commentCount\":4,\"isAttached\":\"n\",\"writeDateTimestamp\":1,'
                   r'\"recommendCount\":7,\"nogoodCount\":0,\"viewCount\":250,\"slug\":\"사과-세트-10\",\"mediaIcon\":\"image\",\"boTable\":\"hotdeal\"},')
        detail = r'\"wrId\":10,\"title\":\"사과 세트 10,000원\",\"price\":\"10,000원\",\"deliveryInfo\":\"무료배송\",\"store\":\"쿠팡\"'
        with mock.patch.object(m.requests, "get", return_value=self._resp(payload + detail)):
            items = m.fetch_etoland()
        self.assertEqual(len(items), 1)
        d = items[0]
        self.assertEqual(d["title"], "사과 세트 10,000원")
        self.assertEqual(d["url"], "https://etoland.co.kr/hit/hotdeal/view/사과-세트-10")
        self.assertEqual((d["reco"], d["cmt"], d["views"]), (7, 4, 250))
        self.assertIn("10,000원", d["detail"])


class TestSendDealsToTelegram(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hist = os.path.join(self.tmp.name, "deals.json")
        self.patches = [
            mock.patch.object(m, "HISTORY_FILE", self.hist),
            mock.patch.object(m, "TG_TOKEN", "TEST_TOKEN"),
            mock.patch.object(m, "TG_CHAT_ID", "12345"),
            mock.patch.object(m, "DRY_RUN", False),
        ]
        for p in self.patches:
            p.start()
        self.now = datetime(2026, 12, 28, 12, 30)
        self.deal_map = {
            "1": m.make_deal("[끌올] 아마존 에어팟 프로 3 ($149.00)", "https://www.clien.net/service/board/jirum/19303302", "클리앙", cmt=31, views=33700),
            "2": m.make_deal("제니퍼룸 BLDC 헤어드라이기", "https://party.inven.co.kr/hotdeal/view/360090", "인벤", views=15, detail="199,000원 / 배송 무료 / 네이버쇼핑"),
            "3": m.make_deal("토스 2만원 받기 20,000원", "https://www.dogdrip.net/hotdeal/740147186", "개드립", reco=19, cmt=31),
        }
        self.gemini_reply = json.dumps([
            {"id": 1, "name": "아마존 에어팟 프로 3", "price": "$149.00", "note": "미국내 무료배송"},
            {"id": 2, "name": "제니퍼룸 헤어드라이기", "price": "199,000원", "note": "배송 무료"},
            {"id": 3, "name": "토스 2만원 받기", "price": "20,000원", "note": ""},
        ])

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def _ok(self):
        r = mock.Mock()
        r.status_code = 200
        r.text = "ok"
        return r

    def test_sends_two_messages_with_source_and_blog_copy(self):
        with mock.patch.object(m, "ask_gemini", return_value=self.gemini_reply), \
             mock.patch.object(m.requests, "post", return_value=self._ok()) as post:
            m.send_deals_to_telegram(self.deal_map, self.now)
        self.assertEqual(post.call_count, 2)
        msg1 = post.call_args_list[0].kwargs["data"]["text"]
        msg2 = post.call_args_list[1].kwargs["data"]["text"]
        self.assertIn("1. [클리앙] 아마존 에어팟 프로 3 — $149.00", msg1)
        self.assertIn("2. [인벤] 제니퍼룸 헤어드라이기 — 199,000원", msg1)
        self.assertIn("3. [개드립] 토스 2만원 받기 — 20,000원", msg1)
        self.assertIn("🔗 https://www.clien.net/service/board/jirum/19303302", msg1)
        self.assertTrue(msg2.startswith("[오늘의 핫딜] 12월 28일 가성비 특가 TOP 3"))
        self.assertIn("[클리앙]", msg2)
        self.assertNotIn("**", msg2)
        self.assertNotIn("##", msg2)
        self.assertNotIn("복사", msg2)  # 안내 문구 없이 순수 본문
        with open(self.hist, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(len(saved), 1)
        self.assertEqual({d["source"] for d in saved[0]["deals"]}, {"클리앙", "인벤", "개드립"})

    def test_blog_copy_failure_is_harmless(self):
        with mock.patch.object(m, "ask_gemini", return_value=self.gemini_reply), \
             mock.patch.object(m, "build_naver_blog_copy", side_effect=RuntimeError("boom")), \
             mock.patch.object(m.requests, "post", return_value=self._ok()) as post:
            m.send_deals_to_telegram(self.deal_map, self.now)  # 예외가 밖으로 나오면 실패
        self.assertEqual(post.call_count, 1)  # 메시지 1만 전송
        self.assertTrue(os.path.exists(self.hist))  # 기록 저장은 정상

    def test_second_message_send_failure_is_harmless(self):
        calls = []

        def post_side(url, data=None, timeout=None):
            calls.append(data["text"])
            if len(calls) == 1:
                return self._ok()
            raise ConnectionError("telegram down")

        with mock.patch.object(m, "ask_gemini", return_value=self.gemini_reply), \
             mock.patch.object(m.requests, "post", side_effect=post_side) as post:
            m.send_deals_to_telegram(self.deal_map, self.now)
        self.assertEqual(post.call_count, 2)
        self.assertEqual(len(calls), 2)
        self.assertTrue(os.path.exists(self.hist))

    def test_dry_run_sends_nothing(self):
        with mock.patch.object(m, "DRY_RUN", True), \
             mock.patch.object(m, "ask_gemini", return_value=self.gemini_reply), \
             mock.patch.object(m.requests, "post") as post:
            m.send_deals_to_telegram(self.deal_map, self.now)
        post.assert_not_called()
        self.assertFalse(os.path.exists(self.hist))


if __name__ == "__main__":
    unittest.main(verbosity=2)
