"""ko-detect-0.1 검출기 시험(택소노미 v0.2 새 항목). 정밀도 자체는 T1a(UD Kaist)에서 잰다."""
import unittest

from wlm import detect_ko as D


class DetectTest(unittest.TestCase):
    def test_connectives(self):
        self.assertEqual(D.connectives("그는 밥을 먹고 학교에 갔다."), [(2, "나열", "고")])
        self.assertEqual(D.connectives("보고 자료를 냈다."), [])  # 체언 '보고'
        self.assertEqual(D.connectives("준비하기 위해 노력했다."), [(1, "목적", "기 위해")])
        self.assertEqual(D.connectives("이를 위해서는 준비가 필요하다."), [])  # 조사처럼 굳은 구성
        self.assertEqual(D.connectives("비가 오면서도 그는 걸었다."), [(1, "나열", "면서")])
        self.assertEqual(D.connectives("먹고 있다."), [])  # 보조적 연결어미
        self.assertEqual(D.connectives("좋다고 말했다."), [])  # 인용은 M-12

    def test_comma_slots(self):
        self.assertEqual(D.comma_slots("그러나, 우리는 갔다."), [(0, "접속부사", True), (1, "주제어", False)])
        self.assertEqual(D.comma_slots("비가 와서, 길이 막혔다."), [(1, "연결어미", True)])

    def test_noun_phrase(self):
        self.assertEqual(D.noun_phrase_marks("정부의 새로운 정책을 본다."), [(0, "의"), (1, "관형")])
        self.assertEqual(D.noun_phrase_marks("회의 결과를 본다."), [])  # 체언 '회의'

    def test_bound(self):
        self.assertEqual(D.bound_constructions("나는 할 수 있다."), [(2, "수", False)])
        self.assertEqual(D.bound_constructions("나는 할수 있다."), [(1, "수", True)])
        self.assertEqual(D.bound_constructions("선수 있다."), [])
        self.assertEqual(D.bound_constructions("그것이 문제다."), [])

    def test_hedge_quote_conj(self):
        self.assertEqual(D.hedge_final("그는 내일 갈 것이다."), "ㄹ 것이다")
        self.assertEqual(D.hedge_final("오를 것으로 보인다."), "것으로 보인다")
        self.assertIsNone(D.hedge_final("이것은 사실이다."))
        self.assertEqual(D.quote_markers("그는 좋다고 말했다."), [(2, "말했다")])
        self.assertEqual(D.quote_markers("좋다고 할 수 있다."), [])
        self.assertEqual(D.conj_adverb("다만 예외가 있다."), (0, "역접", "다만"))
        self.assertIsNone(D.conj_adverb("또 왔다."))  # 뜻이 갈려 뺀 꼴


if __name__ == "__main__":
    unittest.main()
