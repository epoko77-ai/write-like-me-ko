"""한국어 결정적 측정기 v0.1 (설계 §3 R·P·M·O·F·D·L 축 일부). LLM 0콜, stdlib only.

카운터 명세 버전: COUNTER_SPEC. 정의를 바꾸면 버전을 올린다(설계 §7: 카운터 통일).
im-not-ai metrics.py와 다른 점: 닫는 따옴표·괄호 뒤의 문장 경계를 인식한다
(im-not-ai `_SENTENCE_SPLIT_RE`는 `다." 다음` 을 한 문장으로 합친다).
"""
from __future__ import annotations

import re
import statistics as st
from collections import Counter

from .ingest import Block, mask_citations

COUNTER_SPEC = "ko-0.3.0"
# 0.2.0: 무표지 소제목(heading_inferred)을 산문에서 제외
# 0.3.0: 아니다·다니다·지니다를 합니체에서 제외, 유보에서 '~수 없다'(불가능) 제외,
#        부정 대구 앞말에 영문·숫자 허용, 산문 없는 문서도 블록 통계 반환 (Astra 검토 2026-11-25)

CLOSERS = "”\"’'」』)]》〉"
ABBREV = {"e.g", "i.e", "etc", "vs", "Dr", "Mr", "Ms", "Mrs", "U.S", "U.K", "No", "Inc", "Co", "St"}
SENT_END_RE = re.compile(r"([.!?。]+|…+)([" + re.escape(CLOSERS) + r"]*)(?=\s|$)")

CONJ = [
    "그러나", "하지만", "그런데", "따라서", "그러므로", "그래서", "또한", "게다가", "더욱이",
    "더구나", "나아가", "아울러", "반면", "반면에", "한편", "특히", "결국", "즉", "요컨대",
    "물론", "다만", "그리고", "이처럼", "이렇듯", "그렇다면", "그럼에도", "오히려", "실제로",
    "사실", "결론적으로", "예컨대", "가령", "무엇보다", "이제", "마찬가지로",
]
CONJ_SET = set(CONJ)
PLAIN_NIDA = ("아니다", "다니다", "지니다")  # '니다'로 끝나지만 평문체

ANTITHESIS_RE = re.compile(
    r"(?:[가-힣A-Za-z0-9]+(?:이|가)\s?아니라|것이\s?아니라|[가-힣A-Za-z0-9]+(?:이|가)\s?아닌\s|"
    r"[가-힣]+(?:은|는)\s?아니다|[가-힣]+이기보다(?:는)?\s)"
)
HEDGE_RE = re.compile(r"\s수\s있|(?:으로|로)\s보인다|듯하다|듯싶다|것\s같다|지도\s모른다|가능성이\s(?:있|크|높)")
OBLIG_RE = re.compile(r"야\s?(?:한다|할|합니다|하며|하고)|필요가\s있|해야\s")
FIRST_SG_RE = re.compile(r"(?:^|\s)(?:나는|내가|나의|저는|제가|저의|필자는|필자가|필자의)")
FIRST_PL_RE = re.compile(r"(?:^|\s)우리(?:는|가|의|도|에게|를|만|부터)?(?=[\s,.]|$)")
NUM_RE = re.compile(r"\d[\d,.]*\s?(?:%|퍼센트|배|억|조|만|천|원|달러|명|개|년|월|일)?")
PAREN_RE = re.compile(r"\(([^()]{1,80})\)")
LATIN_RE = re.compile(r"[A-Za-z]")
DIGIT_COMMA_RE = re.compile(r"(?<=\d),(?=\d)")


def split_sentences(par: str) -> list[str]:
    out, start = [], 0
    for m in SENT_END_RE.finditer(par):
        end = m.end()
        before = par[start : m.start()]
        tail = before.split()[-1] if before.split() else ""
        if m.group(1) == "." and tail.rstrip(".") in ABBREV:
            continue
        if m.group(1).startswith("…") and not m.group(2):
            continue
        s = par[start:end].strip()
        if s:
            out.append(s)
        start = end
    rest = par[start:].strip()
    if rest:
        out.append(rest)
    return out


