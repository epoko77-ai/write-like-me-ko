"""한국어 습관 분포 측정기. 명세 ko-habit-0.1의 H1·H2·H3를 문서 단위로 잰다."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import statistics
from collections import Counter
from collections.abc import Iterable, Iterator
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import NamedTuple

from .habit_lists_ko import OPENER_LIST_VERSION, is_opener
from .ingest import blocks, decode, normalize, split_front_matter
from .measure_ko import split_sentences

SPEC = "ko-habit-0.1"
VOCAB_SIZE = {"H1": 30, "H2": 40, "H3": 300}
SAMPLE_MIN = {"H1": 150, "H2": 1500, "H3": 5000}
OPEN = "\"'“‘([「『"
CLOSE = ".,!?…。:;\"'”’)]」』"
# 한 음절씩 시작점을 옮겨 '가나다'에서 '가나'와 '나다'를 모두 센다.
BIGRAM = re.compile(r"(?=([가-힣]{2}))")


class FamilyCounts(NamedTuple):
    """문서 한 편에서 한 묶음의 사건 빈도와 상대빈도 분모."""

    events: Counter[str]
    denominator: int


def count_doc(text: str) -> dict[str, FamilyCounts]:
    """산문만 세며, 분모 0을 보존해 관찰된 빈도 0과 결측을 구분한다."""
    _, body = split_front_matter(normalize(text))
    openers, endings, bigrams = Counter(), Counter(), Counter()
    n_sentences = 0
    for block in blocks(body):
        if block.kind != "prose":
            continue
        for sentence in split_sentences(block.text):
            stripped = (token.lstrip(OPEN).rstrip(CLOSE) for token in sentence.split())
            words = [word for word in stripped if word]
            if len(words) >= 2:
                n_sentences += 1
                if is_opener(words[0]):
                    openers[words[0]] += 1
            for word in words[:-1]:
                if "가" <= word[-1] <= "힣":
                    endings[word[-1]] += 1
            for word in words:
                bigrams.update(BIGRAM.findall(word))
    return {
        "H1": FamilyCounts(openers, n_sentences),
        "H2": FamilyCounts(endings, endings.total()),
        "H3": FamilyCounts(bigrams, bigrams.total()),
    }


def build_norm(texts: Iterable[str], genre: str, source: str) -> dict:
    """규범 문서들의 총 사건 빈도로 어휘를 고르고 문서별 상대빈도로 μ·σ를 구한다."""
    documents = [count_doc(text) for text in texts]
    if not documents:
        raise ValueError("규범을 만들 입력 문서가 없습니다.")
    families = {}
    for family, size in VOCAB_SIZE.items():
        samples = [doc[family] for doc in documents if doc[family].denominator]
        totals = Counter()
        for sample in samples:
            totals.update(sample.events)
        ranked = sorted(totals, key=lambda key: (-totals[key], key))
        features = {}
        for key in ranked[:size]:
            values = [sample.events[key] / sample.denominator for sample in samples]
            sigma = statistics.pstdev(values)
            if sigma > 1e-12:
                features[key] = {"mu": statistics.fmean(values), "sigma": sigma}
        families[family] = {"n_docs": len(samples), "features": features}
    return {
        "spec": SPEC, "opener_list_version": OPENER_LIST_VERSION, "lang": "ko",
        "genre": genre, "source": source, "n_docs": len(documents), "families": families,
    }


def _norm_id(norm: dict) -> str:
    """파일을 옮겨도 장르·어휘·표준화 기준이 같은지 확인할 수 있는 식별자."""
    if norm["spec"] != SPEC or norm["opener_list_version"] != OPENER_LIST_VERSION:
        raise ValueError("규범의 측정기 또는 기능형 목록 버전이 다릅니다.")
    scales = {family: norm["families"][family]["features"] for family in VOCAB_SIZE}
    basis = [SPEC, OPENER_LIST_VERSION, norm["genre"], scales]
    data = json.dumps(basis, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _z_vector(sample: FamilyCounts, features: dict) -> dict[str, float]:
    if not sample.denominator:
        return {}
    return {
        key: (sample.events[key] / sample.denominator - scale["mu"]) / scale["sigma"]
        for key, scale in features.items()
    }


def build_profile(texts: Iterable[str], norm: dict, norm_path: str | Path | None = None) -> dict:
    """저자 문서별 z를 같은 비중으로 평균해 X-Ray의 habit 필드를 반환한다."""
    norm_id = _norm_id(norm)
    vectors = {family: [] for family in VOCAB_SIZE}
    denominators = dict.fromkeys(VOCAB_SIZE, 0)
    for text in texts:
        for family, sample in count_doc(text).items():
            if sample.denominator:
                denominators[family] += sample.denominator
                vectors[family].append(_z_vector(sample, norm["families"][family]["features"]))

    families = {}
    for family, rows in vectors.items():
        z = {}
        if rows:
            for key in rows[0]:
                z[key] = statistics.fmean(row[key] for row in rows)
        ranked = sorted(z, key=lambda key: (-z[key], key))
        families[family] = {
            "n_docs": len(rows), "denominator": denominators[family],
            "low_sample": denominators[family] < SAMPLE_MIN[family],
            "top": [[key, z[key]] for key in ranked[:10]], "z": z,
        }
    habit = {
        "spec": SPEC, "use": "measure_only",
        "norm": str(norm_path) if norm_path is not None else None,
        "norm_id": norm_id, "families": families,
    }
    return {"habit": habit}


def distance(profile: dict, doc_text: str, norm: dict) -> dict:
    """공통 특징의 Burrows Delta와 대상 문서의 묶음별 분모(n)를 반환한다."""
    habit = profile["habit"]
    if _norm_id(norm) != habit["norm_id"]:
        raise ValueError("프로필과 대상 문서의 규범이 다릅니다.")
    doc = count_doc(doc_text)
    result = {}
    for family, sample in doc.items():
        target = _z_vector(sample, norm["families"][family]["features"])
        author = habit["families"][family]["z"]
        differences = [abs(z - author[key]) for key, z in target.items() if author.get(key) is not None]
        result[family] = statistics.fmean(differences) if differences else None
    result["n"] = {family: sample.denominator for family, sample in doc.items()}
    return result


def _read_docs(path: Path) -> Iterator[str]:
    """디렉터리 바로 아래의 문서 또는 JSONL의 각 text를 한 편씩 읽는다."""
    if path.is_dir():
        for entry in sorted(path.iterdir()):
            if entry.suffix.lower() in {".txt", ".md"} and entry.is_file():
                yield decode(entry.read_bytes())
        return
    with path.open(encoding="utf-8-sig") as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                if not isinstance(row, dict) or not isinstance(row.get("text"), str):
                    raise ValueError("문자열 text 필드가 필요합니다.")
            except ValueError as error:
                raise ValueError(f"{path} {number}행: {error}") from error
            yield row["text"]


def _write_json(path: Path, result: dict) -> None:
    """쓰기가 끝난 뒤 교체해 거리 계산 중에도 완성된 파일만 읽게 한다."""
    output = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(output)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build-norm", help="장르별 규범 통계를 만든다")
    build.add_argument("--genre", required=True)
    build.add_argument("--source", help="규범 출처 설명 (기본값은 입력 경로)")
    profile = commands.add_parser("profile", help="저자 문서로 프로필을 만든다")
    compare = commands.add_parser("distance", help="프로필과 문서 사이의 거리를 잰다")
    for command in (build, profile):
        command.add_argument("--in", dest="input", type=Path, required=True)
        command.add_argument("--out", type=Path, required=True)
    for command in (profile, compare):
        command.add_argument("--norm", type=Path, required=True)
    compare.add_argument("--profile", type=Path, required=True)
    compare.add_argument("--doc", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "build-norm":
            result = build_norm(_read_docs(args.input), args.genre, args.source or str(args.input))
        else:
            norm = json.loads(args.norm.read_text(encoding="utf-8"))
            if args.command == "distance":
                author = json.loads(args.profile.read_text(encoding="utf-8"))
                result = distance(author, decode(args.doc.read_bytes()), norm)
                print(json.dumps(result, ensure_ascii=False, allow_nan=False))
                return 0
            result = build_profile(_read_docs(args.input), norm, args.norm)
        _write_json(args.out, result)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
