#!/usr/bin/env python3
"""Offline company-record linkage using candidate blocking and field-aware ranking."""
from __future__ import annotations

import csv
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import datetime
from difflib import SequenceMatcher
from functools import lru_cache

WORD_RE = re.compile(r"[a-z0-9]+")
ALIASES = {
    "intl": "international", "int": "international", "inds": "industries",
    "ind": "industries", "bros": "brothers", "brs": "brothers",
    "mfg": "manufacturing", "tech": "technology", "pharma": "pharmaceuticals",
    "pharm": "pharmaceuticals", "pvt": "private", "&": "and",
}
# These forms are removed only when they occur at the end of a name.
LEGAL_SUFFIXES = tuple(sorted((
    ("limited", "liability", "company"), ("kabushiki", "kaisha"),
    ("aktiengesellschaft",), ("private", "limited"), ("public", "limited"),
    ("l", "l", "c"), ("l", "l", "p"), ("p", "t", "e"), ("p", "l", "c"),
    ("l", "t", "d", "a"), ("s", "a", "r", "l"), ("s", "p", "a"),
    ("s", "r", "l"), ("a", "g"), ("s", "a"), ("b", "v"), ("n", "v"),
    ("k", "k"), ("p", "t", "y"), ("l", "l", "c"), ("l", "l", "p"),
    ("ltd",), ("incorporated",), ("inc",), ("corporation",), ("corp",),
    ("company",), ("limited",), ("plc",), ("pte",), ("private",),
    ("public",), ("gmbh",), ("sarl",), ("spa",), ("srl",), ("ag",),
    ("sa",), ("bv",), ("nv",), ("kk",), ("pty",), ("ltda",), ("co",),
    ("fze",), ("fzc",),
), key=len, reverse=True))
CONNECTORS = {"and", "the", "of", "for", "in", "de", "da", "di", "van", "von", "doo"}
CITY_ALIASES = {
    "sin": "singapore", "sgp": "singapore", "rot": "rotterdam", "gla": "glasgow",
    "bir": "birmingham", "kol": "koln", "dus": "dusseldorf", "mun": "munich",
    "mex": "mexico", "sao": "sao",
}
DATE_FORMATS = (
    "%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y",
    "%m-%d-%Y", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y",
)


def ascii_words(value: str) -> list[str]:
    value = unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode().lower()
    value = value.replace("&", " and ")
    return [ALIASES.get(word, word) for word in WORD_RE.findall(value)]


@lru_cache(maxsize=250_000)
def name_core(value: str) -> str:
    words = ascii_words(value)
    while words:
        suffix = next((s for s in LEGAL_SUFFIXES if len(words) >= len(s) and tuple(words[-len(s):]) == s), None)
        if suffix is None:
            break
        del words[-len(suffix):]
    return " ".join(words)


@lru_cache(maxsize=250_000)
def name_tokens(value: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(word for word in name_core(value).split() if len(word) > 1 and word not in CONNECTORS))


@lru_cache(maxsize=250_000)
def field_tokens(value: str) -> frozenset[str]:
    words = ascii_words(value)
    return frozenset(word for word in words if len(word) > 1 and word not in CONNECTORS)


@lru_cache(maxsize=100_000)
def normalized_date(value: str) -> tuple[int, int, int] | None:
    value = (value or "").strip()
    if not value:
        return None
    if re.fullmatch(r"\d{4}", value):
        return int(value), 0, 0
    for fmt in DATE_FORMATS:
        try:
            date = datetime.strptime(value, fmt)
            return date.year, date.month, date.day
        except ValueError:
            pass
    return None


