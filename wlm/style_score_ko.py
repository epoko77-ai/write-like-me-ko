"""문체 판별 점수 (ko-score-0.1). 방법론 v1 §3.1~3.2: 같은 초안에서 나온 후보들을 그 필자 쪽으로 줄 세운다. LLM 0콜.

묶음(bundle)
- H1·H2·H3: 습관 분포(wlm/habit_ko.py, ko-habit-0.1). 여는 말, 어절 끝 음절, 어절 안 바이그램.
- DET: 택소노미 v0.2 새 검출기(wlm/detect_ko.py, ko-detect-0.1). T1b를 통과한 하위형만 쓴다(det_keys로 고른다).
- ITEM: 택소노미에서 쓰임이 fingerprint이고 수치 측정기가 있는 항목(wlm/measure_ko.py).
각 묶음은 장르 규범의 μ·σ로 z를 만들고, 필자 프로필(문서별 z 평균)과 대상 글의 거리를 잰다.
- 주 거리는 Cosine Delta(1 − cos, Evert 2017)다(0.2). Burrows Delta(|Δz| 평균)도 함께 낸다(0.1의 주 거리).
- 후보 줄 세우기는 묶음별 순위를 같은 무게로 평균한다(rank_combine). 묶음 가중치는 맞추지 않는다(v0.1).
"""
from __future__ import annotations

import math
import statistics
from collections import Counter

from wlm import detect_ko as D
from wlm import habit_ko as H
from wlm import taxonomy as T
from wlm.ingest import blocks, normalize, split_front_matter
from wlm.measure_ko import measure_doc, split_sentences

SPEC = "ko-score-0.2"  # 0.2: 주 거리 Cosine Delta(docs/prereg/2026-11-29-g0-g1-scorer.md r2)
BUNDLES = ("H1", "H2", "H3", "DET", "ITEM")
PRIMARY = tuple(b + "_cos" for b in BUNDLES)  # rank_combine에 넘기는 주 점수 묶음
BURROWS = BUNDLES  # 0.1 주 점수(보조로 남긴다)
CONN_GROUPS = ("나열", "대조", "인과", "조건", "목적")
SLOTS = ("연결어미", "접속부사", "주제어")
ALL_DET = tuple([f"f8.{g}" for g in CONN_GROUPS] + ["f9.rate", "f10.adn", "f10.ui", "o11.것", "o11.수"]
                + [f"o12.{s}" for s in SLOTS] + ["m11.rate", "f3.rate"])


def _sentences(text: str) -> list[str]:
    _, body = split_front_matter(normalize(text))
    return [s for b in blocks(body) if b.kind == "prose" for s in split_sentences(b.text) if s.strip()]


def det_features(text: str, allow: dict | None = None) -> dict[str, float | None]:
    """새 검출기 특징. 분모가 0이면 None(관찰 0과 결측을 가른다).

    allow: {"m11": 셀 추측 꼴 집합, "f3": 셀 접속부사 의미군 집합}. 없으면 모두 센다(T1b 통과분만 넘긴다).
    """
    allow = allow or {}
    sents = _sentences(text)
    conn, slot_n, slot_c, o11_n, o11_a = Counter(), Counter(), Counter(), Counter(), Counter()
    n_eoj = n_conn = n_adn = n_ui = n_hedge = n_conj = 0
    for s in sents:
        n_eoj += len(D.eojeols(s))
        for _, g, _ in D.connectives(s):
            conn[g] += 1
            n_conn += 1
        for _, kind in D.noun_phrase_marks(s):
            if kind == "관형":
                n_adn += 1
            else:
                n_ui += 1
        for _, kind, attached in D.bound_constructions(s):
            o11_n[kind] += 1
            o11_a[kind] += attached
        for _, slot, comma in D.comma_slots(s):
            slot_n[slot] += 1
            slot_c[slot] += comma
        h = D.hedge_final(s)
        n_hedge += h is not None and ("m11" not in allow or h in allow["m11"])
        c = D.conj_adverb(s)
        n_conj += c is not None and ("f3" not in allow or c[1] in allow["f3"])
    ns = len(sents)
    f = {f"f8.{g}": (conn[g] / n_conn if n_conn else None) for g in CONN_GROUPS}
    f["f9.rate"] = n_conn / ns if ns else None
    f["f10.adn"] = n_adn / n_eoj if n_eoj else None
    f["f10.ui"] = n_ui / n_eoj if n_eoj else None
    for k in ("것", "수"):
        f[f"o11.{k}"] = o11_a[k] / o11_n[k] if o11_n[k] else None
    for s in SLOTS:
        f[f"o12.{s}"] = slot_c[s] / slot_n[s] if slot_n[s] else None
    f["m11.rate"] = n_hedge / ns if ns else None
    f["f3.rate"] = n_conj / ns if ns else None
    return f


def item_keys() -> list[str]:
    return [it["measure"]["key"] for it in T.by_use("fingerprint")
            if it["measure"]["output"] == "number" and it["measure"]["key"] and not it["measure"]["key"].startswith("habit.")]


def item_features(text: str) -> dict[str, float | None]:
    _, body = split_front_matter(normalize(text))
    out = measure_doc(blocks(body))
    return {k: (float(out[k]) if isinstance(out.get(k), (int, float)) and not isinstance(out.get(k), bool) else None)
            for k in item_keys()}


def doc_features(text: str, det_keys: tuple[str, ...] = ALL_DET, allow: dict | None = None) -> dict[str, dict[str, float | None]]:
    """문서 한 편의 묶음별 특징값(H는 상대빈도)."""
    hc = H.count_doc(text)
    out = {}
    for fam in ("H1", "H2", "H3"):
        ev, den = hc[fam]
        out[fam] = {"__den__": den, "__ev__": ev}
    d = det_features(text, allow)
    out["DET"] = {k: d[k] for k in det_keys}
    out["ITEM"] = item_features(text)
    return out


