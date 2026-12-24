import unittest

from wlm import style_vars_ko as V

DOC = """그러나 정부는 예산을 늘리고, 지원을 확대하였다. 이날 시장은 “올해는 꼭 해내겠다”라며 의지를 보였다.

또한 그는 예산이 부족하다고 밝혔다. 지난 5일 열린 회의에서 참석률은 30%였다. 필자는 그날을 기억한다."""


class Extract(unittest.TestCase):
    def test_alternation_sites(self):
        a = V.extract(DOC)["A"]
        self.assertEqual(a["A01"], {"그러나": 1})
        self.assertEqual(a["A03"], {"또한": 1})
        self.assertEqual(a["A05"], {"본딧말": 1})
        self.assertEqual(a["A17"], {"라며": 1})
        self.assertEqual(a["A16"], {"밝혔다": 1})
        self.assertEqual(a["A18"], {"간접": 1})
        self.assertEqual(a["A23"], {"필자": 1})
        self.assertEqual(a["A21"], {"%": 1})

    def test_quote_inside_not_measured(self):
        x = V.extract("그는 “그러나 우리는 해내겠다”라고 말했다. 다음 문장이다.")
        self.assertNotIn("A01", {k for k, v in x["A"].items() if v})  # 인용 안 '그러나'는 그 사람의 선택이 아니다
        self.assertEqual(x["A"]["A16"], {"말했다": 1})

    def test_allomorphs_merged(self):
        a = V.extract("예산을 늘리며 길을 닦으며 사람을 모으고 비가 와서 늦었다.")["A"]
        self.assertEqual(a["A11"], {"며": 2, "고": 1})
        self.assertEqual(V.norm_conn("아서"), "어서")


class Table(unittest.TestCase):
    def test_differs_and_unknown(self):
        genre = [V.extract("하지만 길은 멀다. 하지만 간다. 하지만 쉰다. 문장이 이어진다.")] * 5
        norm = V.build_norm(genre)
        items = [{"id": "A01", "name": "역접 접속부사 선택", "tier": "T2"}, {"id": "A02", "name": "인과 접속부사 선택", "tier": "T1"},
                 {"id": "A11", "name": "나열", "tier": "T4"}]
        mine = [V.extract("그러나 길은 멀다. 그러나 간다. 그러나 쉰다. 그러나 또 간다.")] * 3
        rows = {r["id"]: r for r in V.style_table(mine, norm, items)}
        self.assertEqual(rows["A01"]["status"], "다름")
        self.assertIn("그러나", rows["A01"]["text"])
        self.assertEqual(rows["A02"]["status"], "모름")  # 자리가 없다
        self.assertNotIn("A11", rows)  # 사람별 등급이 아닌 항목은 문체표에 넣지 않는다


if __name__ == "__main__":
    unittest.main()
