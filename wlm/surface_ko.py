"""코드 전용 교정(결정적, LLM 0콜) — 뜻을 건드리지 않는 표기·배열 습관을 필자 예시 글에 맞춘다.

다루는 습관(택소노미):
- P-1/P-2 문단 배열: 문장 순서는 그대로 두고 문단만 나누거나 합친다. v2(글자 수 분포)는 기본값으로 켠다. v1(문장 수)은 판정에서 해로워 쓰지 않는다.
- M-10 '하였다·되었다' 대 '했다·됐다': 같은 형태소의 두 표기다.
- O-4 따옴표 모양: “ ” ‘ ’ 대 " " ' '
- 접속부사 뒤 쉼표: "그러나," 대 "그러나"
- 말줄임표: … 대 ...
- 연결어미 뒤 쉼표('~고,' '~며,' '~면,' '~데,' '~지만,'): 필자가 거의 안 쓰면(≤5%) 지운다. 더하는 쪽은 자리가 불분명해 하지 않는다.

규칙: 습관이 분명할 때만 고친다. 필자 예시에서 근거가 모자라면(MIN_*) 그 습관은 손대지 않는다.
"""
from __future__ import annotations

import math
import re
import statistics as st

CONJ = ("그러나", "하지만", "그런데", "다만", "따라서", "그래서", "그러므로", "이에", "이처럼", "또한", "또", "그리고", "아울러", "게다가", "특히", "한편", "즉", "결국")
MIN_HAYEOT, MIN_QUOTE, MIN_CONJ = 6, 2, 3
_SENT = re.compile(r"(?<=[.!?…])\s+|(?<=[.!?][”’\"'])\s+")


def paragraphs(t: str) -> list[list[str]]:
    return [[s for s in _SENT.split(p.strip()) if s] for p in re.split(r"\n\s*\n", t.strip()) if p.strip()]


def join(ps: list[list[str]]) -> str:
    return "\n\n".join(" ".join(p) for p in ps) + "\n"


# ───────────── 습관 측정 ─────────────

def _hayeot(t: str) -> tuple[int, int]:
    return len(re.findall(r"하였|되었", t)), len(re.findall(r"했|됐", t))


def _quotes(t: str) -> tuple[int, int, int, int]:
    return len(re.findall(r"[“”]", t)), t.count('"'), len(re.findall(r"[‘’]", t)), t.count("'")


def _conj_init(t: str) -> list[str]:
    out = []
    for p in paragraphs(t):
        for s in p:
            w = s.split()[0] if s.split() else ""
            if w.rstrip(",") in CONJ:
                out.append(w)
    return out


_END_W = re.compile(r"[가-힣]+(?:고|며|면|데|만)")
MIN_END, END_LOW, END_TEXT = 40, 0.05, 0.15


def _end_comma(t: str) -> tuple[int, int]:
    ws = t.split()
    tot = [w for w in ws if _END_W.fullmatch(w.rstrip(","))]
    return sum(w.endswith(",") for w in tot), len(tot)


def profile(examples: list[str]) -> dict:
    """필자 예시 글들에서 습관을 잰다. 근거가 모자란 습관은 None."""
    j = "\n\n".join(examples)
    a, b = _hayeot(j)
    dq, sq, ds, ss = _quotes(j)
    cj = _conj_init(j)
    sp = [len(s) for t in examples for s in paragraphs(t)]
    per_doc = [st.mean(len(p) for p in paragraphs(t)) for t in examples if paragraphs(t)]
    e1, e2 = j.count("…"), j.count("...")
    ec, en = _end_comma(j)
    return {
        "hayeot_rate": a / (a + b) if a + b >= MIN_HAYEOT else None,
        "dquote": ("curly" if dq > sq else "straight") if dq + sq >= MIN_QUOTE and max(dq, sq) >= 0.9 * (dq + sq) else None,
        "squote": ("curly" if ds > ss else "straight") if ds + ss >= MIN_QUOTE and max(ds, ss) >= 0.9 * (ds + ss) else None,
        "conj_comma": sum(w.endswith(",") for w in cj) / len(cj) if len(cj) >= MIN_CONJ else None,
        "ellipsis": ("…" if e1 > e2 else "...") if e1 + e2 >= 1 and max(e1, e2) == e1 + e2 else None,
        "spp": {"mean": st.mean(per_doc), "lo": min(per_doc), "hi": max(per_doc)} if len(per_doc) >= 2 else None,
        "one_ratio": sum(1 for x in sp if x == 1) / len(sp) if sp else None,
        "end_comma": ec / en if en >= MIN_END else None,
        "plen": plen_profile(examples),
    }