def build_norm(texts: list[str], det_keys: tuple[str, ...] = ALL_DET, feats: list[dict] | None = None,
               allow: dict | None = None) -> dict:
    """규범 문서들로 묶음별 μ·σ. H는 ko-habit-0.1과 같은 어휘 선택(총빈도 상위 N)."""
    feats = feats if feats is not None else [doc_features(t, det_keys, allow) for t in texts]
    norm = {"spec": SPEC, "det_keys": list(det_keys), "allow": {k: sorted(v) for k, v in (allow or {}).items()},
            "n_docs": len(feats), "bundles": {}}
    for fam, size in H.VOCAB_SIZE.items():
        rows = [f[fam] for f in feats if f[fam]["__den__"]]
        tot = Counter()
        for r in rows:
            tot.update(r["__ev__"])
        keys = sorted(tot, key=lambda k: (-tot[k], k))[:size]
        norm["bundles"][fam] = _scales({k: [r["__ev__"][k] / r["__den__"] for r in rows] for k in keys})
    for b in ("DET", "ITEM"):
        keys = sorted({k for f in feats for k in f[b]})
        norm["bundles"][b] = _scales({k: [f[b][k] for f in feats if f[b].get(k) is not None] for k in keys})
    return norm


def _scales(values: dict[str, list[float]]) -> dict[str, dict]:
    out = {}
    for k, v in values.items():
        if len(v) >= 3:
            sd = statistics.pstdev(v)
            if sd > 1e-12:
                out[k] = {"mu": statistics.fmean(v), "sigma": sd}
    return out


def z_vector(f: dict, norm: dict) -> dict[str, dict[str, float]]:
    out = {}
    for b, scales in norm["bundles"].items():
        fb = f[b]
        z = {}
        if b in H.VOCAB_SIZE:
            den = fb["__den__"]
            if den:
                z = {k: (fb["__ev__"][k] / den - s["mu"]) / s["sigma"] for k, s in scales.items()}
        else:
            z = {k: (fb[k] - s["mu"]) / s["sigma"] for k, s in scales.items() if fb.get(k) is not None}
        out[b] = z
    return out


def build_profile(texts: list[str], norm: dict, feats: list[dict] | None = None) -> dict:
    """필자 문서별 z를 같은 무게로 평균한다. 특징마다 정의된 문서 수(n)를 함께 둔다."""
    feats = feats if feats is not None else [doc_features(t, tuple(norm["det_keys"]), _allow(norm)) for t in texts]
    zs = [z_vector(f, norm) for f in feats]
    prof = {"spec": SPEC, "n_docs": len(zs), "bundles": {}}
    for b in norm["bundles"]:
        keys = {k for z in zs for k in z[b]}
        prof["bundles"][b] = {k: statistics.fmean([z[b][k] for z in zs if k in z[b]]) for k in keys}
    return prof


def _allow(norm: dict) -> dict:
    return {k: set(v) for k, v in norm.get("allow", {}).items()}


def features_for(text: str, norm: dict) -> dict:
    """규범과 같은 설정(det_keys·allow)으로 특징을 잰다."""
    return doc_features(text, tuple(norm["det_keys"]), _allow(norm))


def usable(f: dict) -> bool:
    """한국어 산문으로 잴 수 있는 글인가(H1·H2 분모가 있다). 영문 글·빈 글은 비교 집합에서 뺀다.

    G1-C에서 영문 보고서·빈 문서가 섞이자, 값이 없는 묶음이 비교 집합 전체에서 빠졌다(prereg r2 결과).
    """
    return bool(f["H1"]["__den__"]) and bool(f["H2"]["__den__"])


def distance(profile: dict, f: dict, norm: dict) -> dict[str, float | None]:
    """묶음별 Burrows Delta와 Cosine Delta. 공통 특징이 없으면 None."""
    z = z_vector(f, norm)
    out = {}
    for b, pz in profile["bundles"].items():
        keys = [k for k in z[b] if k in pz]
        if not keys:
            out[b] = out[b + "_cos"] = None
            continue
        out[b] = statistics.fmean(abs(z[b][k] - pz[k]) for k in keys)
        dot = sum(z[b][k] * pz[k] for k in keys)
        na, nb = math.sqrt(sum(z[b][k] ** 2 for k in keys)), math.sqrt(sum(pz[k] ** 2 for k in keys))
        out[b + "_cos"] = 1 - dot / (na * nb) if na and nb else None
    return out


def rank_combine(dists: list[dict], bundles: tuple[str, ...] = BUNDLES) -> list[float]:
    """후보별 묶음 거리 → 묶음마다 순위(작을수록 그 필자 같음, 동률은 평균 순위)를 매기고 같은 무게로 평균."""
    n = len(dists)
    total, used = [0.0] * n, [0] * n
    for b in bundles:
        vals = [(d.get(b), i) for i, d in enumerate(dists)]
        if any(v is None for v, _ in vals):
            continue
        order = sorted(vals)
        ranks = [0.0] * n
        j = 0
        while j < n:
            k = j
            while k + 1 < n and order[k + 1][0] == order[j][0]:
                k += 1
            for m in range(j, k + 1):
                ranks[order[m][1]] = (j + k) / 2 + 1
            j = k + 1
        for i in range(n):
            total[i] += ranks[i]
            used[i] += 1
    return [total[i] / used[i] if used[i] else float("nan") for i in range(n)]
