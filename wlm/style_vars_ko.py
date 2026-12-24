"""개인 문체 변수 v1 — 택소노미 v1 후보(설계 v3 §2). 문서 하나 → 변수마다 관찰. LLM 0콜, 표준 라이브러리만.

- A 교체 선택: {변수: Counter(선택지)}. 자리마다 무엇을 골랐나.
- B 굳은 말버릇: 문장 여는 말·맺는 말 틀, 어절 3연쇄. 묶음 단위로만 시험한다.
- C 장르 안 서술 성향: 수치.

직접 인용 안쪽은 가린 글에서 잰다(남의 말은 그 사람의 문체가 아니다). 따옴표 꼴 두 변수만 가리기 전 글에서 잰다.
각 변수의 `control`·`verify`는 생성 제어(결정론–확률론–결정론)에 그대로 쓰인다.
"""
from __future__ import annotations

import re
from collections import Counter

from . import detect_ko as D
from . import detect_lists_ko as L
from .ingest import blocks, mask_quotes, normalize, split_front_matter
from .measure_ko import ending_class, measure_doc, split_sentences
from .style_score_ko import det_features

SPEC = "ko-style-vars-0.1"

_ALT_CTRL = "자리마다 그 사람의 선택 분포를 따른다(주 선택지를 쓰되, 그 사람이 섞어 쓰면 섞는다)"
_ALT_VERIFY = "같은 추출기로 다시 세어 선택 분포가 그 사람 쪽으로 움직였나, 뜻 표지(guard_ko)가 같은가"
_RATE_CTRL = "그 사람 3편의 범위 쪽으로(숫자 목표가 아니라 묘사 문구로)"
_RATE_VERIFY = "같은 측정기로 다시 재어 그 사람 범위 쪽으로 움직였나, 넘어서지 않았나(과장)"

# (id, 이름, 자리, 선택지 설명, 뜻 동등 등급)
A_META = [
    ("A01", "역접 접속부사 선택", "문장 첫머리 역접 접속부사", "그러나·하지만·그렇지만·그런데·다만·그래도·그럼에도", "부분 무손실(그러나·하지만·그렇지만), 그 밖은 문맥 의존"),
    ("A02", "인과 접속부사 선택", "문장 첫머리 인과 접속부사", "따라서·그래서·그러므로·그러니까·그러니·그리하여·왜냐하면·그러자", "문맥 의존"),
    ("A03", "첨가 접속부사 선택", "문장 첫머리 첨가 접속부사", "또한·그리고·게다가·더욱이·아울러·더구나", "부분 무손실(또한·아울러), 그 밖은 문맥 의존"),
    ("A05", "본딧말/준말", "하다·되다 과거 어간", "준말(했·됐) / 본딧말(하였·되었)", "무손실"),
    ("A06", "이날·그날 띄어쓰기", "지시어 + 날", "붙임 / 띄움", "무손실(표기). 맞춤법과 다르면 기본은 맞춤법"),
    ("A07", "'수' 띄어쓰기", "의존명사 수", "띄움 / 붙임", "무손실(표기). 맞춤법과 다르면 기본은 맞춤법"),
    ("A08", "'것' 띄어쓰기", "의존명사 것", "띄움 / 붙임", "무손실(표기). 맞춤법과 다르면 기본은 맞춤법"),
    ("A09", "연결어미 뒤 쉼표", "연결어미 자리(마지막 어절 제외)", "찍음 / 안 찍음", "대부분 무손실(수식 범위를 가르는 경우 제외)"),
    ("A10", "접속부사 뒤 쉼표", "문장 첫 접속부사 뒤", "찍음 / 안 찍음", "무손실"),
    ("A11", "나열 연결어미 선택", "나열 연결 자리", "-고·-며·-면서 등", "문맥 의존"),
    ("A12", "대조 연결어미 선택", "대조 연결 자리", "-지만·-나·-는데 등", "문맥 의존"),
    ("A13", "인과 연결어미 선택", "인과 연결 자리", "-어서·-니까·-므로·-기 때문에 등", "문맥 의존"),
    ("A14", "조건 연결어미 선택", "조건 연결 자리", "-면·-다면·-ㄹ 경우 등", "문맥 의존"),
    ("A15", "목적 연결어미 선택", "목적 연결 자리", "-려고·-고자·-기 위해·-도록 등", "문맥 의존"),
    ("A16", "인용 동사 선택", "남의 말을 전하는 문장의 끝 동사", "말했다·밝혔다·전했다·강조했다·설명했다·주장했다·했다 등", "고치지 않음(태도가 달라진다). 관찰·설명만"),
    ("A17", "직접 인용 뒤 잇기", "닫는 큰따옴표 바로 뒤", "라고 / 라며 / 고 / 며 / 하고·하며 / 관형(라는) / 끝", "부분 무손실(라고↔고, 라며↔며)"),
    ("A18", "인용 방식", "남의 말을 전하는 문장", "직접(따옴표) / 간접", "고치지 않음(내용 표시가 달라진다). 관찰·설명만"),
    ("A19", "큰따옴표 꼴", "큰따옴표", "둥근(“”) / 곧은(\"\")", "무손실"),
    ("A20", "작은따옴표 꼴", "작은따옴표", "둥근(‘’) / 곧은('')", "무손실"),
    ("A21", "백분율 표기", "숫자 뒤 백분율", "% / 퍼센트·프로", "무손실"),
    ("A22", "날짜 표기", "N일 날짜", "지난·오는 N일 / N월 N일 / N일", "문맥 의존(기준 시점)"),
    ("A23", "1인칭 지칭", "글쓴이를 가리키는 말", "나 / 저 / 필자 / 기자", "문맥 의존(높임·거리)"),
    ("A24", "종결 높임 꼴", "문장 끝", "평서(~다) / 합쇼(~습니다) / 해요(~요) / 명사형", "문서 단위로만 맞춘다(문장마다 바꾸지 않음)"),
]
A_IDS = [m[0] for m in A_META]
_CONJ_VAR = {"역접": "A01", "인과": "A02", "첨가": "A03"}
_CONN_VAR = {"나열": "A11", "대조": "A12", "인과": "A13", "조건": "A14", "목적": "A15"}