def eojeols(s: str) -> list[str]:
    return s.split()


def _jong(ch: str) -> int:
    if "가" <= ch <= "힣":
        return (ord(ch) - 0xAC00) % 28
    return -1


def _last_word(s: str) -> str:
    w = s.rstrip(CLOSERS + ".!?。…, ").split()
    return w[-1].strip(CLOSERS + ".!?。…,") if w else ""


def ending_class(s: str) -> tuple[str, str]:
    """(register, subtype). register: plain | hamnida | haeyo | nominal | other."""
    q = s.rstrip(CLOSERS + " ").endswith("?")
    w = _last_word(s)
    if not w:
        return "other", "none"
    if w.endswith(("니다", "니까", "십시오", "시오")) and not w.endswith(PLAIN_NIDA):
        return "hamnida", "question" if q else "decl"
    if w.endswith(("요", "죠")):
        return "haeyo", "question" if q else "decl"
    if w.endswith(("함", "임", "음", "됨")) or (w.endswith("것") and not q):
        return "nominal", "nominal"
    if q:
        return "plain", "question"
    if w.endswith("다"):
        pen = w[-2] if len(w) >= 2 else ""
        if w.endswith(("겠다",)):
            return "plain", "conjecture"
        if w.endswith(("것이다", "셈이다", "때문이다", "뿐이다", "터이다")):
            return "plain", "geosida"
        if w.endswith(("있다", "없다")):
            return "plain", "exist"
        if w.endswith("이다"):
            return "plain", "copula"
        if pen and _jong(pen) == 20:  # ㅆ: 했다·됐다·였다
            return "plain", "past"
        if pen and _jong(pen) == 4:  # ㄴ: 한다·본다·는다
            return "plain", "present_nda"
        return "plain", "other_da"
    if w.endswith(("라", "자")):
        return "plain", "imperative"
    return "other", "fragment"


