#!/usr/bin/env python3
"""Offline company-record reconciliation for 50,000-row register files."""
from __future__ import annotations

import csv
import re
import sys
import unicodedata
from collections import defaultdict
from difflib import SequenceMatcher
from functools import lru_cache


WORD_RE = re.compile(r"[a-z0-9]+")
LEGAL = {
    "ltd", "limited", "llc", "llp", "inc", "incorporated", "corp",
    "corporation", "company", "co", "plc", "pte", "private", "public",
    "gmbh", "ag", "sa", "sarl", "bv", "nv", "kk", "pty", "ltda", "spa",
    "srl", "ab", "oy", "fze", "kabushiki", "kaisha",
}
ALIASES = {
    "intl": "international", "int": "international",
    "inds": "industries", "ind": "industries",
    "bros": "brothers", "brs": "brothers", "bors": "brothers",
    "mfg": "manufacturing", "engg": "engineering", "pvt": "private",
    "pet": "pte", "nationalf": "national finance",
    "pharma": "pharmaceuticals", "aktiengesellschaft": "ag",
}
CITIES = {
    "sin": "singapore", "bom": "mumbai", "kol": "kolkata", "cal": "kolkata",
    "mad": "chennai", "blr": "bengaluru", "nan": "nantes", "lyo": "lyon",
    "gla": "glasgow", "chi": "chicago", "abu": "abudhabi",
    "sha": "sharjah", "del": "delhi", "koln": "cologne", "koeln": "cologne",
    "munchen": "munich", "muenchen": "munich", "nyc": "newyork",
    "bel": "belo horizonte", "sao": "sao paulo",
}
MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}


@lru_cache(maxsize=300_000)
def normalize(value: str) -> str:
    text = unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode().lower()
    text = text.replace("&", " and ").replace("o/s", " overseas ").replace("/", " ").replace(".", "")
    words = []
    for word in WORD_RE.findall(text):
        words.append(ALIASES.get(word, word))
    return " ".join(words)


@lru_cache(maxsize=300_000)
def core_name(value: str) -> str:
    stop = LEGAL | {"and", "the", "of", "for", "in", "de", "da", "di", "van", "von"}
    result = []
    for word in normalize(value).split():
        if word not in stop:
            if word not in result:
                result.append(word)
    return " ".join(result)


@lru_cache(maxsize=300_000)
def name_tokens(value: str) -> tuple[str, ...]:
    return tuple(w for w in dict.fromkeys(core_name(value).split()) if len(w) >= 3)


@lru_cache(maxsize=100_000)
def normalized_city(value: str) -> str:
    city = normalize(value)
    return CITIES.get(city, city)


@lru_cache(maxsize=100_000)
def normalized_address(value: str) -> str:
    address = normalize(value)
    address = re.sub(r"^(number|no)\s+", "", address)
    return address


@lru_cache(maxsize=100_000)
def parse_dates(value: str) -> frozenset[tuple[int, int, int]]:
    if not value:
        return frozenset()
    text = value.strip().lower()
    years = re.findall(r"\b(?:19|20)\d{2}\b", text)
    year = int(years[-1]) if years else None
    numbers = [int(n) for n in re.findall(r"\d+", text)]

    if len(numbers) >= 3:
        first, second, third = numbers[:3]
        if len(str(first)) == 4:
            return frozenset({(first, second, third)})
        if first > 12:
            return frozenset({(third, second, first)})
        if second > 12:
            return frozenset({(third, first, second)})
        return frozenset({(third, second, first), (third, first, second)})

    for word, month in MONTHS.items():
        if re.search(r"\b" + word + r"\b", text) and year is not None:
            days = [n for n in numbers if n <= 31]
            day = days[0] if days else 0
            return frozenset({(year, month, day)})
    if year is not None:
        return frozenset({(year, 0, 0)})
    return frozenset()


