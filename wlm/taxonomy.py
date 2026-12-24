"""택소노미 레지스트리 (taxonomy/*.json). 설계 §5.1.

X-Ray, 생성 지시, 교정이 모두 이 레지스트리에서 항목 정의를 읽는다. 코드에 항목 이름이나 단위를 따로 적지 않는다.
- ID는 언어 공통 개념 ID이고 append-only다(taxonomy/ids.lock).
- 측정 정의(어떤 카운터 출력인지, 단위, 묘사, 지시문)는 언어별 파일(items.<lang>.json)에 둔다.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

DIR = Path(__file__).resolve().parents[1] / "taxonomy"
UNIT_KO = {"ratio": "%", "eojeol": "어절", "per_sentence": "문장당", "per_paragraph": "문단당",
           "per_1k_eojeol": "1천 어절당", "times": "배", "cv": "", "sentences": "문장", "count": "회"}


@lru_cache(maxsize=None)
def load(lang: str = "ko") -> dict:
    return json.loads((DIR / f"items.{lang}.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def axes() -> dict:
    return {a["code"]: a for a in json.loads((DIR / "axes.json").read_text(encoding="utf-8"))["axes"]}


@lru_cache(maxsize=None)
def dimensions() -> dict:
    """기능 차원·묶음, 변이 유형, 쓰임 정의 (taxonomy/dimensions.json, v0.2)."""
    return json.loads((DIR / "dimensions.json").read_text(encoding="utf-8"))


def by_use(use: str, lang: str = "ko") -> list[dict]:
    """쓰임(fingerprint·xray·code_edit·llm_plan·genre_norm)으로 항목을 고른다. 합쳐진 항목은 뺀다."""
    return [it for it in items(lang) if use in it["use"] and not it.get("merged_into")]


def items(lang: str = "ko") -> list[dict]:
    return load(lang)["items"]


def measured(lang: str = "ko", domain: str | None = None) -> dict[str, dict]:
    """수치 카운터가 있는 항목만 {카운터 키: 항목}. domain을 주면 그 영역에서 의미 있는 항목만."""
    out = {}
    for it in items(lang):
        m = it["measure"]
        if m["output"] != "number" or not m["key"]:
            continue
        if domain and "all" not in it["domains"] and domain not in it["domains"]:
            continue
        out[m["key"]] = it
    return out


def labels(lang: str = "ko", domain: str | None = None) -> dict[str, tuple[str, str, str, str]]:
    """{카운터 키: (이름, 표시 단위, 높을 때 묘사, 낮을 때 묘사)}. 레지스트리 순서를 지킨다."""
    unit = UNIT_KO if lang == "ko" else {}
    return {k: (it["name"], unit.get(it["measure"]["unit"], it["measure"]["unit"] or ""),
                it["describe"]["hi"], it["describe"]["lo"])
            for k, it in measured(lang, domain).items()}


def id_of(key: str, lang: str = "ko") -> str | None:
    it = measured(lang).get(key)
    return it["id"] if it else None


def locked_ids() -> list[str]:
    lines = (DIR / "ids.lock").read_text(encoding="utf-8").splitlines()
    return [ln.split("\t", 1)[0] for ln in lines if ln and not ln.startswith("#")]