# ───────────── 변환 ─────────────

def _to_hayeot(t: str, target: float) -> tuple[str, int]:
    a, b = _hayeot(t)
    n = a + b
    if n == 0:
        return t, 0
    want = round(target * n)  # '하였·되었' 개수 목표
    changed = 0
    if want > a:
        k = want - a

        def up(m):
            nonlocal k, changed
            if k <= 0:
                return m.group(0)
            k -= 1
            changed += 1
            return "하였" if m.group(0) == "했" else "되었"
        t = re.sub(r"했|됐", up, t)
    elif want < a:
        k = a - want

        def down(m):
            nonlocal k, changed
            if k <= 0:
                return m.group(0)
            k -= 1
            changed += 1
            return "했" if m.group(0) == "하였" else "됐"
        t = re.sub(r"하였|되었", down, t)
    return t, changed


def _curly(t: str, ch: str, o: str, c: str) -> tuple[str, int]:
    out, n, open_ = [], 0, True
    for x in t:
        if x == ch:
            out.append(o if open_ else c)
            open_ = not open_
            n += 1
        else:
            out.append(x)
    return ("".join(out), n) if n % 2 == 0 else (t, 0)  # 짝이 안 맞으면 손대지 않는다


def _quote_style(t: str, prof: dict) -> tuple[str, int]:
    n = 0
    if prof["dquote"] == "curly":
        t, k = _curly(t, '"', "“", "”")
        n += k
    elif prof["dquote"] == "straight":
        n += len(re.findall(r"[“”]", t))
        t = re.sub(r"[“”]", '"', t)
    if prof["squote"] == "curly":
        t2, k = _curly(re.sub(r"(?<=[A-Za-z])'(?=[A-Za-z])", "\x01", t), "'", "‘", "’")
        t, n = t2.replace("\x01", "'"), n + k
    elif prof["squote"] == "straight":
        n += len(re.findall(r"[‘’]", t))
        t = re.sub(r"[‘’]", "'", t)
    return t, n


def _conj_comma(t: str, rate: float) -> tuple[str, int]:
    add = rate >= 0.5
    if 0.15 < rate < 0.5:
        return t, 0  # 습관이 섞여 있으면 손대지 않는다
    n = 0
    ps = paragraphs(t)
    for p in ps:
        for i, s in enumerate(p):
            w = s.split(" ", 1)
            if len(w) < 2 or w[0].rstrip(",") not in CONJ:
                continue
            has = w[0].endswith(",")
            if add and not has:
                p[i], n = w[0] + ", " + w[1], n + 1
            elif not add and has:
                p[i], n = w[0][:-1] + " " + w[1], n + 1
    return (join(ps), n) if n else (t, 0)


def _ellipsis(t: str, style: str) -> tuple[str, int]:
    if style == "…":
        n = t.count("...")
        return t.replace("...", "…"), n
    n = t.count("…")
    return t.replace("…", "..."), n


def _drop_end_comma(t: str, rate: float) -> tuple[str, int]:
    c, n = _end_comma(t)
    if rate > END_LOW or not n or c / n < END_TEXT:
        return t, 0
    k = 0

    def f(m):
        nonlocal k
        k += 1
        return m.group(1)
    t2 = re.sub(r"(?<![^\s])([가-힣]+(?:고|며|면|데|만)),(?=\s)", f, t)
    return t2, k


def _relayout(t: str, prof: dict) -> tuple[str, int]:
    """문장 순서는 그대로, 문단만 나누거나 합쳐 필자의 문단당 문장 수 범위에 넣는다."""
    spp = prof["spp"]
    if not spp:
        return t, 0
    ps = paragraphs(t)
    cur = st.mean(len(p) for p in ps)
    ops = 0
    if cur > spp["hi"]:
        k = max(1, round(spp["mean"]))
        out = []
        for p in ps:
            if len(p) <= max(k, math.ceil(spp["hi"])):
                out.append(p)
                continue
            m = math.ceil(len(p) / k)
            size = len(p) / m
            cuts = [round(size * i) for i in range(1, m)]
            # 접속부사로 시작하는 문장이 가까이 있으면 그 앞에서 자른다
            cuts = [next((c + d for d in (0, 1, -1) if 0 < c + d < len(p) and p[c + d].split()[0].rstrip(",") in CONJ), c) for c in cuts]
            cuts = sorted(set(cuts))
            prev = 0
            for c in cuts + [len(p)]:
                if c > prev:
                    out.append(p[prev:c])
                prev = c
            ops += len(cuts)
        ps = out
    elif cur < spp["lo"]:
        out = []
        for p in ps:
            if out and len(out[-1]) == 1 and len(p) == 1 and st.mean(len(x) for x in out + [p]) < spp["lo"]:
                out[-1] = out[-1] + p
                ops += 1
            else:
                out.append(list(p))
        ps = out
    return (join(ps), ops) if ops else (t, 0)