C_META = [  # (키, 이름)
    ("R.len_mean", "문장 길이(어절)"), ("R.long100_ratio", "100자 이상 긴 문장 비율"), ("R.short_ratio", "7어절 이하 짧은 문장 비율"),
    ("f9.rate", "문장당 연결어미 수"), ("P.sents_per_para", "문단당 문장 수"), ("P.one_sentence_para_ratio", "한 문장 문단 비율"),
    ("M.question_ratio", "의문문 비율"), ("M.hedge_per_sent", "유보 표현"), ("O.comma_per_sent", "문장당 쉼표"),
    ("O.paren_per_sent", "문장당 괄호"), ("Q.quote_per_sent", "문장당 직접 인용"), ("F.sent_initial_conj", "문장 첫 접속부사 비율"),
    ("F.para_initial_conj", "문단 첫 접속부사 비율"), ("f10.ui", "'의' 쌓기"), ("M.plain_geosida", "~것이다류 종결"),
]
C_KEYS = [k for k, _ in C_META]
B_FAMILIES = {"B01": "문장 여는 말 틀(첫 두 어절)", "B02": "문장 맺는 말 틀(끝 두 어절)", "B03": "어절 3연쇄"}

_PUNCT = "“”\"‘’'()[]「」『』<>.,!?…·:;"
_DAY = re.compile(r"(?:(지난|오는|올)\s)?(?:(\d{1,2})월\s?)?(\d{1,2})일(?=[^가-힣]|에|부터|까지|의|은|는|$)")
_THE_DAY = re.compile(r"(?<![가-힣])(이|그)(\s?)날(?=[은는이가을를도에의,.\s]|$)")
_PCT = re.compile(r"\d\s?(%|퍼센트(?![가-힣])|프로(?![가-힣]))")
_FIRST = [("나", re.compile(r"(?<![가-힣])(나는|내가|나의|나도|나를|나에게)(?![가-힣])")),
          ("저", re.compile(r"(?<![가-힣])(저는|제가|저의|저도|저를|저에게)(?![가-힣])")),
          ("필자", re.compile(r"(?<![가-힣])필자(?:는|가|의|도|를|에게)?(?![가-힣])")),
          ("기자", re.compile(r"(?<![가-힣])(?:기자(?:는|가|도|의|를)|본\s?기자)(?![가-힣])"))]
