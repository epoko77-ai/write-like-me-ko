"""뜻 지킴 검사(결정적, LLM 0콜) — 초안과 고친 글을 문장 묶음으로 맞대고, 뜻을 바꾸는 표지가 달라진 곳을 찾는다.

LLM이 문체를 고치는 동안 뜻이 바뀌는 일을 코드가 잡는다(확률론 생성 + 결정론 검증).
4차 판정에서 중대 오류의 다수는 전언('끝났다'→'끝났다고 한다'), 양태('만났다'→'만날 수 있는 자리였다'), 범위였다.

맞대기: 문장마다 글자 두 개 묶음(바이그램) 겹침으로 가장 닮은 짝을 잇고, 이어진 덩어리(연결 성분)를 한 묶음으로 본다.
문장을 나누거나 합쳐도 묶음 단위로 세므로 개수 비교가 성립한다.

강한 표지(묶음마다 개수가 같아야 함): 전언, 가능, 의무, 추측, 부정, 미래·의지, 물음
문서 단위(전체 다중집합이 같아야 함): 숫자, 직접 인용 내용, 로마자 낱말
"""
from __future__ import annotations

import re
from collections import Counter

from . import surface_ko as SK

HARD = {
    "전언": re.compile(r"(?:다|라|냐|자|까|요)\s?고\s?(?:한다|했다|합니다|했습니다|하더라|해요|하네)|(?:단다|란다|다더라|라더라)(?=[.!?…\s]|$)"),
    "가능": re.compile(r"수\s?(?:있|없)"),
    "의무": re.compile(r"야\s?(?:한|합|했|할|겠|만)"),
    "추측": re.compile(r"것\s?같|듯하|듯싶|지도\s?모르"),
    "부정": re.compile(r"않|못|없|(?<!뿐만 )(?<!뿐 )아니|(?<![가-힣])안\s"),
    "미래·의지": re.compile(r"겠|예정|계획"),  # '-ㄹ 것이다'는 _future()가 더한다
}
_GEOT = re.compile(r"([가-힣])\s?것(?:이다|입니다|이며|이고|으로|이라)")


def _future(t: str) -> int:
    """'-ㄹ 것이다' 꼴: '것' 앞 글자가 ㄹ받침이면 센다(열릴·갈·할 것이다)."""
    return sum(1 for m in _GEOT.finditer(t) if (ord(m.group(1)) - 0xAC00) % 28 == 8)
_NUM = re.compile(r"\d[\d,.]*")
_QUOTE = re.compile(r"[“\"]([^”\"]{2,})[”\"]")
_LATIN = re.compile(r"[A-Za-z][A-Za-z0-9.&-]+")
SIM_MIN = 0.15  # 이보다 덜 닮으면 짝이 없는 것으로 본다


def sentences(t: str) -> list[str]:
    return [s for p in SK.paragraphs(t) for s in p]


def _bg(s: str) -> set[str]:
    s = re.sub(r"[^가-힣A-Za-z0-9]", "", s.replace("하였", "했").replace("되었", "됐"))
    return {s[i:i + 2] for i in range(len(s) - 1)}


def _sim(a: set, b: set) -> float:
    return 2 * len(a & b) / (len(a) + len(b)) if a and b else 0.0


def align(D: list[str], O: list[str]) -> list[tuple[list[int], list[int]]]:
    """연결 성분 묶음 [(초안 문장 번호들, 고친 글 문장 번호들)]."""
    bd, bo = [_bg(s) for s in D], [_bg(s) for s in O]
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        parent[find(a)] = find(b)

    for i in range(len(D)):
        find(("d", i))
    for j in range(len(O)):
        find(("o", j))
    for j, b in enumerate(bo):
        sc = [(_sim(a, b), i) for i, a in enumerate(bd)]
        if sc and max(sc)[0] >= SIM_MIN:
            union(("o", j), ("d", max(sc)[1]))
    for i, a in enumerate(bd):
        sc = [(_sim(a, b), j) for j, b in enumerate(bo)]
        if sc and max(sc)[0] >= SIM_MIN:
            union(("d", i), ("o", max(sc)[1]))
    groups: dict = {}
    for x in list(parent):
        groups.setdefault(find(x), []).append(x)
    out = []
    for g in groups.values():
        out.append((sorted(i for k, i in g if k == "d"), sorted(j for k, j in g if k == "o")))
    out.sort(key=lambda x: (x[0][0] if x[0] else 1e9, x[1][0] if x[1] else 1e9))
    return out


def _counts(t: str) -> Counter:
    c = Counter({k: len(r.findall(t)) for k, r in HARD.items()})
    c["미래·의지"] += _future(t)
    c["물음"] = sum(1 for s in sentences(t) if s.rstrip().rstrip("”’\"')").endswith("?")) if t.strip() else 0
    return c


def _nums(t: str) -> Counter:
    return Counter(x.replace(",", "").rstrip(".") for x in _NUM.findall(t))


def _quotes(t: str) -> Counter:
    return Counter(re.sub(r"\s+", "", q) for q in _QUOTE.findall(t.replace("하였", "했").replace("되었", "됐")))