def apply(text: str, prof: dict, layout: bool = True) -> tuple[str, dict]:
    """반환: (고친 글, 습관별 바꾼 수).

    layout=True면 문단 재배열 v2(`relayout2`, 글자 수 분포·금지 자리·응집도)를 쓴다.
    - 6차 판정(2026-11-28): 초안에서 7/7 도움, 표기+문단은 초안 대비 12/12 앞섬. 그래서 코드 전용 장면의 기본값으로 켠다.
    - LLM 다듬기 뒤에는 claude 6/7 도움, codex 2승 3패로 갈렸다. 호출 쪽에서 정한다.
    - v1(`_relayout`, 문장 수 기준)은 3차에서 10~11/12 해로워 쓰지 않는다.
    """
    log = {}
    t = text
    if prof["hayeot_rate"] is not None:
        t, log["하였다"] = _to_hayeot(t, prof["hayeot_rate"])
    if prof["dquote"] or prof["squote"]:
        t, log["따옴표"] = _quote_style(t, prof)
    if prof["conj_comma"] is not None:
        t, log["접속부사 쉼표"] = _conj_comma(t, prof["conj_comma"])
    if prof["ellipsis"]:
        t, log["말줄임표"] = _ellipsis(t, prof["ellipsis"])
    if prof.get("end_comma") is not None:
        t, log["연결어미 쉼표"] = _drop_end_comma(t, prof["end_comma"])
    if layout and prof.get("plen"):
        t, log["문단"] = relayout2(t, prof["plen"])
    return t, {k: v for k, v in log.items() if v}


def same_content(a: str, b: str) -> bool:
    """안전 검사: 표기 차이를 지운 뒤 글자열이 같아야 한다(문단 경계·따옴표·쉼표 위치·하였/했·말줄임 무시)."""
    def norm(t):
        t = re.sub(r"하였", "했", t)
        t = re.sub(r"되었", "됐", t)
        t = re.sub(r"[“”]", '"', t)
        t = re.sub(r"[‘’]", "'", t)
        t = t.replace("…", "...")
        for c in CONJ:
            t = t.replace(c + ",", c)
        t = re.sub(r"([가-힣](?:고|며|면|데|만)),(?=\s)", r"\1", t)
        return re.sub(r"\s+", "", t)
    return norm(a) == norm(b)


# ───────────── 문단 재배열 v2 (글자 수 분포 · 자를 수 없는 자리 · 응집도) ─────────────
# 3차 판정 단서: 판정관은 문단 크기를 글자 수로 보고, 인용 중간·'~는데요.' 뒤 끊기와 고른 끊기를 기계적이라 했다.

_BODY_END = re.compile(r"[.!?…”’\"')]\s*$")
_NO_CUT_AFTER = re.compile(r"(?:는데|은데|ㄴ데|던데|는데요|은데요|던데요|지만|으며|고)[.!?…]?[”’\"']?\s*$")
_NO_CUT_BEFORE = re.compile(r"^(?:이는|이를|이에|이와|그는|그녀는|그들은|이들은|이들이|그곳은|이곳은|또 다른|그중|그 중|그래서인지)\s")
# 앞 문장의 이유를 대는 문장 앞에서는 끊지 않는다(판정관 지적 "'때문이다' 앞에서 끊은 문단", 사전 기록 2026-12-12-punct-layer §3)
_REASON_END = re.compile(r"(?:때문이다|까닭이다|탓이다|덕분이다|때문일 것이다|때문이었다|때문입니다|까닭입니다|탓입니다|덕분입니다)[.!?]?[”’\"')]*\s*$")


def _is_body(p: str) -> bool:
    return bool(_BODY_END.search(p.strip())) and len(p.strip()) >= 20


def plen_profile(examples: list[str]) -> dict | None:
    """필자 본문 문단의 글자 수 분포(제목·캡션 줄은 뺀다)."""
    L = sorted(len(re.sub(r"\s+", " ", p.strip())) for t in examples for p in re.split(r"\n\s*\n", t.strip()) if _is_body(p))
    if len(L) < 4:
        return None
    q = st.quantiles(L, n=4)
    return {"q1": q[0], "med": q[1], "q3": q[2], "min": L[0], "max": L[-1], "n": len(L)}


