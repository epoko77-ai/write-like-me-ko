"""문장을 이을 때 겹친 이음말을 찾고 바꾸는 코드의 시험."""
import unittest

from wlm.join_ko import n_dup, swaps


class TestDup(unittest.TestCase):
    def test_count(self):
        for t, n in (("값은 싸며, 맛은 좋으며, 양은 많다.", 1), ("값은 싸며 맛은 좋으며 양은 많다.", 1), ("값은 싸고, 맛은 좋고, 양은 많고, 길은 가깝다.", 2),
                     ("값은 싸고, 맛은 좋으며, 양은 많다.", 0), ("값은 싸며, 맛은 좋다. 양은 많으며, 길은 가깝다.", 0),
                     ("하지만 값은 싸지만, 맛은 없다.", 0), ("그리고, 값은 싸고, 맛은 좋다.", 0), ("값을 보고 사고 싶다.", 0)):
            with self.subTest(t):
                self.assertEqual(n_dup(t), n)


class TestSwap(unittest.TestCase):
    def one(self, end, conn):
        s = swaps(f"사람이 {end} 그는", f"사람이 {conn} 그는")
        return s[0].split()[1] if s else None

    def test_myeo_to_go(self):
        for end, conn, want in (("하였다.", "하였으며,", "하였고,"), ("한다.", "하며,", "하고,"), ("만든다.", "만들며,", "만들고,"), ("먹는다.", "먹으며,", "먹고,"),
                                ("모은다.", "모으며,", "모으고,"), ("배운다.", "배우며,", "배우고,"), ("어렵다.", "어려우며,", "어렵고,"), ("돕는다.", "도우며,", "돕고,"),
                                ("학생이다.", "학생이며,", "학생이고,"), ("문제다.", "문제이며,", "문제이고,"), ("있습니다.", "있으며,", "있고,"), ("합니다.", "하며", "하고")):
            with self.subTest(conn):
                self.assertEqual(self.one(end, conn), want)

    def test_go_to_myeo(self):
        for end, conn, want in (("있다.", "있고,", "있으며,"), ("하였다.", "하였고,", "하였으며,"), ("했습니다.", "했고,", "했으며,"), ("학생입니다.", "학생이고,", "학생이며,"), ("문제다.", "문제이고,", "문제이며,"), ("크다.", "크고,", "크며,"), ("많다.", "많고,", "많으며,"), ("없다.", "없고,", "없으며,")):
            with self.subTest(conn):
                self.assertEqual(self.one(end, conn), want)

    def test_unsure_is_left(self):
        """불규칙 활용이라 꼴이 확실하지 않거나, 원래 문장 끝에서 줄기를 확인하지 못하면 내놓지 않는다."""
        for end, conn in (("짓는다.", "지으며,"), ("듣는다.", "들으며,"), ("어렵다.", "어렵고,"), ("듣는다.", "듣고,"), ("그렇다.", "그렇고,"), ("했다.", "가며,"), ("많다.", "많은데,")):
            with self.subTest(conn):
                self.assertIsNone(self.one(end, conn))

    def test_action_never_becomes_myeo(self):
        """움직임을 나타내는 말의 '-고'를 '-며'로 바꾸면 차례가 동시로 읽힌다."""
        for end, conn in (("입력한다.", "입력하고,"), ("본다.", "보고,"), ("만든다.", "만들고,"), ("먹는다.", "먹고,"), ("합니다.", "하고,"), ("먹습니다.", "먹고,")):
            with self.subTest(conn):
                self.assertIsNone(self.one(end, conn))

    def test_stem_comes_from_the_first_sentence(self):
        """뒤 문장의 끝말이나 명사에 기대어 틀린 말을 만들지 않는다."""
        self.assertEqual(swaps("선을 긋는다. 동료는 장비를 정리하며, 문을 잠근다.", "선을 그으며, 동료는 장비를 정리하며, 문을 잠근다."), [])
        self.assertEqual(swaps("안내를 듣는다. 보고 및 승인 순서를 살펴본다.", "안내를 듣고, 보고, 승인 순서를 살펴본다."), [])
        self.assertEqual(swaps("벽은 높으며 길이 좁다. 천장은 높다.", "벽은 높으며, 길이 좁으며, 천장은 높다."), ["벽은 높으며, 길이 좁고, 천장은 높다."])

    def test_only_the_joined_place(self):
        """원래 글에 있던 이음말은 건드리지 않는다."""
        self.assertEqual(swaps("비가 오며, 바람이 분다. 그는 간다.", "비가 오며, 바람이 불며, 그는 간다."), ["비가 오며, 바람이 불고, 그는 간다."])


if __name__ == "__main__":
    unittest.main()
