"""단정하지 않는 절(조건·양보 가정·선택·목적·'-ㄹ 때')을 세고, 고쳐 쓰면서 단정으로 바뀐 곳을 찾는다. LLM 0콜.

"비가 오면 미룬다"가 "비가 온다. 그러면 미룬다"가 되면 조건이 사실 단정으로 바뀐다.
- `n_unasserted`: 문장 나누기·잇기 편집을 받을지 볼 때 쓴다(스킬 v1.6).
- `lost_conditions`: 초안과 고친 글을 견줘 이런 자리를 짚는다(스킬 v1.7). 말이 다르게 풀린 곳("-면" → "-ㄹ 경우")은 짚지 않는다.
"""
from __future__ import annotations

import re

from .measure_ko import split_sentences

_LINK = re.compile(r"(?:그렇게|이렇게)\s*(?:되|하)면|그렇지\s*않으면|(?:그러|이러|저러|그렇다|이렇다|아니|어쩌|왜냐하|그러려)면")
_TAIL = r"(?=[\s,.?!’”'\")]|$)"
_END = re.compile(r"(?:면|거든|더라도|든지|든가|거나|려고|도록|고자|수록)" + _TAIL)
_WHEN = re.compile(r"([가-힣]?)([가-힣])\s때(?:는|엔|에는|마다|까지|도)?(?=[\s,.?!]|$)")
_EDGE = "‘’“”'\"()[]「」『』《》〈〉,.?!…·"


def _parts(c: str) -> tuple[int, int, int]:
    n = ord(c) - 0xAC00
    return n // 588, n % 588 // 28, n % 28


def _hangul(c: str) -> bool:
    return "가" <= c <= "힣"


def _whens(t: str):
    """'-ㄹ 때' 자리. '-았을 때'처럼 지난 일을 말하는 것은 뺀다."""
    return [m for m in _WHEN.finditer(t) if _parts(m[2])[2] == 8 and not (m[2] == "을" and m[1] and _parts(m[1])[2] == 20)]


def n_unasserted(t: str) -> int:
    t = _LINK.sub(" ", t)
    return len(_END.findall(t)) + len(_whens(t))


# ───────────── 초안 → 고친 글에서 단정으로 바뀐 조건 ─────────────

# 이름씨 '-면'. 통째로 같을 때만 뺀다('라면'·'지면'으로 끝나는 말을 빼면 "모자라면"·"떨어지면"을 놓친다)
_NOUN = re.compile(r"(?:화|장|반|표|측|단|외|정|전|수|평|양|방|국|냉|직|노|곡|벽|당|액|바닥)면")
_ENDING = re.compile(r"(?:으면|면|거든|더라도|든지|든가|거나)$")


def _stem(w: str) -> str | None:
    """조건 어절 → 풀이말 줄기. '받으면' → '받', '모자라면' → '모자라', '온다면' → '온다'. 조건 어절이 아니면 None."""
    if _LINK.fullmatch(w) or not _ENDING.search(w):
        return None
    s = _ENDING.sub("", w)
    return s or None


# 과거형에서 줄기 끝 모음이 합쳐지는 꼴: 오 → 왔, 주 → 줬, 하 → 했, 마시 → 마셨, 되 → 됐
_PAST_VOWEL = {8: 9, 13: 14, 0: 1, 20: 6, 11: 10}


def _same(stem: str, w: str) -> bool:
    """문장을 끝낸 어절 w가 같은 풀이말인가. 받침이나 모음이 바뀌는 꼴을 함께 본다
    (오면 → 온다·왔다, 만들면 → 만든다, 어려우면 → 어렵다, 들으면 → 듣는다)."""
    if len(w) <= 1 or not all(map(_hangul, stem + w)):
        return False
    if len(stem) > 1 and stem[-1] == "우" and _parts(stem[-2])[2] == 0:  # ㅂ 불규칙: 어려우 → 어렵
        return w.startswith(stem[:-2] + chr(ord(stem[-2]) + 17)) and len(w) > len(stem) - 1
    n = len(stem)
    if len(w) <= n or w[: n - 1] != stem[:-1]:
        return False
    (ac, av, af), (bc, bv, bf) = _parts(stem[-1]), _parts(w[n - 1])
    if ac != bc:
        return False
    if av == bv:
        return af == bf or af == 0 or (af == 8 and bf in (0, 4, 7, 17))  # 알 → 안다·압니다, 들(으면) → 듣는다
    return af == 0 and bf == 20 and _PAST_VOWEL.get(av) == bv


