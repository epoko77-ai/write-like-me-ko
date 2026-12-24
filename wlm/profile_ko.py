"""택소노미 v2 프로필과 결정론 검수(3·4단계). LLM 0콜. 사전 기록: docs/prereg/2026-11-30-step3-4-generate-verify.md

- 프로필: 사람별 확인 항목(`h1_final`)을 `measure_by`대로 채운다. 코드 항목은 여기서 재고, LLM 항목은 호출 쪽이 LLM 판단을 넘긴다.
- 생성 지시: 숫자 목표가 아니라 판단 틀(`scale`)의 말로 그 사람의 값을 적는다.
- 검수: 다 쓴 글을 같은 틀로 다시 재서 지켜짐 / 안 지켜짐 / 과장 / 자리 없음을 낸다. 기준은 그 사람 실제 글의 범위다.
"""
from __future__ import annotations

import re
import statistics as st
from collections import Counter

# 코드로 재는 항목: (종류, 추출 키, 비율일 때 세는 선택지)
CODE_ITEMS = {
    "P1-01": ("share", "A05", "준말"), "P1-03": ("share", "A28", "준말"), "P1-02": ("share", "A25", "준말"),
    "P3-01": ("share", "A10", "찍음"), "P3-02": ("share", "A09", "찍음"),
    "D1-01": ("choice", "A01", None), "D1-02": ("choice", "A02", None), "D1-03": ("choice", "A03", None),
    "T1-01": ("choice", "A24", None), "T1-03": ("choice", "A23", None),
    "S2-03": ("rate", "R.len_mean", None), "Q1-03": ("rate", "Q.quote_per_sent", None), "T3-01": ("rate", "M.question_ratio", None),
}
SHARE_PAD = 0.10   # 비율 범위 여유
RATE_PAD = 0.25    # 수치 범위 여유(장르 표준편차 단위)
MIN_SITES = 3


def use_code(it: dict) -> bool:
    if it["id"] in CODE_ITEMS and (it.get("h1_final") or {}).get("measure_by") in ("코드", "코드·LLM 둘 다"):
        return True
    cm = it.get("code_measure") or {}
    return bool(cm.get("validated")) and cm.get("kind") == "rate"  # 2단계 자료로 검증한 LLM 항목 측정기


def _spec(it: dict):
    if it["id"] in CODE_ITEMS:
        return CODE_ITEMS[it["id"]]
    return ("rate", it["code_measure"]["key"], None)


def consensus(a: dict | None, b: dict | None, scale: dict) -> dict | None:
    """두 판독자(Sol·네온)의 판단을 합친다. 척도는 1 이내면 평균, 선택은 같으면 그 값. 갈리면 None(판독 갈림)."""
    def val(x):
        if not x or x.get("불가") or x.get("값") in (None, ""):
            return None
        if scale["유형"] == "척도":
            try:
                return float(x["값"])
            except (TypeError, ValueError):
                return None
        return str(x["값"]).strip()
    va, vb = val(a), val(b)
    if va is None or vb is None:
        return None
    if scale["유형"] == "척도":
        if abs(va - vb) > 1:
            return None
        ev = [e for e in ((a.get("근거") or []) + (b.get("근거") or [])) if isinstance(e, str)]
        return {"값": (va + vb) / 2, "근거": ev[:2]}
    return {"값": va, "근거": [e for e in ((a.get("근거") or []) + (b.get("근거") or [])) if isinstance(e, str)][:2]} if va == vb else None


def _scale_words(scale: dict, v: float) -> str:
    if v >= 4.5:
        return scale["5"]
    if v >= 3.5:
        return "대체로 " + scale["5"]
    if v <= 1.5:
        return scale["1"]
    if v <= 2.5:
        return "대체로 " + scale["1"]
    return "이 장르의 보통 필자와 비슷하다"


def _share_to_scale(p: float) -> float:
    return 1 + 4 * p  # 0 → 1, 1 → 5 (척도 5쪽이 '세는 선택지'인 항목)