_QTAIL = re.compile(r"⟦Q⟧[”\"]([가-힣]{0,3})")
_QEND = ("라고", "다고", "냐고", "자고")
_REG = {"plain": "평서", "hamnida": "합쇼", "haeyo": "해요", "nominal": "명사형"}


# 이형태(앞 음절 받침·어간이 정하는 꼴)는 필자의 선택이 아니므로 하나로 묶는다
_ALLO = {"으면서": "면서", "으며": "며", "으나": "나", "은데": "는데", "ㄴ데": "는데", "으니까": "니까", "으므로": "므로",
         "아서": "어서", "여서": "어서", "해서": "어서", "으려면": "려면", "는다면": "다면", "라면": "다면", "으면": "면", "으려고": "려고"}


def norm_conn(form: str) -> str:
    return _ALLO.get(form, form)


def _qtail(t: str) -> str:
    if t.startswith(("라고", "이라고")):
        return "라고"
    if t.startswith(("라며", "이라며", "라면서")):
        return "라며"
    if t.startswith(("하고", "하며", "하면서")):
        return "하고·하며"
    if t.startswith("고"):
        return "고"
    if t.startswith(("며", "면서")):
        return "며"
    if t.startswith(("라는", "는", "이라는", "란")):
        return "관형"
    return "끝" if not t else "기타"


def _quote_verb(s: str) -> str | None:
    ws = s.rstrip(_PUNCT + " ").split()
    if not ws:
        return None
    last = ws[-1].strip(_PUNCT)
    if not ("⟦Q⟧" in s or any(w.strip(_PUNCT).endswith(_QEND) for w in ws[:-1])):
        return None
    for stem, verb in L.QUOTE_VERBS:
        if last.startswith(stem) and last.endswith(L.QUOTE_FINAL):
            return verb
    return None


def _toks(s: str) -> list[str]:
    return [w.strip(_PUNCT) for w in re.sub(r"\d+", "#", s).split() if w.strip(_PUNCT)]