def registry_key(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    return digits[-8:] if len(digits) >= 8 else digits


def load(path: str) -> list[dict[str, str]]:
    with open(path, "r", newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"{path}: missing CSV header")
        required = {"record_id", "name", "jurisdiction", "city", "address_line", "incorporated", "registry_ref"}
        missing = required - set(reader.fieldnames)
        if missing:
            raise ValueError(f"{path}: missing columns: {', '.join(sorted(missing))}")
        rows = list(reader)
    return rows


def gram_set(value: str) -> set[str]:
    value = value.replace(" ", "")
    if len(value) < 3:
        return {value} if value else set()
    return {value[i:i + 3] for i in range(len(value) - 2)}


def overlap(a: tuple[str, ...], b: tuple[str, ...]) -> float:
    aset, bset = set(a), set(b)
    if not aset or not bset:
        return 0.0
    return len(aset & bset) / max(1, min(len(aset), len(bset)))


def score_pair(a: dict[str, str], b: dict[str, str],
               ac: str, bc: str, at: tuple[str, ...], bt: tuple[str, ...]) -> float:
    seq = SequenceMatcher(None, ac, bc, autojunk=False).ratio()
    token_overlap = overlap(at, bt)
    score = 0.62 * seq + 0.28 * token_overlap

    registry_a = registry_key(a.get("registry_ref", ""))
    registry_b = registry_key(b.get("registry_ref", ""))
    if registry_a and registry_a == registry_b:
        score += 1.15

    aj = normalize(a.get("jurisdiction", "")).strip()
    bj = normalize(b.get("jurisdiction", "")).strip()
    if aj and bj:
        score += 0.16 if aj == bj else -0.16

    acity = normalized_city(a.get("city", ""))
    bcity = normalized_city(b.get("city", ""))
    if acity and bcity:
        if acity == bcity:
            score += 0.12
        elif len(set(acity.split()) & set(bcity.split())):
            score += 0.04

    aaddress = normalized_address(a.get("address_line", ""))
    baddress = normalized_address(b.get("address_line", ""))
    if aaddress and baddress:
        if aaddress == baddress:
            score += 0.18
        else:
            aw, bw = set(aaddress.split()), set(baddress.split())
            common = len(aw & bw)
            if common >= 2:
                score += 0.08 * common / max(1, min(len(aw), len(bw)))

    dates_a = parse_dates(a.get("incorporated", ""))
    dates_b = parse_dates(b.get("incorporated", ""))
    if dates_a and dates_b:
        if dates_a & dates_b:
            score += 0.22
        elif next(iter(dates_a))[0] == next(iter(dates_b))[0]:
            score += 0.05
    return score


def run(a_path: str, b_path: str, out_path: str) -> int:
    a_rows = load(a_path)
    b_rows = load(b_path)

    b_core = [core_name(row.get("name", "")) for row in b_rows]
    b_tokens = [name_tokens(row.get("name", "")) for row in b_rows]

    exact_name: dict[str, list[int]] = defaultdict(list)
    exact_registry: dict[str, list[int]] = defaultdict(list)
    prefixes: dict[str, list[int]] = defaultdict(list)
    token_postings: dict[str, list[int]] = defaultdict(list)
    gram_postings: dict[str, list[int]] = defaultdict(list)
    for j, row in enumerate(b_rows):
        if b_core[j]:
            exact_name[b_core[j]].append(j)
            prefixes[b_core[j][:5]].append(j)
            for gram in gram_set(b_core[j]):
                gram_postings[gram].append(j)
        for token in set(b_tokens[j]):
            token_postings[token].append(j)
        key = registry_key(row.get("registry_ref", ""))
        if key:
            exact_registry[key].append(j)

    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()

    for i, row in enumerate(a_rows):
        core = core_name(row.get("name", ""))
        tokens = name_tokens(row.get("name", ""))
        if not core:
            continue

        candidates: dict[int, int] = {j: 20 for j in exact_name.get(core, ())}
        key = registry_key(row.get("registry_ref", ""))
        if key:
            for j in exact_registry.get(key, ()):
                candidates[j] = candidates.get(j, 0) + 20
        for j in prefixes.get(core[:5], ())[:10]:
            candidates[j] = candidates.get(j, 0) + 2

        rare_tokens = sorted(set(tokens), key=lambda token: len(token_postings.get(token, ())))[:3]
        for token in rare_tokens:
            for j in token_postings.get(token, ())[:20]:
                candidates[j] = candidates.get(j, 0) + 5
        grams = sorted(gram_set(core), key=lambda gram: len(gram_postings.get(gram, ())))[:3]
        for gram in grams:
            for j in gram_postings.get(gram, ())[:20]:
                candidates[j] = candidates.get(j, 0) + 1

        scored: list[tuple[float, int]] = []
        candidate_ids = sorted(candidates, key=candidates.get, reverse=True)[:20]
        for j in candidate_ids:
            scored.append((score_pair(row, b_rows[j], core, b_core[j],
                                      tokens, b_tokens[j]), j))
        scored.sort(reverse=True)

        for score, j in scored[:60]:
            bid = b_rows[j].get("record_id", "").strip()
            aid = row.get("record_id", "").strip()
            if not aid or not bid:
                continue
            pair = (aid, bid)

            seq = SequenceMatcher(None, core, b_core[j], autojunk=False).ratio()
            strong_registry = bool(key and key == registry_key(b_rows[j].get("registry_ref", "")))
            jurisdiction_match = bool(normalize(row.get("jurisdiction", "")) and
                                      normalize(row.get("jurisdiction", "")) ==
                                      normalize(b_rows[j].get("jurisdiction", "")))
            date_match = bool(parse_dates(row.get("incorporated", "")) &
                              parse_dates(b_rows[j].get("incorporated", "")))
            address_match = bool(normalized_address(row.get("address_line", "")) and
                                 normalized_address(row.get("address_line", "")) ==
                                 normalized_address(b_rows[j].get("address_line", "")))

            accept = (strong_registry or
                      score >= 0.90)
            if accept and pair not in seen:
                pairs.append(pair)
                seen.add(pair)

    with open(out_path, "w", newline="", encoding="utf-8") as handle:
        csv.writer(handle, lineterminator="\n").writerows(pairs)
    return len(pairs)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("Usage: ./run.sh register_a.csv register_b.csv matches.csv")
    try:
        count = run(sys.argv[1], sys.argv[2], sys.argv[3])
    except (OSError, ValueError, csv.Error) as exc:
        raise SystemExit(f"matcher: {exc}") from exc
    print(f"Wrote {count:,} candidate matches to {sys.argv[3]}")