def code_entry(it: dict, extracts: list[dict], norm: dict) -> dict:
    kind, key, var = _spec(it)
    sc = it["scale"]
    if kind == "share":
        per = [x["A"].get(key, Counter()) for x in extracts]
        tot = Counter()
        for c in per:
            tot.update(c)
        n = sum(tot.values())
        if n < MIN_SITES:
            return {"id": it["id"], "status": "모름", "n": n}
        p = tot[var] / n
        docs = [c[var] / sum(c.values()) for c in per if sum(c.values())]
        g = Counter(norm["A"].get(key, {}))
        gp = g[var] / sum(g.values()) if g else None
        return {"id": it["id"], "kind": kind, "key": key, "var": var, "value": round(p, 3), "n": n, "genre": round(gp, 3) if gp is not None else None,
                "band": [max(0.0, min(docs) - SHARE_PAD), min(1.0, max(docs) + SHARE_PAD)], "text": _scale_words(sc, _share_to_scale(p))}
    if kind == "choice":
        tot = Counter()
        for x in extracts:
            tot.update(x["A"].get(key, Counter()))
        n = sum(tot.values())
        if n < MIN_SITES:
            return {"id": it["id"], "status": "모름", "n": n}
        top, k = tot.most_common(1)[0]
        others = [u for u, _ in tot.most_common()[1:3]]
        mixed = k / n < 0.6
        text = (f"'{top}' 쪽을 주로 쓰되 " + "·".join(f"'{u}'" for u in others) + "도 섞는다") if mixed and others else f"'{top}' 쪽을 쓴다"
        g = Counter(norm["A"].get(key, {}))
        gs = g[top] / sum(g.values()) if g else None  # 장르에서 같은 선택지의 비율(두드러짐 계산용)
        return {"id": it["id"], "kind": kind, "key": key, "value": top, "share": round(k / n, 3), "used": sorted(tot), "mixed": mixed, "n": n,
                "genre_share": round(gs, 3) if gs is not None else None, "text": text}
    vals = [x["C"].get(key) for x in extracts if x["C"].get(key) is not None]
    if not vals or key not in norm["C"]:
        return {"id": it["id"], "status": "모름", "n": len(vals)}
    mu, sd = norm["C"][key]["mean"], norm["C"][key]["sd"]
    m = st.fmean(vals)
    z = (m - mu) / sd
    return {"id": it["id"], "kind": kind, "key": key, "value": round(m, 3), "genre": round(mu, 3), "z": round(z, 2), "n": len(vals),
            "band": [min(vals) - RATE_PAD * sd, max(vals) + RATE_PAD * sd], "text": _scale_words(sc, 3 + max(-2, min(2, z)))}


def llm_entry(it: dict, x: dict | None, texts: list[str]) -> dict:
    """LLM 판단 하나 → 프로필 항목. 근거 구절이 원문에 없으면 '모름'."""
    if not x or x.get("불가") or x.get("값") in (None, ""):
        return {"id": it["id"], "status": "모름"}
    body = re.sub(r"\s", "", " ".join(texts))
    ev = [e for e in (x.get("근거") or []) if isinstance(e, str) and re.sub(r"\s", "", e)]
    if not ev or not all(re.sub(r"\s", "", e) in body for e in ev):
        return {"id": it["id"], "status": "모름", "why": "근거 확인 실패"}
    sc = it["scale"]
    if sc["유형"] == "척도":
        try:
            v = float(x["값"])
        except (TypeError, ValueError):
            return {"id": it["id"], "status": "모름"}
        return {"id": it["id"], "kind": "llm_scale", "value": v, "text": _scale_words(sc, v), "evidence": ev}
    return {"id": it["id"], "kind": "llm_choice", "value": str(x["값"]).strip(), "text": f"'{str(x['값']).strip()}'", "evidence": ev}