def extract(text: str, allow: dict | None = None) -> dict:
    """문서 하나 → {"A": {변수: Counter}, "B": {틀 묶음: [틀]}, "C": {키: 값}, "n_sent", "eojeols": Counter}."""
    _, body = split_front_matter(normalize(text))
    masked, nq = mask_quotes(body)
    blks = blocks(masked)
    paras = [[s for s in split_sentences(b.text) if s.strip()] for b in blks if b.kind == "prose"]
    sents = [s for p in paras for s in p]
    A = {v: Counter() for v in A_IDS}
    B = {"B01": [], "B02": [], "B03": []}
    for s in sents:
        c = D.conj_adverb(s)
        if c and c[1] in _CONJ_VAR:
            A[_CONJ_VAR[c[1]]][c[2]] += 1
        for _, slot, comma in D.comma_slots(s):
            if slot in ("연결어미", "접속부사"):
                A["A09" if slot == "연결어미" else "A10"]["찍음" if comma else "안 찍음"] += 1
        for _, g, form in D.connectives(s):
            if g in _CONN_VAR:
                A[_CONN_VAR[g]][norm_conn(form)] += 1
        for _, kind, attached in D.bound_constructions(s):
            if kind in ("수", "것"):
                A["A07" if kind == "수" else "A08"]["붙임" if attached else "띄움"] += 1
        qv = _quote_verb(s)
        if qv:
            A["A16"][qv] += 1
            A["A18"]["직접" if "⟦Q⟧" in s else "간접"] += 1
        for m in _QTAIL.finditer(s):
            A["A17"][_qtail(m.group(1))] += 1
        for w in s.split():
            if "하였" in w or "되었" in w:
                A["A05"]["본딧말"] += 1
            elif "했" in w or "됐" in w:
                A["A05"]["준말"] += 1
        for m in _THE_DAY.finditer(s):
            A["A06"]["띄움" if m.group(2) else "붙임"] += 1
        for m in _PCT.finditer(s):
            A["A21"]["%" if m.group(1) == "%" else "퍼센트"] += 1
        for m in _DAY.finditer(s):
            A["A22"]["지난·오는 N일" if m.group(1) else "N월 N일" if m.group(2) else "N일"] += 1
        for lab, rx in _FIRST:
            A["A23"][lab] += len(rx.findall(s))
        reg, _ = ending_class(s)
        if reg in _REG:
            A["A24"][_REG[reg]] += 1
        t = _toks(s)
        if len(t) >= 3:
            B["B01"].append(" ".join(t[:2]))
            B["B02"].append(" ".join(t[-2:]))
        B["B03"] += [" ".join(t[i:i + 3]) for i in range(len(t) - 2)]
    A["A19"]["둥근"] += body.count("“")
    A["A19"]["곧은"] += body.count('"') // 2
    A["A20"]["둥근"] += body.count("‘")
    A["A20"]["곧은"] += body.count("'") // 2
    A = {v: Counter({k: n for k, n in c.items() if n}) for v, c in A.items()}
    m = measure_doc(blks)
    n = m.get("n_sentences", 0)
    C = {k: (float(m[k]) if isinstance(m.get(k), (int, float)) and not isinstance(m.get(k), bool) else None)
         for k in C_KEYS if k[0].isupper() and k != "Q.quote_per_sent"}
    det = det_features(masked, allow)
    C |= {k: det.get(k) for k in C_KEYS if k[0].islower()}
    C["Q.quote_per_sent"] = nq / n if n else None
    return {"A": A, "B": B, "C": C, "n_sent": n,
            "eojeols": Counter(w for s in sents for w in _toks(s) if len(w) >= 2 and "⟦Q⟧" not in w)}


def registry_meta() -> list[dict]:
    """택소노미 v1 후보 항목 정의(판정 전)."""
    out = [{"id": i, "layer": "A 교체 선택", "name": nm, "site": site, "variants": var, "equiv": eq,
            "control": _ALT_CTRL if not eq.startswith("고치지 않음") else "고치지 않는다. 문체표 설명에만 쓴다",
            "verify": _ALT_VERIFY, "measure": f"{SPEC}:{i}"} for i, nm, site, var, eq in A_META]
    out += [{"id": b, "layer": "B 굳은 말버릇", "name": nm, "site": "문장", "variants": "필자 고유 틀(3편 가운데 2편 이상, 다른 필자 글 2% 이하)",
             "equiv": "문맥 의존", "control": "그 사람 고유 틀을 예시로 보여 주고, 맞는 자리에만 쓰게 한다(억지 삽입 금지)",
             "verify": "새로 넣은 틀이 그 사람 고유 틀인가, 넣은 자리의 뜻 표지가 같은가", "measure": f"{SPEC}:{b}"}
            for b, nm in B_FAMILIES.items()]
    out += [{"id": "C" + str(i + 1).zfill(2), "layer": "C 장르 안 서술 성향", "name": nm, "site": "문서", "variants": "수치",
             "equiv": "문맥 의존(문장 경계·연결을 바꾼다)", "control": _RATE_CTRL, "verify": _RATE_VERIFY, "measure": f"{SPEC}:{k}"}
            for i, (k, nm) in enumerate(C_META)]
    return out


# ───────────── 장르 규범과 필자 문체표 (결정론 앞단: X-Ray·생성 제어의 입력) ─────────────

C_DESC = {"R.len_mean": ("문장을 길게 쓴다", "문장을 짧게 쓴다"), "M.question_ratio": ("의문문을 자주 쓴다", "의문문을 거의 쓰지 않는다"),
          "Q.quote_per_sent": ("직접 인용을 자주 쓴다", "직접 인용을 드물게 쓴다")}
