"""미확인 항목 추출기: 지어낸 문장으로 무엇을 세고 무엇을 세지 않는지 본다."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from wlm import style_vars3_ko as S  # noqa: E402


def c(text, it, grp=None):
    d = S.extract3(text)[it]
    return {k: dict(v[0]) for k, v in d.items() if v[0]} if grp is None else dict(d[grp][0])


class TestExtract3(unittest.TestCase):
    def test_topic_and_subject(self):
        for w in ("정부는", "사람들은", "나는", "것은", "이유는", "마을은"):
            self.assertTrue(S.topic(w), w)
        for w in ("하는", "있는", "많은", "에서는", "또는", "혹은", "높이는", "나타나는", "학교에는", "때는", "받는"):
            self.assertFalse(S.topic(w), w)
        for w in ("사람들이", "정부가", "문제가", "시장이", "변화가", "투표가"):
            self.assertTrue(S.subject(w), w)
        for w in ("없이", "같이", "국가", "전문가", "아이", "것인가", "나아가", "끊임없이"):
            self.assertFalse(S.subject(w), w)

    def test_choices(self):
        self.assertEqual(c("그는 약속을 했다. 나는 다시 약속했다. 우리는 매일 운동한다.", "G1-02", "목적격"), {"~을 하다": 1, "~하다": 2})
        self.assertEqual(c("친구에게 말했다. 동생한테 물었다. 선생님께 드렸다. 함께 갔다.", "G1-03", "대상"), {"에게": 1, "한테": 1, "께": 1})
        self.assertEqual(c("너만 남았다. 하지만 비가 왔다. 그것뿐이다. 너밖에 없다.", "G1-06", "한정"), {"만": 1, "뿐": 1, "밖에": 1})
        self.assertEqual(c("밥을 안 먹었다. 잠을 자지 않았다. 그는 못 왔다. 가지 못했다.", "G3-01", "부정"), {"안·못": 2, "-지 않다·못하다": 2})
        self.assertEqual(c("값이 증가했다. 값이 늘었다. 마치 꿈 같았다.", "L1-04", "어휘"), {"한자어+하다": 1, "단일 용언": 1})
        self.assertEqual(c("계획이 발표됐다. 정부가 계획을 발표했다. 길이 넓어졌다.", "G3-05"), {"되다/하다": {"되다": 1, "하다": 1}, "-어지다": {"-어지다": 1}})
        self.assertEqual(c("그래야 한다. 고칠 필요가 있다. 오기를 바란다.", "T2-03", "당위"), {"-야 한다": 1, "-ㄹ 필요가 있다": 1, "-기 바란다": 1})

    def test_not_counted(self):
        t = "그대로 두었다. 세계시장은 넓다. 사실상 끝났다. 출하 시기를 늦췄다. 안녕하세요."
        self.assertEqual(c(t, "T1-04"), {})
        self.assertEqual(c(t, "T1-02"), {})
        self.assertEqual(c(t, "D1-08"), {})
        self.assertEqual(c("추세는 계속될 전망이다. 옳다는 지적이다.", "Q1-02", "도입"), {"명사형": 1})

    def test_dependent_nouns_need_a_boundary(self):
        """'물건이다'는 '건이다'가 아니고 '방법이다'는 '법이다'가 아니다."""
        for s in ("이것은 내 물건이다.", "그 말이 근거다.", "내일은 선거다.", "여기가 가게다.", "좋은 방법이다.", "그는 내 남편이다.", "이곳은 센터이다."):
            x = S.extract3(s)
            self.assertFalse(x["G3-03"]["것이다"][0], s)
            self.assertFalse(x["G3-06"]["맺음"][0], s)
        for s in ("그런 거다.", "먹는거다.", "그래서 웃은 것이다."):
            self.assertTrue(S.extract3(s)["G3-03"]["것이다"][0], s)
        for s in ("조용한 편이다.", "늘 그런 법이다.", "이긴 셈이다."):
            self.assertTrue(S.extract3(s)["G3-06"]["맺음"][0], s)
        self.assertEqual(c("여러 분야 하는 일이 다르다.", "T2-03"), {})

    def test_rates_have_denominator(self):
        x = S.extract3("비가 왔다. 집에 갔다(늦게). 그것이 전부인 것이다!")
        self.assertEqual(x["P4-01"]["괄호"], ({"괄호": 1}, 3))
        self.assertEqual(x["G3-03"]["것이다"], ({"것이다": 1}, 3))
        self.assertEqual(x["P4-02"]["느낌표"], ({"느낌표": 1}, 3))
        self.assertEqual(x["S1-01"]["표지 없음"], ({"없음": 1}, 3))

    def test_quote_place_and_mask(self):
        t = "“비가 온다”고 그가 말했다. 그는 “안 가겠다”고 했다."
        self.assertEqual(c(t, "Q2-03", "자리"), {"맨 앞": 1, "뒤": 1})
        self.assertEqual(c(t, "G3-01"), {})  # 인용 안쪽은 세지 않는다

    def test_every_item_is_unverified_and_known(self):
        import json
        ids = {i["id"] for i in json.loads((ROOT / "taxonomy" / "style-v2.json").read_text(encoding="utf-8"))["items"]}
        self.assertTrue(set(S.META) <= ids)
        self.assertEqual(set(S.extract3("비가 왔다.")), set(S.META))
        self.assertEqual(len(S.META), 45)


if __name__ == "__main__":
    unittest.main()