def strength(e: dict) -> float:
    """그 사람이 장르 보통과 얼마나 다른가(1 ≈ 뚜렷함). 생성 지시를 두드러진 항목으로 줄일 때 쓴다(2026-12-01)."""
    k = e.get("kind")
    if k == "share":
        return abs(e["value"] - e["genre"]) / 0.25 if e.get("genre") is not None else 0.5
    if k == "choice":
        return max(0.0, e["share"] - e["genre_share"]) / 0.25 if e.get("genre_share") is not None else 0.5
    if k == "rate":
        return abs(e["z"]) / 1.5
    if k == "llm_scale":
        return abs(e["value"] - 3) / 1.5
    if k == "llm_choice":
        return 0.6  # 장르 기준이 없어 중간으로 둔다
    return 0.0


def rewritable(it: dict) -> bool:
    """고쳐 쓰기(내용 그대로)에서 다룰 항목인가. 내용 결부 항목은 초안을 따른다(레지스트리 2.2.0, 2026-12-02)."""
    return it.get("rewrite_scope") != "내용 결부"


def instructions(profile: list[dict], items: dict[str, dict], k: int | None = None, rewrite: bool = False) -> str:
    """생성 지시: 그 사람이 보통과 다른 항목만, 판단 틀의 말로. k가 있으면 가장 두드러진 k개만(5단계 예비: 지시 19~23줄이 너무 많았다).
    rewrite=True면 내용 결부 항목을 뺀다(고쳐 쓰기 기본 장면)."""
    cand = []
    for i, e in enumerate(profile):
        if e.get("status") == "모름" or (rewrite and not rewritable(items[e["id"]])):
            continue
        if "보통 필자와 비슷하다" in e.get("text", "") or e.get("kind") == "llm_choice" and e["value"] == "섞음":
            continue
        cand.append((-strength(e), i, f"- {items[e['id']]['name']}: {e['text']}"))
    if k is not None:
        cand = sorted(cand)[:k]
        cand.sort(key=lambda c: c[1])  # 고른 뒤에는 택소노미 순서로
    return "\n".join(c[2] for c in cand)


def check_code(e: dict, out_x: dict) -> str:
    if e.get("status") == "모름":
        return "판단 안 함"
    kind, key = e["kind"], e["key"]
    if kind == "share":
        c = out_x["A"].get(key, Counter())
        n = sum(c.values())
        if not n:
            return "자리 없음"
        p = c[e["var"]] / n
        lo, hi = e["band"]
        if lo <= p <= hi:
            return "지켜짐"
        if e["genre"] is not None and abs(p - e["genre"]) > abs(e["value"] - e["genre"]) and (p - e["genre"]) * (e["value"] - e["genre"]) > 0:
            return "과장"
        return "안 지켜짐"
    if kind == "choice":
        c = out_x["A"].get(key, Counter())
        if not c:
            return "자리 없음"
        top = c.most_common(1)[0][0]
        if e["mixed"]:
            return "지켜짐" if set(c) <= set(e["used"]) or top == e["value"] else "안 지켜짐"
        return "지켜짐" if top == e["value"] else "안 지켜짐"
    v = out_x["C"].get(key)
    if v is None:
        return "자리 없음"
    lo, hi = e["band"]
    if lo <= v <= hi:
        return "지켜짐"
    if abs(v - e["genre"]) > abs(e["value"] - e["genre"]) and (v - e["genre"]) * (e["value"] - e["genre"]) > 0:
        return "과장"
    return "안 지켜짐"


def check_llm(e: dict, out: dict | None, scale: dict) -> str:
    if e.get("status") == "모름":
        return "판단 안 함"
    if not out or out.get("불가") or out.get("값") in (None, ""):
        return "자리 없음"
    if e["kind"] == "llm_scale":
        try:
            v = float(out["값"])
        except (TypeError, ValueError):
            return "자리 없음"
        if abs(v - e["value"]) <= 1:
            return "지켜짐"
        return "과장" if (v - 3) * (e["value"] - 3) > 0 and abs(v - 3) > abs(e["value"] - 3) else "안 지켜짐"
    return "지켜짐" if str(out["값"]).strip() == e["value"] or e["value"] == "섞음" else "안 지켜짐"


# ───────────── LLM 항목을 코드로 세는 측정기(설계 마무리, 2026-12-01) ─────────────
# 2단계 자료로 LLM 판단과의 일치·장르 안 일관성을 확인한 것만 검수에 쓴다(tools/experiments/step3_measures.py).

