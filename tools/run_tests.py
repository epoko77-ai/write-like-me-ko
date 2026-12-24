"""전체 시험을 나눠 동시에 돌린다. 고르는 시험은 `python3 -m unittest discover -s tests`와 같다.

    python3 tools/run_tests.py [-j 6]

클래스마다 따로 띄우고, 느린 클래스(SLOW)는 시험 하나씩 나눈다. 찾은 수와 돌린 수가 다르면 실패로 본다.
준비 단계에서 통째로 건너뛴 묶음(실험 코드나 로컬 자료가 없는 설치본)은 실패가 아니라 "건너뜀"으로 센다.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SLOW = {"tests.test_main_trial_stats.TestExactTests", "tests.test_restyle_v1_ko.TestSameAs19"}


def ids(suite) -> list[str]:
    return [i for t in suite for i in (ids(t) if isinstance(t, unittest.TestSuite) else [t.id()])]


def run(job: tuple[str, int]) -> tuple[str, int, bool, float, str, int]:
    t0 = time.time()
    r = subprocess.run([sys.executable, "-m", "unittest", job[0]], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    m = re.search(r"^Ran (\d+) test", r.stderr, re.M)
    n = int(m[1]) if m else 0
    skip = job[1] if n == 0 and r.returncode == 0 and re.search(r"^OK \(skipped=\d+\)", r.stderr, re.M) else 0
    return job[0], n, r.returncode == 0 and n + skip == job[1], time.time() - t0, r.stderr, skip


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("-j", type=int, default=6)
    j = ap.parse_args().j
    sys.path.insert(0, str(ROOT))
    found = ids(unittest.TestLoader().discover(str(ROOT / "tests"), top_level_dir=str(ROOT)))
    jobs: dict[str, int] = {}
    for i in found:
        cls = i.rsplit(".", 1)[0]
        key = i if cls in SLOW else cls
        jobs[key] = jobs.get(key, 0) + 1
    order = sorted(jobs.items(), key=lambda x: not any(x[0].startswith(s) for s in SLOW))  # 느린 것부터
    with ThreadPoolExecutor(j) as ex:
        R = list(ex.map(run, order))
    bad = [r for r in R if not r[2]]
    for r in bad:
        print(f"── 실패 {r[0]}\n{r[4][-3000:]}")
    slow = ", ".join(f"{r[0].split('.', 2)[-1]} {r[3]:.1f}초" for r in sorted(R, key=lambda r: -r[3])[:3])
    n, skip = sum(r[1] for r in R), sum(r[5] for r in R)
    print(f"{sys.version.split()[0]}: 찾은 시험 {len(found)}, 돌린 시험 {n}, 통째로 건너뜀 {skip}, 실패 묶음 {len(bad)} · 오래 걸린 것 {slow}")
    return 1 if bad or n + skip != len(found) else 0


if __name__ == "__main__":
    sys.exit(main())
