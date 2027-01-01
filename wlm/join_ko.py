"""문장을 이으면서 같은 이음말이 잇달아 겹친 곳("~이며, ~이며,")을 세고, 이은 자리의 이음말을 바꾼다. LLM 0콜.

- `n_dup`: 한 문장 안에서 바로 앞 이음말과 같은 이음말이 또 나온 횟수.
- `swaps`: 이은 자리의 "-며"를 "-고"로, "-고"를 "-며"로 바꾼 말.
  - "-고"는 따로 떨어진 두 문장을 차례대로 늘어놓는 말이라 어느 끝말에나 쓴다.
  - "-며"는 움직임을 나타내는 말에 붙으면 "하면서"로 읽힌다("입력하고, 누르고" → "입력하며, 누르고"). 그래서 지난 일이나 상태를 말하는 끝("하였다", "작다", "있다", "이다")에만 쓴다.
  - 줄기를 앞 문장의 끝말("어렵다.", "만든다.")에서 확인한 것만 내놓는다. 불규칙 활용이라 꼴이 확실하지 않으면 내놓지 않는다.
"""
from __future__ import annotations

import difflib
import re

from .cond_ko import _sents

_CONN = (("며", r"며,?$"), ("고", r"고,$"), ("나", r"나,$"), ("지만", r"지만,?$"), ("는데", r"[은는인한던]데,$"), ("므로", r"므로,?$"))
CONN = tuple((k, re.compile(p)) for k, p in _CONN)
NOT_CONN = {"그리고", "하지만", "그렇지만", "그러나", "그러므로", "하나", "누구나", "언제나", "어디나"}  # 이음말로 끝나지만 앞 절을 잇지 않는 낱말
_N, _D, _L, _B, _S, _SS, _H = 4, 7, 8, 17, 19, 20, 27  # 받침 번호: ㄴ ㄷ ㄹ ㅂ ㅅ ㅆ ㅎ


def _conn(w: str) -> str | None:
    return None if w.rstrip(",") in NOT_CONN else next((k for k, p in CONN if p.search(w)), None)


def n_dup(t: str) -> int:
    n = 0
    for s in _sents(t):
        m = [k for k in map(_conn, s.split()) if k]
        n += sum(a == b for a, b in zip(m, m[1:]))
    return n


def _jong(c: str) -> int:
    return (ord(c) - 0xAC00) % 28 if "가" <= c <= "힣" else -1


def _with(s: str, j: int) -> str:
    """끝 글자의 받침을 j로 바꾼 말."""
    return s[:-1] + chr(ord(s[-1]) - _jong(s[-1]) + j)


def _ends_of(stem: str) -> tuple[list[str], list[str]]:
    """이 줄기로 끝난 문장의 끝말. (상태나 지난 일: "작다", 움직임이거나 가릴 수 없는 것: "한다"·"합니다")"""
    if not stem or _jong(stem[-1]) < 0:
        return [], []
    state, act = [stem + "다"], [stem + "는다"]
    if stem[-1] == "이" and len(stem) > 1:  # "문제이며" ← "문제다"
        state += [stem[:-1] + "다", stem[:-1] + "입니다"]
    (state if _jong(stem[-1]) == _SS or stem[-1] == "없" else act).append(stem + "습니다")
    if _jong(stem[-1]) in (0, _L):
        act += [_with(stem, _N) + "다", _with(stem, _B) + "니다"]
    return state, act


def _other(w: str, end: str) -> str | None:
    """이음말 하나를 짝으로 바꾼 말("하며," → "하고,"). end는 이 이음말이 대신한 문장 끝말("한다"). 줄기를 확인하지 못하면 None."""
    core = w.rstrip(",")
    tail, stem = w[len(core):], core[:-1]
    if not stem or _jong(stem[-1]) < 0:
        return None
    if core[-1] == "며":
        cand = [stem]
        if stem[-1] == "으" and len(stem) > 1:
            cand.append(stem[:-1])  # 있으며 → 있
        if stem[-1] == "우" and len(stem) > 1 and _jong(stem[-2]) == 0:
            cand.append(_with(stem[:-1], _B))  # 어려우며 → 어렵
        return next((c + "고" + tail for c in cand if end in sum(_ends_of(c), [])), None)
    if core[-1] == "고" and end in _ends_of(stem)[0] and _jong(stem[-1]) not in (_D, _B, _S, _H):
        return stem + ("며" if _jong(stem[-1]) in (0, _L) else "으며") + tail
    return None


def swaps(ph: str, rep: str) -> list[str]:
    """ph(이어지는 두 문장)를 rep(이은 한 문장)로 바꾸는 편집에서, 없어진 문장 끝 자리의 이음말 하나를 짝으로 바꾼 말들."""
    a, b = list(re.finditer(r"\S+", ph)), list(re.finditer(r"\S+", rep))
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, [m[0] for m in a], [m[0] for m in b], autojunk=False).get_opcodes():
        for i, j in zip(range(i1, i2), range(j1, j2)) if tag == "replace" else ():
            end, w = re.fullmatch(r"(\S*[가-힣])[.]", a[i][0]), b[j]
            if end and _conn(w[0]) in ("며", "고"):
                o = _other(w[0], end[1])
                if o:
                    out.append(rep[:w.start()] + o + rep[w.end():])
    return out