def measure_doc(blks: list[Block]) -> dict:
    """문서 하나 → 지표 dict. 산문 블록만 문장 통계에 넣는다."""
    prose = [b.text for b in blks if b.kind == "prose"]
    n_lines = len(blks)
    bullet_ratio = sum(b.kind == "bullet" for b in blks) / n_lines if n_lines else 0.0
    cit_total = 0
    paras: list[list[str]] = []
    for p in prose:
        p, c = mask_citations(p)
        cit_total += c
        ss = split_sentences(p)
        if ss:
            paras.append(ss)
    sents = [s for ps in paras for s in ps]
    if not sents:  # 개조식만 있는 문서도 블록 통계는 낸다
        return {"n_sentences": 0, "n_paragraphs": 0, "n_eojeol": 0, "bullet_block_ratio": bullet_ratio,
                "citations_masked": cit_total, "_spec": COUNTER_SPEC}
    lens = [len(eojeols(s)) for s in sents]
    chars = [len(s) for s in sents]
    n = len(sents)
    total_eoj = sum(lens)
    short = [L <= 7 for L in lens]
    staccato = sum(1 for i in range(n) if short[i] and ((i > 0 and short[i - 1]) or (i + 1 < n and short[i + 1])))
    q = st.quantiles(lens, n=4) if n >= 4 else [min(lens), st.median(lens), max(lens)]
    adj = [abs(lens[i] - lens[i - 1]) for i in range(1, n)]

    # P
    spp = [len(ps) for ps in paras]
    first_ratio = []
    for ps in paras:
        if len(ps) >= 2:
            ls = [len(eojeols(s)) for s in ps]
            first_ratio.append(ls[0] / (sum(ls) / len(ls)))

    # M
    regs = Counter()
    subs = Counter()
    for s in sents:
        r, sub = ending_class(s)
        regs[r] += 1
        if r == "plain":
            subs[sub] += 1
    plain_n = sum(subs.values()) or 1
    joined = " ".join(sents)

    # O
    commas = sum(DIGIT_COMMA_RE.sub("", s).count(",") for s in sents)
    parens = PAREN_RE.findall(joined)
    paren_latin = sum(1 for p in parens if LATIN_RE.search(p) and len(p) <= 40)
    quotes = sum(joined.count(c) for c in "“‘「『") + (joined.count('"') + joined.count("'")) // 2

    # F
    def first_tok(s: str) -> str:
        t = s.split()[0] if s.split() else ""
        return t.strip(",·“‘\"'")

    para_init = [first_tok(ps[0]) for ps in paras]
    sent_init = [first_tok(s) for s in sents]
    conj_counter = Counter(t for t in sent_init if t in CONJ_SET)

    # D (부정 대구: 밀도 + 산포)
    anti_sent = [bool(ANTITHESIS_RE.search(s + " ")) for s in sents]
    anti_n = sum(len(ANTITHESIS_RE.findall(s + " ")) for s in sents)
    anti_paras = sum(1 for ps in paras if any(ANTITHESIS_RE.search(s + " ") for s in ps))
    run, max_run = 0, 0
    for a in anti_sent:
        run = run + 1 if a else 0
        max_run = max(max_run, run)

    per1k = 1000 / total_eoj if total_eoj else 0
    return {
        "n_sentences": n,
        "n_paragraphs": len(paras),
        "n_eojeol": total_eoj,
        "bullet_block_ratio": bullet_ratio,
        "citations_masked": cit_total,
        # R
        "R.len_mean": st.mean(lens),
        "R.len_sd": st.pstdev(lens),
        "R.len_cv": st.pstdev(lens) / st.mean(lens),
        "R.len_p25": q[0],
        "R.len_p50": q[1],
        "R.len_p75": q[2],
        "R.short_ratio": sum(short) / n,
        "R.long100_ratio": sum(c >= 100 for c in chars) / n,
        "R.staccato_rate": staccato / n,
        "R.adjacent_diff": (st.mean(adj) / st.mean(lens)) if adj else 0.0,
        # P
        "P.sents_per_para": st.mean(spp),
        "P.one_sentence_para_ratio": sum(1 for x in spp if x == 1) / len(spp),
        "P.first_sentence_ratio": st.mean(first_ratio) if first_ratio else None,
        # M
        "M.register_plain": regs["plain"] / n,
        "M.register_hamnida": regs["hamnida"] / n,
        "M.register_haeyo": regs["haeyo"] / n,
        "M.nominal_ratio": regs["nominal"] / n,
        "M.question_ratio": sum(1 for s in sents if s.rstrip(CLOSERS + " ").endswith("?")) / n,
        "M.plain_past": subs["past"] / plain_n,
        "M.plain_present_nda": subs["present_nda"] / plain_n,
        "M.plain_copula": subs["copula"] / plain_n,
        "M.plain_geosida": subs["geosida"] / plain_n,
        "M.plain_exist": subs["exist"] / plain_n,
        "M.plain_other_da": subs["other_da"] / plain_n,
        "M.hedge_per_sent": len(HEDGE_RE.findall(joined)) / n,
        "M.oblig_per_sent": len(OBLIG_RE.findall(joined)) / n,
        # O
        "O.comma_per_sent": commas / n,
        "O.paren_per_sent": (len(parens) - paren_latin) / n,
        "O.paren_latin_gloss_per_sent": paren_latin / n,
        "O.quote_per_sent": quotes / n,
        "O.middot_per_sent": joined.count("·") / n,
        "O.dash_per_sent": (joined.count("—") + joined.count("–") + joined.count(" - ")) / n,
        "O.colon_per_para": joined.count(":") / len(paras),
        # F (닫힌 사전)
        "F.para_initial_conj": sum(t in CONJ_SET for t in para_init) / len(para_init),
        "F.sent_initial_conj": sum(t in CONJ_SET for t in sent_init) / n,
        "F.top_conj": conj_counter.most_common(5),
        # D
        "D.antithesis_per1k": anti_n * per1k,
        "D.antithesis_para_share": anti_paras / len(paras),
        "D.antithesis_max_run": max_run,
        # L
        "L.first_sg_per1k": len(FIRST_SG_RE.findall(joined)) * per1k,
        "L.first_pl_per1k": len(FIRST_PL_RE.findall(joined)) * per1k,
        "L.number_per_sent": len(NUM_RE.findall(joined)) / n,
        "_spec": COUNTER_SPEC,
    }