def _bigr(s: str) -> set:
    s = re.sub(r"[^가-힣A-Za-z0-9]", "", s)
    return {s[i:i + 2] for i in range(len(s) - 1)}


def _cut_ok(sents: list[str], i: int) -> bool:
    """sents[i] 뒤(= sents[i+1] 앞)에서 잘라도 되는가."""
    pre = " ".join(sents[:i + 1])
    if pre.count("“") > pre.count("”") or pre.count('"') % 2 == 1:
        return False  # 인용 중간
    if _NO_CUT_AFTER.search(sents[i]):
        return False
    return not (_NO_CUT_BEFORE.match(sents[i + 1]) or is_reason(sents[i + 1]))


def is_reason(sent: str) -> bool:
    """앞 문장의 이유를 대는 문장인가(…때문이다, 왜냐하면…). 문단 교정과 집계가 같이 쓴다."""
    return bool(_REASON_END.search(sent) or re.match(r"왜냐하면[\s,]", sent.strip()))


def _segment(sents: list[str], pl: dict, keep: set[int] | None = None, use_cohesion: bool = True, use_rules: bool = True) -> list[int]:
    """문장열을 문단으로 나눌 자리(뒤에서 자를 문장 번호들). 동적 계획법으로 비용 최소.

    비용 = Σ 문단 크기 비용((길이-중앙값)/IQR)^2 + 너무 짧은 문단 벌점 + Σ 자르는 자리의 응집도(앞뒤 문장 어휘 겹침)
    keep: 이미 있던 문단 경계(조금 우대해 그대로 두는 쪽으로 기운다)
    """
    n = len(sents)
    if n <= 1:
        return []
    L = [len(s) + 1 for s in sents]
    iqr = max(pl["q3"] - pl["q1"], 20)
    bg = [_bigr(s) for s in sents]

    def size_cost(a, b):  # sents[a:b]
        x = sum(L[a:b])
        c = ((x - pl["med"]) / iqr) ** 2
        if x < pl["min"] * 0.9:
            c += 4
        return c

    def cut_cost(i):  # sents[i] 뒤에서 자름
        if use_rules and not _cut_ok(sents, i):
            return math.inf
        c = 0.0
        if use_cohesion:
            w1 = set().union(*bg[max(0, i - 1):i + 1])
            w2 = set().union(*bg[i + 1:i + 3])
            c += 3 * (2 * len(w1 & w2) / (len(w1) + len(w2)) if w1 and w2 else 0)
        if keep is not None:
            c += -0.8 if i in keep else 0.8
        return c

    best = [math.inf] * (n + 1)
    back = [0] * (n + 1)
    best[0] = 0.0
    for b in range(1, n + 1):
        for a in range(b):
            cc = 0.0 if a == 0 else cut_cost(a - 1)
            if cc == math.inf:
                continue
            v = best[a] + cc + size_cost(a, b)
            if v < best[b]:
                best[b], back[b] = v, a
    cuts, b = [], n
    while b > 0:
        a = back[b]
        if a > 0:
            cuts.append(a - 1)
        b = a
    return sorted(cuts)


def relayout2(t: str, pl: dict | None) -> tuple[str, int]:
    """본문 문단 덩어리(제목·캡션 줄 사이)를 필자의 문단 글자 수 분포에 맞춰 다시 나눈다. 문장 순서는 그대로."""
    if not pl:
        return t, 0
    raw = [p.strip() for p in re.split(r"\n\s*\n", t.strip()) if p.strip()]
    out, run, ops = [], [], 0

    def flush():
        nonlocal ops
        if not run:
            return
        sents, keep, k = [], set(), 0
        for p in run:
            ss = [x for x in _SENT.split(p) if x]
            sents += ss
            k += len(ss)
            keep.add(k - 1)
        keep.discard(len(sents) - 1)
        cuts = _segment(sents, pl, keep)
        ops += len(set(cuts) ^ keep)
        prev = 0
        for c in cuts + [len(sents) - 1]:
            out.append(" ".join(sents[prev:c + 1]))
            prev = c + 1
        run.clear()

    for p in raw:
        if _is_body(p):
            run.append(p)
        else:
            flush()
            out.append(p)
    flush()
    return ("\n\n".join(out) + "\n", ops) if ops else (t, 0)