USE_TIERS = ("T1", "T2", "T3")


def build_norm(extracts: list[dict]) -> dict:
    """장르 규범: A 변수 선택지 수, C 수치 평균·표준편차."""
    import statistics as st
    ids = sorted({v for x in extracts for v in x["A"]} | set(A_IDS))  # 새 변수(style_vars2_ko)도 받는다
    A = {v: Counter() for v in ids}
    for x in extracts:
        for v in ids:
            A[v].update(x["A"].get(v, Counter()))
    C = {}
    for k in C_KEYS:
        ys = [x["C"][k] for x in extracts if x["C"].get(k) is not None]
        if len(ys) >= 2:
            C[k] = {"mean": st.fmean(ys), "sd": st.pstdev(ys) or 1.0}
    return {"spec": SPEC, "docs": len(extracts), "A": {v: dict(c) for v, c in A.items()}, "C": C}


def style_table(extracts: list[dict], norm: dict, items: list[dict], alpha: float = 5.0, min_sites: int = 3) -> list[dict]:
    """필자 글(3~5편)의 추출 → 사람별 등급(T1~T3) 항목의 문체표. 자리가 모자라면 '모름'이다.
    items는 taxonomy/style-v1.json의 항목이다. 반환 행: {id, name, status, n, 설명, 수치}."""
    import statistics as st
    rows = []
    for it in items:
        if it["tier"] not in USE_TIERS:
            continue
        iid = it["id"]
        if iid.startswith("A"):
            g = Counter(norm["A"].get(iid, {}))
            c = Counter()
            for x in extracts:
                c.update(x["A"].get(iid, Counter()))
            n = sum(c.values())
            if n < min_sites or not g:
                rows.append({"id": iid, "name": it["name"], "status": "모름", "n": n, "text": "자리가 모자라 판단하지 않는다"})
                continue
            vs = sorted(set(g) | set(c))
            Ng = sum(g.values())
            pg = {u: g[u] / Ng for u in vs}
            pw = {u: (alpha * pg[u] + c[u]) / (alpha + n) for u in vs}
            tw, tg = max(vs, key=lambda u: pw[u]), max(vs, key=lambda u: pg[u])
            if tw != tg:
                status, text = "다름", f"장르 다수('{tg}')와 달리 '{tw}' 쪽을 주로 쓴다"
            elif pw[tw] - pg[tw] >= 0.15:
                status, text = "더 강함", f"'{tw}' 쪽을 장르보다 더 한결같이 쓴다"
            elif pg[tw] - pw[tw] >= 0.15:
                second = max((u for u in vs if u != tw), key=lambda u: pw[u])
                status, text = "섞음", f"'{tw}' 쪽을 쓰되 '{second}'도 섞는다"
            else:
                status, text = "평범", "장르와 비슷하다"
            rows.append({"id": iid, "name": it["name"], "status": status, "n": n, "text": text,
                         "writer": {u: round(pw[u], 3) for u in vs}, "genre": {u: round(pg[u], 3) for u in vs}})
        else:
            k = it["key"]
            ys = [x["C"][k] for x in extracts if x["C"].get(k) is not None]
            if not ys or k not in norm["C"]:
                rows.append({"id": iid, "name": it["name"], "status": "모름", "n": len(ys), "text": "값이 없다"})
                continue
            m, mu, sd = st.fmean(ys), norm["C"][k]["mean"], norm["C"][k]["sd"]
            z = (m - mu) / sd
            hi, lo = C_DESC.get(k, ("장르보다 높다", "장르보다 낮다"))
            status, text = ("높음", hi) if z >= 0.5 else ("낮음", lo) if z <= -0.5 else ("평범", "장르와 비슷하다")
            rows.append({"id": iid, "name": it["name"], "status": status, "n": len(ys), "text": text,
                         "writer": round(m, 3), "genre": round(mu, 3), "z": round(z, 2)})
    return rows
