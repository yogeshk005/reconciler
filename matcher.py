#!/usr/bin/env python3
"""Offline, one-core company record linkage for the supplied register CSVs."""
from __future__ import annotations

import csv
import re
import sys
import unicodedata
from collections import defaultdict
from functools import lru_cache
from difflib import SequenceMatcher
from pathlib import Path

LEGAL = {
    "limited", "ltd", "llc", "llp", "inc", "incorporated", "corp", "corporation",
    "company", "co", "plc", "pte", "private", "public", "gmbh", "ag", "sa",
    "sarl", "bv", "nv", "kk", "pty", "ltda", "spa", "srl", " Oy", "ab",
    "holdings", "holding", "group",
}
ALIASES = {
    "intl": "international", "int": "international", "ind": "industries",
    "inds": "industries", "bros": "brothers", "brs": "brothers", "mfg": "manufacturing",
    "tech": "technology", "&": "and", "pvt": "private", "co": "company",
}
STOP = LEGAL | {"and", "the", "of", "for", "in", "de", "da", "di", "van", "von", "doo", "srl"}
WORD_RE = re.compile(r"[a-z0-9]+")


@lru_cache(maxsize=250_000)
def norm(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode().lower()
    words = WORD_RE.findall(value)
    return " ".join(ALIASES.get(w, w) for w in words)


@lru_cache(maxsize=250_000)
def tokens(value: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(w for w in norm(value).split() if w not in STOP and len(w) > 1))


def load(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows or "record_id" not in rows[0] or "name" not in rows[0]:
        raise ValueError(f"{path}: expected CSV columns record_id and name")
    return rows


def overlap(a: tuple[str, ...], b: tuple[str, ...]) -> float:
    if not a or not b:
        return 0.0
    aset, bset = set(a), set(b)
    return len(aset & bset) / max(1, min(len(aset), len(bset)))


def similarity(a: dict[str, str], b: dict[str, str], at: tuple[str, ...], bt: tuple[str, ...]) -> float:
    an, bn = norm(a.get("name", "")), norm(b.get("name", ""))
    seq = SequenceMatcher(None, an, bn, autojunk=False).ratio()
    tok = overlap(at, bt)
    # Exact corroborating fields are strong; conflicting fields are weak evidence only,
    # since jurisdictions/cities and dates are frequently absent or abbreviated.
    score = 0.72 * seq + 0.28 * tok
    aj, bj = norm(a.get("jurisdiction", "")), norm(b.get("jurisdiction", ""))
    if aj and bj:
        score += 0.055 if aj == bj else -0.10
    ac, bc = tokens(a.get("city", "")), tokens(b.get("city", ""))
    if ac and bc:
        score += 0.045 * overlap(ac, bc) - (0.035 if not set(ac) & set(bc) else 0)
    aa, ba = tokens(a.get("address_line", "")), tokens(b.get("address_line", ""))
    if aa and ba:
        score += 0.075 * overlap(aa, ba)
    ad, bd = norm(a.get("incorporated", "")), norm(b.get("incorporated", ""))
    if ad and bd and ad == bd:
        score += 0.035
    return score


def run(a_path: str, b_path: str, out_path: str) -> int:
    a_rows, b_rows = load(a_path), load(b_path)
    b_tokens = [tokens(row.get("name", "")) for row in b_rows]
    index: dict[str, list[int]] = defaultdict(list)
    for j, ts in enumerate(b_tokens):
        for token in set(ts):
            index[token].append(j)
            # Prefix blocks retrieve likely typo/abbreviation variants cheaply.
            if len(token) >= 5:
                index["^" + token[:4]].append(j)

    a_name_ids: dict[str, list[int]] = defaultdict(list)
    b_name_ids: dict[str, list[int]] = defaultdict(list)
    for i, row in enumerate(a_rows):
        a_name_ids[norm(row.get("name", ""))].append(i)
    for j, row in enumerate(b_rows):
        b_name_ids[norm(row.get("name", ""))].append(j)

    edges: list[tuple[float, int, int]] = []
    # Lock in unambiguous normalized-name exact matches before fuzzy ranking.
    for name, a_ids in a_name_ids.items():
        b_ids = b_name_ids.get(name, ())
        if name and len(a_ids) == 1 and len(b_ids) == 1:
            edges.append((2.0, a_ids[0], b_ids[0]))

    for i, row in enumerate(a_rows):
        at = tokens(row.get("name", ""))
        # Rank exact/prefix blocks by inverse document frequency; distinctive tokens
        # carry far more evidence than common industry words. Bound work per A row.
        blocks = []
        for token in set(at):
            blocks.append((token, 1.0))
            if len(token) >= 5:
                blocks.append(("^" + token[:4], 0.72))
        blocks.sort(key=lambda item: (len(index.get(item[0], ())) or len(b_rows) + 1, -item[1]))
        # Skip broad postings and examine only the most informative blocks. This
        # keeps the total scoring work bounded even for common words like "group".
        selected = [item for item in blocks if 0 < len(index.get(item[0], ())) <= 300][:2]
        if not selected:
            selected = [item for item in blocks if index.get(item[0])][:1]
        candidate_weight: dict[int, float] = {}
        for key, quality in selected:
            posting = index[key]
            rarity = 1.0 / (1.0 + len(posting) ** 0.5)
            for j in posting:
                candidate_weight[j] = candidate_weight.get(j, 0.0) + quality * rarity
        if not candidate_weight:
            continue
        candidate_ids = sorted(candidate_weight, key=candidate_weight.get, reverse=True)[:40]
        scored = [(similarity(row, b_rows[j], at, b_tokens[j]), j) for j in candidate_ids]
        scored.sort(reverse=True)
        if not scored:
            continue
        best_score, best_j = scored[0]
        runner_up = scored[1][0] if len(scored) > 1 else 0.0
        # Conservative acceptance threshold plus ambiguity margin reduces false links.
        if best_score >= 0.61 and (best_score - runner_up >= 0.02 or best_score >= 0.91):
            edges.append((best_score, i, best_j))

    # Registers are intended to describe distinct companies. Greedy global assignment
    # avoids duplicate links where two records compete for the same counterpart.
    edges.sort(reverse=True)
    used_a: set[int] = set()
    used_b: set[int] = set()
    pairs: list[tuple[str, str]] = []
    for _, i, j in edges:
        if i not in used_a and j not in used_b:
            aid, bid = a_rows[i].get("record_id", "").strip(), b_rows[j].get("record_id", "").strip()
            if aid and bid:
                pairs.append((aid, bid))
                used_a.add(i)
                used_b.add(j)
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerows(pairs)
    return len(pairs)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("Usage: ./run.sh register_a.csv register_b.csv matches.csv")
    try:
        count = run(sys.argv[1], sys.argv[2], sys.argv[3])
    except (OSError, ValueError, csv.Error) as exc:
        raise SystemExit(f"matcher: {exc}") from exc
    print(f"Wrote {count:,} candidate matches to {sys.argv[3]}")
