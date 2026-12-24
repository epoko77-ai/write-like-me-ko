import unittest

from wlm import style_vars2_ko as N

DOC = """주말엔 늘 바빴다. 하는 건 많지만 쉬는 게 낫다. 그는 가지 않았다. 친구를 도와 주었다. 동생을 도와줬다.
국민을 위해 일했다. 국민을 위하여 일했다. 비가 올 것 같다. 이게 과연 옳을까. 그게 맞을까? 정말 좋았다.
친구랑 함께 갔다. 꿈 같은 하루였다. 꿈같은 하루였다. 식사를 마친 후 떠났다."""


class Extract2(unittest.TestCase):
    def test_sites(self):
        a = N.extract2(DOC)
        self.assertEqual(a["A28"], {"준말": 1, "본딧말": 1})
        self.assertEqual(a["A27"], {"띄움": 1, "붙임": 1})
        self.assertEqual(a["A30"], {"마침표": 1, "물음표": 1})
        self.assertEqual(a["A33"], {"띄움": 1, "붙임": 1})
        self.assertEqual(a["A32"], {"랑·이랑": 1})
        self.assertEqual(a["A34"], {"후": 1})
        self.assertEqual(a["A25"]["준말"], 3)

    def test_quote_inside_ignored(self):
        a = N.extract2("그는 “국민을 위하여 일하겠다”라고 말했다. 다음 문장이다.")
        self.assertFalse(a["A28"])  # 인용 안의 말은 그 사람의 선택이 아니다

    def test_extract_all_merges(self):
        x = N.extract_all("그러나 국민을 위하여 일했다. 다음 문장이다.")
        self.assertEqual(x["A"]["A01"], {"그러나": 1})
        self.assertEqual(x["A"]["A28"], {"본딧말": 1})


if __name__ == "__main__":
    unittest.main()
