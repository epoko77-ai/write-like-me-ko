"""카운터 명세 ko-0.3.0 회귀 테스트. 정의를 바꾸면 COUNTER_SPEC과 함께 고친다."""
import unittest

from wlm.ingest import blocks, mask_citations, mask_quotes, normalize
from wlm.measure_ko import ANTITHESIS_RE, COUNTER_SPEC, ending_class, measure_doc, split_sentences


class QuoteMaskTest(unittest.TestCase):
    def test_inner_masked_frame_kept(self):
        s, n = mask_quotes("그는 “이번 제도는 꼭 필요하다”라고 말했다. 이른바 ‘골든타임’이다. 그가 \"좋다\"고 했다.")
        self.assertEqual(n, 2)
        self.assertEqual(s, "그는 “⟦Q⟧”라고 말했다. 이른바 ‘골든타임’이다. 그가 \"⟦Q⟧\"고 했다.")


class SplitTest(unittest.TestCase):
    def test_closing_quote_boundary(self):
        # im-not-ai metrics.py 분리기는 닫는 따옴표 뒤에서 끊지 못한다
        s = split_sentences('그는 말했다. "이건 기회다." 다음 문장이다!')
        self.assertEqual(s, ["그는 말했다.", '"이건 기회다."', "다음 문장이다!"])

    def test_decimal_and_abbrev(self):
        self.assertEqual(split_sentences("3.14는 숫자다. U.S. 정부는 움직였다."),
                         ["3.14는 숫자다.", "U.S. 정부는 움직였다."])


class EndingTest(unittest.TestCase):
    def test_classes(self):
        cases = {
            "그는 말했다.": ("plain", "past"),
            "변화는 시작된다.": ("plain", "present_nda"),
            "다음 문장이다.": ("plain", "copula"),
            "결국 사람의 문제인 것이다.": ("plain", "geosida"),
            "정말 그럴까?": ("plain", "question"),
            "감사합니다.": ("hamnida", "decl"),
            "그렇죠.": ("haeyo", "decl"),
            "검토 필요함": ("nominal", "nominal"),
        }
        for s, want in cases.items():
            self.assertEqual(ending_class(s), want, s)


class AntithesisTest(unittest.TestCase):
    def test_counter(self):
        n = lambda s: len(ANTITHESIS_RE.findall(s + " "))
        self.assertEqual(n("속도가 아니라 방향이다."), 1)
        self.assertEqual(n("해법이기보다 타협이다."), 1)
        self.assertEqual(n("선택이 아닌 필수다."), 1)
        self.assertEqual(n("국경을 넘어 이동했다."), 0)   # im-not-ai 기준선 정규식은 1로 센다
        self.assertEqual(n("뿐만 아니라 많다."), 0)       # 첨가는 대구가 아니다


class ReviewRegressionTest(unittest.TestCase):
    """Astra 검토(2026-11-25)가 찾은 반례."""

    def test_aninda_is_plain(self):
        self.assertEqual(ending_class("사실은 아니다.")[0], "plain")
        self.assertEqual(ending_class("학교에 다니다.")[0], "plain")
        self.assertEqual(ending_class("검토했습니다.")[0], "hamnida")

    def test_inability_is_not_hedge(self):
        m = measure_doc(blocks(normalize("이 기기는 수영할 수 없다. 둘째 문장이다. 셋째 문장이다.")))
        self.assertEqual(m["M.hedge_per_sent"], 0)
        m = measure_doc(blocks(normalize("이 기기는 고장 날 수 있다. 둘째 문장이다. 셋째 문장이다.")))
        self.assertGreater(m["M.hedge_per_sent"], 0)

    def test_antithesis_latin_head(self):
        n = lambda t: len(ANTITHESIS_RE.findall(t))
        self.assertEqual(n("AI가 아니라 제도가 문제다."), 1)

    def test_bullet_only_doc(self):
        m = measure_doc(blocks(normalize("□ 검토 완료\n○ 예산 증액")))
        self.assertEqual(m["n_sentences"], 0)
        self.assertEqual(m["bullet_block_ratio"], 1.0)


class IngestTest(unittest.TestCase):
    def test_blocks_and_bullets(self):
        b = blocks(normalize("# 제목\n\n본문 문단이다.\n\n□ 추진배경\n○ 세부 항목\n  이어지는 줄\n\n| a | b |"))
        self.assertEqual([x.kind for x in b], ["heading", "prose", "bullet", "bullet", "table"])
        self.assertEqual(b[3].text, "세부 항목 이어지는 줄")

    def test_inferred_heading(self):
        # 신문 웹 본문의 무표지 소제목은 산문 통계에서 뺀다 (파일럿 34편 중 다수)
        body = "이 문단은 충분히 긴 본문 문단이며 마침표로 끝난다. " * 3
        doc = f"Jev는 무엇인가\n\n{body}\n\n공짜 추천은 없다\n\n{body}\n\n누가 이 비용을 내는가?\n\n{body}"
        kinds = [x.kind for x in blocks(normalize(doc))]
        self.assertEqual(kinds, ["heading_inferred", "prose", "heading_inferred", "prose", "prose", "prose"])
        # 마침표를 습관적으로 빼는 글이면 짧은 줄도 산문으로 남긴다
        loose = "오늘은 비가 왔다\n\n" + "\n\n".join(["그래서 하루 종일 집에 있으면서 밀린 책을 읽고 차를 마시고 음악을 들었고 저녁에는 친구와 통화를 오래 했다 그리고 일찍 잤다"] * 3)
        self.assertTrue(all(x.kind == "prose" for x in blocks(normalize(loose))))

    def test_citation_mask(self):
        t, n = mask_citations("선행연구(홍길동, 2019)와 [3]은 인공지능(AI)을 다뤘다.")
        self.assertEqual(n, 2)
        self.assertIn("(AI)", t)

    def test_spec_version(self):
        self.assertEqual(COUNTER_SPEC, "ko-0.3.0")


if __name__ == "__main__":
    unittest.main()