def _latin(t: str) -> Counter:
    return Counter(_LATIN.findall(t))


def check(draft: str, out: str) -> dict:
    """반환: {"flags": [{d, o, draft, out, reasons}], "doc": {숫자·인용·로마자 차이}}."""
    D, O = sentences(draft), sentences(out)
    flags = []
    doc = {}
    for name, f in (("숫자", _nums), ("인용", _quotes), ("로마자", _latin)):
        a, b = f(draft), f(out)
        if a != b:
            doc[name] = {"빠짐": sorted((a - b).elements()), "생김": sorted((b - a).elements())}
    for di, oi in align(D, O):
        dt, ot = " ".join(D[i] for i in di), " ".join(O[j] for j in oi)
        rs = []
        if not di:
            rs.append("추가 의심(초안에 짝 없음)")
        elif not oi:
            rs.append("누락 의심(고친 글에 짝 없음)")
        else:
            ca, cb = _counts(dt), _counts(ot)
            rs += [f"{k} {ca[k]}→{cb[k]}" for k in sorted(set(ca) | set(cb)) if ca[k] != cb[k]]
            for name, f in (("숫자", _nums), ("인용", _quotes), ("로마자", _latin)):
                if name in doc and f(dt) != f(ot):
                    rs.append(f"{name} 다름")
        if rs:
            flags.append({"d": di, "o": oi, "draft": dt, "out": ot, "reasons": rs})
    return {"flags": flags, "doc": doc, "n_draft": len(D), "n_out": len(O)}


def splice(out: str, flags: list[dict], repl: dict[int, str], D: list[str] | None = None) -> str:
    """깃발 묶음 k의 고친 문장들을 repl[k]로 갈아 끼운다(빈 문자열이면 지운다). 문단 자리는 고친 글을 따른다.

    누락 묶음(고친 글 쪽 문장 없음)은 초안에서 바로 앞 문장과 이어진 고친 문장 뒤에 넣는다.
    """
    O = sentences(out)
    put, drop, after = {}, set(), {}
    for k, f in enumerate(flags):
        if k not in repl or (f["o"] and repl[k].strip() == f["out"].strip()):
            continue  # 그대로 두라는 항목은 손대지 않는다(떨어진 문장 묶음의 순서가 바뀌지 않게)
        if f["o"]:
            put[f["o"][0]] = repl[k]
            drop |= set(f["o"][1:])
        elif repl[k].strip():
            anchor = -1
            if D is not None and f["d"]:
                for _, (di, oi) in enumerate(align(D, O)):
                    if oi and di and max(di) < f["d"][0]:
                        anchor = max(anchor, max(oi))
            after.setdefault(anchor, []).append(repl[k])
    ps, k = [], 0
    head = after.get(-1, [])
    for p in SK.paragraphs(out):
        q = list(head)
        head = []
        for s in p:
            if k in put:
                if put[k].strip():
                    q.append(put[k].strip())
            elif k not in drop:
                q.append(s)
            q += after.get(k, [])
            k += 1
        if q:
            ps.append(q)
    return SK.join(ps)


def revert(draft: str, out: str, flags: list[dict]) -> str:
    """깃발 묶음을 초안 문장으로 되돌린다."""
    D = sentences(draft)
    return splice(out, flags, {k: " ".join(D[i] for i in f["d"]) for k, f in enumerate(flags)}, D)


# ───────────── 예시 글 베끼기 검사(2026-12-12, 비슷한 공개 스킬 비교에서 가져옴) ─────────────
# 예시만 보여 주고 쓰게 하면(r4) LLM이 예시 글의 구절을 그대로 옮겨 올 수 있다. 그 사람다움이 아니라 복사다.
# 어절 n개 묶음(싱글)이 고친 글과 예시 글에 같이 있고 초안에는 없으면 베낀 것으로 본다. 원문은 돌려주지 않는다(어절 위치만).

COPY_N = 6
_TOK_STRIP = re.compile(r"[^\w]", re.UNICODE)


def _toks(t: str) -> list[str]:
    return [w for w in (_TOK_STRIP.sub("", x) for x in t.split()) if w]


def _shingles(toks: list[str], n: int) -> set[tuple[str, ...]]:
    return {tuple(toks[i:i + n]) for i in range(len(toks) - n + 1)}


def copied(out: str, examples: list[str], draft: str = "", n: int = COPY_N) -> dict:
    """반환: {spans: [(첫 어절, 끝 어절+1)], tokens: 베낀 어절 수, share: 고친 글 어절 대비, flag}."""
    ot = _toks(out)
    ex = set().union(*(_shingles(_toks(e), n) for e in examples)) if examples else set()
    dr = _shingles(_toks(draft), n)
    hit = [i for i in range(len(ot) - n + 1) if (sh := tuple(ot[i:i + n])) in ex and sh not in dr]
    spans: list[list[int]] = []
    for i in hit:
        if spans and i <= spans[-1][1]:
            spans[-1][1] = i + n
        else:
            spans.append([i, i + n])
    k = sum(b - a for a, b in spans)
    return {"spans": [tuple(s) for s in spans], "tokens": k, "share": k / len(ot) if ot else 0.0, "flag": bool(spans)}
