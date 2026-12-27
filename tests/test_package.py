"""설치 구성(.claude-plugin)과 예시 글이 스킬과 어긋나지 않는지 본다. 세 호스트가 같은 구성으로 설치한다."""
import json
import re
import unittest
from pathlib import Path

from wlm.restyle_v1_ko import VERSION

ROOT = Path(__file__).resolve().parents[1]


class Package(unittest.TestCase):
    def setUp(self):
        self.p, self.m = (json.loads((ROOT / ".claude-plugin" / f"{k}.json").read_text(encoding="utf-8")) for k in ("plugin", "marketplace"))

    def test_version_follows_the_code(self):
        v = VERSION.split()[-1]
        self.assertEqual((self.p["version"], self.m["plugins"][0]["version"]), (v, v))

    def test_names_agree(self):
        head = (ROOT / "skill" / "SKILL.md").read_text(encoding="utf-8")
        name = re.search(r"^name: (\S+)$", head, re.M)[1]
        self.assertEqual({name}, {self.p["name"], self.m["name"], self.m["plugins"][0]["name"]})
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for c in (f"/plugin install {name}@{name}\n", f"codex plugin add {name}@{name}\n", f"agy plugin install ~/{name}\n"):
            self.assertIn(c, readme)

    def test_whole_repository_is_the_plugin(self):
        # skill 폴더만 옮기면 진입점이 wlm 패키지를 찾지 못한다
        self.assertEqual(self.m["plugins"][0]["source"], "./")
        for s in self.p["skills"]:
            self.assertTrue((ROOT / s / "SKILL.md").is_file())
            self.assertTrue(((ROOT / s).parent / "wlm" / "restyle_v1_ko.py").is_file())

    def test_example_posts_are_long_enough(self):
        for i in (1, 2, 3):
            t = (ROOT / "examples" / f"post{i}.md").read_text(encoding="utf-8")
            self.assertGreaterEqual(len(re.sub(r"\s", "", t)), 500, f"post{i}")


if __name__ == "__main__":
    unittest.main()