_ASSERT = re.compile(r"(?:다|요|죠)$")


def _final(s: str) -> str | None:
    """단정으로 끝난 문장의 마지막 어절. 물음이거나 '다·요·죠'로 끝나지 않으면 None."""
    ws = _words(s)
    return ws[-1] if ws and _ASSERT.search(ws[-1]) and "?" not in s[-3:] else None


def _conds(ws: list[str]) -> list[tuple[int, str, str]]:
    """어절 목록 → [(자리, 보여 줄 말, 풀이말 줄기)]. '-면' 꼴, '-다 보면' 꼴, '-ㄹ 때' 꼴을 본다."""
    out = []
    for k, w in enumerate(ws):
        prev = ws[k - 1] if k else ""
        if re.fullmatch(r"보면|보면은", w) and len(prev) > 1 and prev.endswith("다"):
            out.append((k - 1, f"{prev} {w}", prev[:-1]))  # 따라가다 보면 → 따라가
        elif re.fullmatch(r"때(?:는|엔|에는|마다|까지|도)?", w) and prev and _hangul(prev[-1]) and _parts(prev[-1])[2] == 8:
            if prev.endswith("을") and len(prev) > 1:
                if _hangul(prev[-2]) and _parts(prev[-2])[2] != 20:  # '-았을 때'는 지난 일이다
                    out.append((k - 1, f"{prev} {w}", prev[:-1]))  # 받을 때 → 받
            else:
                out.append((k - 1, f"{prev} {w}", prev[:-1] + chr(ord(prev[-1]) - 8)))  # 이어갈 때 → 이어가
        elif (st := _stem(w)) and not _NOUN.fullmatch(w):
            out.append((k, w, st))
    return out


def _words(s: str) -> list[str]:
    return [x for x in (w.strip(_EDGE) for w in s.split()) if x]


def _sents(t: str) -> list[str]:
    return [s.strip() for ln in t.split("\n") if ln.strip() for s in split_sentences(ln) if s.strip()]


def _grams(s: str) -> set:
    s = re.sub(r"[^가-힣A-Za-z0-9]", "", s)
    return {s[i:i + 2] for i in range(len(s) - 1)}


def lost_conditions(draft: str, styled: str) -> list[dict]:
    """초안의 조건 풀이말이 고친 글에서 문장을 단정으로 끝내는 말이 된 곳. 반환: [{"초안": 문장, "고친 글": 문장, "말": 조건 어절}].

    근거(stats/cond-loss.json, 호출 0): AI가 고친 글 216편에서 2곳을 짚었고 둘 다 맞았다. 답을 아는 자리(1-23에서 잘못 나눈 7곳)는 모두 짚는다."""
    D, S = _sents(draft), _sents(styled)
    G = [_grams(s) for s in S]
    out = []
    for i, d in enumerate(D):
        ws = _words(d)
        conds = _conds(ws)
        if not conds:
            continue
        g = _grams(d)
        around = [j for j in range(len(S)) if G[j] and abs(j / len(S) - i / len(D)) <= 0.25]
        near = [j for j in around if len(G[j] & g) / len(G[j]) >= 0.4]
        for k, w, st in conds:
            if _same(st, _final(d) or "") or any(w in " ".join(_words(S[j])) for j in near):
                continue  # 초안에서도 문장을 끝내거나, 조건 말이 그대로 남았다
            for j in around:
                sw, last = _words(S[j]), _final(S[j])
                if last is None or not _same(st, last):
                    continue
                rest = _grams(" ".join(sw[:-1]))  # 풀이말은 꼴이 바뀌므로 빼고 닮음을 잰다(짧은 문장에서 놓치지 않게)
                if rest and len(rest & g) / len(rest) < 0.4 or not rest and len(st) < 3:
                    continue
                if len(st) == 1 and (k == 0 or len(sw) < 2 or not (_grams(ws[k - 1]) & _grams(sw[-2]) or ws[k - 1] == sw[-2])):
                    continue  # 한 글자 줄기('오', '보', '하')는 앞말까지 같아야 한다
                out.append({"초안": d, "고친 글": S[j], "말": w})
                break
    return out