_HEDGE = re.compile(r"(?<=\S) 수 있|것 같|듯하|듯싶|(?:으)?로 보인|로 여겨|지도 모르|ㄹ지도|가능성이|어느 정도|다소 |비교적|편이다|아마 |듯이 보")
_EMO = re.compile(r"안타깝|아쉽|다행|기쁘|기뻤|놀랍|놀라|씁쓸|반갑|고맙|감사|부끄럽|뿌듯|설레|행복|슬프|슬펐|화가|걱정|두렵|그립|속상|흐뭇|감동|짜증|억울|답답")
_COLLOQ = re.compile(r"(?<![가-힣])(?:좀|되게|진짜|엄청|그냥|막|근데|그래도|되게|확|딱|꽤나)(?![가-힣])|거든|잖아|더라|걸요|네요|군요")
_SPEECH_AFTER = re.compile(r"^(?:라고|라며|고|며|하고|하며|라는|이라)")


def extra_metrics(text: str) -> dict:
    """문서 하나 → LLM 항목용 코드 측정. 인용 안쪽은 가린다(남의 말)."""
    from .ingest import blocks, mask_quotes, normalize, split_front_matter
    from .measure_ko import ending_class, split_sentences
    _, body = split_front_matter(normalize(text))
    masked, _ = mask_quotes(body)
    sents = [s for b in blocks(masked) if b.kind == "prose" for s in split_sentences(b.text) if s.strip()]
    n = len(sents) or 1
    joined = " ".join(sents)
    aux = sum(joined.count(c) for c in ("…", "—", "―", "–")) + joined.count("...") + len(re.findall(r"[가-힣]\s?:\s", joined)) + len(re.findall(r"[가-힣A-Za-z0-9]·[가-힣A-Za-z0-9]", joined))
    emph = len(re.findall(r"[‘'][^‘’'\n]{1,15}[’']", body))
    for m in re.finditer(r"“([^“”\n]{1,8})”([가-힣]{0,2})", body):
        if not _SPEECH_AFTER.match(m.group(2)):
            emph += 1
    past = pres = 0
    for s in sents:
        reg, sub = ending_class(s)
        if reg == "plain" and sub == "past":
            past += 1
        elif reg == "plain" and sub == "present_nda":
            pres += 1
    lists = Counter({"가운뎃점": len(re.findall(r"[가-힣A-Za-z0-9]·[가-힣A-Za-z0-9]", joined)),
                     "빗금": len(re.findall(r"[가-힣]/[가-힣]", joined)),
                     "쉼표": len(re.findall(r"[가-힣]{1,8}, [가-힣]{1,8}, [가-힣]{1,8}", joined)) + len(re.findall(r"[가-힣]{1,8}, [가-힣]{1,8}(?:와|과|및|등)", joined))})
    gloss = Counter({"한국어 표기에 원어 또는 약어 괄호 병기": len(re.findall(r"[가-힣]\s?\([A-Za-z][A-Za-z .&-]*\)", body)),
                     "영문 표기에 한국어 풀이 괄호 병기": len(re.findall(r"[A-Za-z]{2,}\s?\([가-힣][^()]{0,20}\)", body)),
                     "영문 약어 단독": len(re.findall(r"(?<![(A-Za-z])[A-Z]{2,}(?![A-Za-z)])(?!\s?\()", re.sub(r"\([^()]*\)", "(·)", body)))})
    paras = []  # 문단 = 빈 줄이 아닌 줄. 문장 끝맺음이 없는 줄(소제목 등)은 뺀다(S3-02, 2026-12-01)
    for ln in masked.split("\n"):
        ln = ln.strip()
        if ln and not ln.startswith(("#", "|", ">")):
            ss = [s for s in split_sentences(ln) if s.strip()]
            if any(re.search(r"[.!?]['\"”’)]*$", s.strip()) for s in ss):
                paras.append(len(ss))
    return {"X.sent_per_para": sum(paras) / len(paras) if paras else None,
            "X.single_para_share": sum(1 for k in paras if k == 1) / len(paras) if paras else None,
            "X.auxpunct_per_sent": aux / n, "X.emph_quote_per_sent": emph / n,
            "X.present_share": pres / (past + pres) if past + pres else None, "X.hedge_per_sent": len(_HEDGE.findall(joined)) / n,
            "X.emotion_per_sent": (len(_EMO.findall(joined)) + joined.count("!")) / n, "X.colloq_per_sent": len(_COLLOQ.findall(joined)) / n,
            "_lists": lists, "_gloss": gloss}