def read_csv(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows or "record_id" not in rows[0] or "name" not in rows[0]:
        raise ValueError(f"{path}: expected CSV columns record_id and name")
    ids = [row.get("record_id", "").strip() for row in rows]
    if any(not value for value in ids) or len(ids) != len(set(ids)):
        raise ValueError(f"{path}: record_id values must be nonempty and unique")
    return rows


def token_dice(left: frozenset[str], right: frozenset[str]) -> float:
    if not left or not right:
        return 0.0
    return 2.0 * len(left & right) / (len(left) + len(right))


def pair_score(a: dict[str, str], b: dict[str, str], at: frozenset[str], bt: frozenset[str],
               aa: frozenset[str], ba: frozenset[str], ac: frozenset[str], bc: frozenset[str]) -> float:
    an, bn = name_core(a.get("name", "")), name_core(b.get("name", ""))
    seq = SequenceMatcher(None, an, bn, autojunk=False).ratio()
    name_score = 0.58 * seq + 0.42 * token_dice(at, bt)
    score = name_score

    aj, bj = a.get("jurisdiction", "").strip().upper(), b.get("jurisdiction", "").strip().upper()
    if aj and bj:
        score += 0.09 if aj == bj else -0.12
    if ac and bc:
        score += 0.055 * token_dice(ac, bc)
    if aa and ba:
        address_dice = token_dice(aa, ba)
        score += 0.13 * address_dice
    ad, bd = normalized_date(a.get("incorporated", "")), normalized_date(b.get("incorporated", ""))
    if ad and bd:
        if ad[0] == bd[0]:
            score += 0.045
        elif ad[1] and bd[1]:
            score -= 0.045
    return score


def run(a_path: str, b_path: str, out_path: str) -> int:
    a_rows, b_rows = read_csv(a_path), read_csv(b_path)
    b_name = [name_tokens(row.get("name", "")) for row in b_rows]
    b_name_sets = [frozenset(ts) for ts in b_name]
    b_address = [field_tokens(row.get("address_line", "")) for row in b_rows]
    b_city = [field_tokens(CITY_ALIASES.get(row.get("city", "").strip().lower(), row.get("city", ""))) for row in b_rows]
    b_jurisdiction = [row.get("jurisdiction", "").strip().upper() for row in b_rows]
    b_dates = [normalized_date(row.get("incorporated", "")) for row in b_rows]

    name_index: dict[str, list[int]] = defaultdict(list)
    field_index: dict[str, list[int]] = defaultdict(list)
    for j, row in enumerate(b_rows):
        for token in set(b_name[j]):
            name_index[token].append(j)
            if len(token) >= 5:
                name_index["^" + token[:4]].append(j)
        for token in b_address[j]:
            if token.isdigit() or len(token) >= 5:
                field_index["a:" + token].append(j)
        for token in b_city[j]:
            if len(token) >= 4:
                field_index["c:" + token].append(j)

    a_core_ids: dict[str, list[int]] = defaultdict(list)
    b_core_ids: dict[str, list[int]] = defaultdict(list)
    for i, row in enumerate(a_rows):
        a_core_ids[name_core(row.get("name", ""))].append(i)
    for j, row in enumerate(b_rows):
        b_core_ids[name_core(row.get("name", ""))].append(j)

    # A unique core-name match is strong evidence even when legal suffixes or
    # punctuation differ. Ambiguous core names are left to field-aware ranking.
    edges: list[tuple[float, int, int]] = []
    forced_a: set[int] = set()
    forced_b: set[int] = set()
    for core, a_ids in a_core_ids.items():
        b_ids = b_core_ids.get(core, ())
        if core and len(a_ids) == len(b_ids) == 1:
            edges.append((2.0, a_ids[0], b_ids[0]))
            forced_a.add(a_ids[0])
            forced_b.add(b_ids[0])

    for i, row in enumerate(a_rows):
        if i in forced_a:
            continue
        a_name_tuple = name_tokens(row.get("name", ""))
        at = frozenset(a_name_tuple)
        aa = field_tokens(row.get("address_line", ""))
        raw_city = row.get("city", "").strip().lower()
        ac = field_tokens(CITY_ALIASES.get(raw_city, row.get("city", "")))
        aj = row.get("jurisdiction", "").strip().upper()
        ad = normalized_date(row.get("incorporated", ""))

        blocks: list[tuple[str, float, bool]] = []
        for token in at:
            blocks.append((token, 1.0, False))
            if len(token) >= 5:
                blocks.append(("^" + token[:4], 0.72, False))
        blocks.sort(key=lambda item: (len(name_index.get(item[0], ())) or len(b_rows) + 1, -item[1]))
        selected_name = [item for item in blocks if 0 < len(name_index.get(item[0], ())) <= 500][:2]
        if not selected_name:
            selected_name = [item for item in blocks if 0 < len(name_index.get(item[0], ())) <= 2000][:1]

        field_blocks = [("a:" + token, 1.0, True) for token in aa if token.isdigit() or len(token) >= 5]
        field_blocks.extend(("c:" + token, 0.55, True) for token in ac if len(token) >= 4)
        field_blocks.sort(key=lambda item: (len(field_index.get(item[0], ())) or len(b_rows) + 1, -item[1]))
        selected_fields = [item for item in field_blocks if 0 < len(field_index.get(item[0], ())) <= 250][:2]

        candidate_weight: dict[int, float] = defaultdict(float)
        for key, quality, is_field in selected_name + selected_fields:
            posting = field_index.get(key, ()) if is_field else name_index.get(key, ())
            rarity = 1.0 / (1.0 + len(posting) ** 0.5)
            for j in posting:
                if j not in forced_b:
                    candidate_weight[j] += quality * rarity

        if not candidate_weight:
            continue
        # Cheap discriminative ranking promotes several agreeing name tokens and
        # corroborating address/city/jurisdiction fields before expensive string ratios.
        def pre_score(j: int) -> tuple[float, float, int]:
            shared_name = len(at & b_name_sets[j])
            shared_address = len(aa & b_address[j])
            shared_city = len(ac & b_city[j])
            same_jurisdiction = int(bool(aj and b_jurisdiction[j] and aj == b_jurisdiction[j]))
            same_year = int(bool(ad and b_dates[j] and ad[0] == b_dates[j][0]))
            total = shared_name + 2.0 * shared_address + 0.8 * shared_city + 0.8 * same_jurisdiction + 0.3 * same_year
            return total, candidate_weight[j], -j

        candidate_ids = sorted(candidate_weight, key=pre_score, reverse=True)[:24]
        scored = []
        for j in candidate_ids:
            score = pair_score(row, b_rows[j], at, b_name_sets[j], aa, b_address[j], ac, b_city[j])
            scored.append((score, j))
        scored.sort(reverse=True)
        if not scored:
            continue
        best_score, best_j = scored[0]
        runner_up = scored[1][0] if len(scored) > 1 else 0.0
        margin = best_score - runner_up
        if best_score >= 0.76 and (margin >= 0.025 or best_score >= 0.97):
            edges.append((best_score, i, best_j))

    # Greedy global assignment keeps each record on each side in at most one pair.
    edges.sort(reverse=True)
    used_a: set[int] = set()
    used_b: set[int] = set()
    pairs: list[tuple[str, str]] = []
    for _, i, j in edges:
        if i in used_a or j in used_b:
            continue
        aid = a_rows[i].get("record_id", "").strip()
        bid = b_rows[j].get("record_id", "").strip()
        if aid and bid:
            pairs.append((aid, bid))
            used_a.add(i)
            used_b.add(j)

    with open(out_path, "w", newline="", encoding="utf-8") as f:
        csv.writer(f, lineterminator="\n").writerows(pairs)
    return len(pairs)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("Usage: ./run.sh register_a.csv register_b.csv matches.csv")
    try:
        count = run(sys.argv[1], sys.argv[2], sys.argv[3])
    except (OSError, ValueError, csv.Error) as exc:
        raise SystemExit(f"matcher: {exc}") from exc
    print(f"Wrote {count:,} candidate matches to {sys.argv[3]}")