EXTRA_ITEMS = {  # 항목 ID → (종류, 키). 척도 5쪽이 '많음'인 방향
    "P4-03": ("rate", "X.auxpunct_per_sent"), "P4-05": ("rate", "X.emph_quote_per_sent"), "G3-07": ("rate", "X.present_share"),
    "T2-02": ("rate", "X.hedge_per_sent"), "T3-04": ("rate", "X.emotion_per_sent"), "L1-03": ("rate", "X.colloq_per_sent"),
    "P4-04": ("choice", "_lists"), "P5-03": ("choice", "_gloss"),
}


# ───────────── 문단 길이 최소 교정(S3-02, LLM 0콜, 2026-12-02) ─────────────
# 사전 기록: docs/prereg/2026-12-02-parafix-reader-noise.md
# 11-28 전체 재배열은 판정관이 '기계적'이라 해 껐다. 여기서는 범위를 벗어났을 때만, 한 곳씩, 가장 덜 어색한 자리를 고친다.

def fix_paragraphs(text: str, entry: dict, max_ops: int = 12) -> tuple[str, int]:
    """문단당 문장 수가 그 사람 범위(entry['band'])를 벗어나면 문단 경계만 최소로 옮긴다. 반환: (글, 고친 자리 수). 글자는 그대로다."""
    from . import surface_ko as SK
    if not entry or entry.get("status") == "모름" or entry.get("key") != "X.sent_per_para":
        return text, 0
    lo, hi = entry["band"]
    cur = lambda t: extra_metrics(t)["X.sent_per_para"]  # noqa: E731  검수와 같은 잣대로 잰다
    paras = [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    ops = 0

    def join(ps):
        return "\n\n".join(ps) + "\n"

    def coh(a: str, b: str) -> float:
        x, y = SK._bigr(a), SK._bigr(b)
        return 2 * len(x & y) / (len(x) + len(y)) if x and y else 0.0

    while ops < max_ops:
        v = cur(join(paras))
        if v is None or lo <= v <= hi:
            break
        best = None
        if v > hi:  # 문단이 길다 → 가장 긴 본문 문단을 덜 이어지는 자리에서 나눈다
            for k, p in enumerate(paras):
                if not SK._is_body(p):
                    continue
                ss = [x for x in SK._SENT.split(p) if x]
                for i in range(len(ss) - 1):
                    if not SK._cut_ok(ss, i):
                        continue
                    c = coh(" ".join(ss[max(0, i - 1):i + 1]), " ".join(ss[i + 1:i + 3])) - 0.05 * len(ss)
                    if best is None or c < best[0]:
                        best = (c, "split", k, i, ss)
        else:  # 문단이 짧다 → 이웃한 두 본문 문단 가운데 가장 이어지는 쌍을 합친다
            for k in range(len(paras) - 1):
                if SK._is_body(paras[k]) and SK._is_body(paras[k + 1]):
                    c = -coh(paras[k], paras[k + 1])
                    if best is None or c < best[0]:
                        best = (c, "merge", k, None, None)
        if best is None:
            break
        _, op, k, i, ss = best
        if op == "split":
            paras[k:k + 1] = [" ".join(ss[:i + 1]), " ".join(ss[i + 1:])]
        else:
            paras[k:k + 2] = [paras[k] + " " + paras[k + 1]]
        ops += 1
    out = join(paras) if ops else text
    assert re.sub(r"\s", "", out) == re.sub(r"\s", "", text), "문단 교정이 글자를 바꿨다"
    return out, ops
