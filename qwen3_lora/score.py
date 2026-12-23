#!/usr/bin/env python3
"""Score saved ATF -> English hypotheses: chrF, BLEU, vnorm_fixed numbers, full and --exclude-train-exact.

  python qwen3_lora/score.py hyps.json --exclude-train-exact train.json [--indices headline_indices.json]

Input: JSON list of rows with "atf", "english" (reference) and "hyp". References and hypotheses are passed through
the shared scoring normaliser. --exclude-train-exact drops eval rows whose source exactly matches a training source
under the ATF match key nA: textnorm source normalisation, lower-case, strip []<>#!?*() and half brackets, collapse
whitespace. English exact matches are counted, never dropped. Prints aggregate numbers only.
"""
import argparse
import json
import os
import re
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.append(os.path.join(HERE, "vendor"))
import vnorm as V  # noqa: E402
from textnorm import norm_for_scoring, norm_source  # noqa: E402
from sacrebleu.metrics import BLEU, CHRF  # noqa: E402

ws = lambda s: re.sub(r"\s+", " ", unicodedata.normalize("NFC", s or "")).strip()


def nA(s):
    s = norm_source(s).lower()
    s = re.sub(r"[\[\]<>#!?*()\u2e22\u2e23{}]", "", s)
    return ws(s)


def nE(s):
    s = unicodedata.normalize("NFC", s or "").lower()
    s = re.sub(r"[^\w\s]", "", s)
    return ws(s)


def load(p):
    d = json.load(open(p, encoding="utf-8"))
    return d["pairs"] if isinstance(d, dict) else d


def metrics(rows, idx):
    hyps = [norm_for_scoring(rows[i]["hyp"]) for i in idx]
    refs = [norm_for_scoring(rows[i]["english"]) for i in idx]
    out = {"n": len(idx)}
    if idx:
        out["chrF"] = round(CHRF().corpus_score(hyps, [refs]).score, 2)
        out["BLEU"] = round(BLEU().corpus_score(hyps, [refs]).score, 2)
    out["vnorm_fixed"] = V.number_score(hyps, refs)
    out["escape_rows"] = sum(bool(re.search(r"&u[0-9A-Fa-f]{2,}", h)) for h in hyps)
    out["empty"] = sum(h == "" for h in hyps)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("hyps")
    ap.add_argument("--exclude-train-exact", default=None, help="training JSON whose sources define exact copies")
    ap.add_argument("--indices", default=None, help="optional JSON list of row indices (subset, e.g. a headline slice)")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    rows = load(a.hyps)
    idx = list(range(len(rows)))
    if a.indices:
        k = json.load(open(a.indices))
        idx = k["indices"] if isinstance(k, dict) else k
    res = {"hyps": os.path.basename(a.hyps), "full": metrics(rows, idx)}
    if a.exclude_train_exact:
        tr = load(a.exclude_train_exact)
        TA = {nA(r["atf"]) for r in tr}
        TE = {nE(r["english"]) for r in tr}
        kept = [i for i in idx if nA(rows[i]["atf"]) not in TA]
        res["exclude_train_exact"] = {"train_rows": len(tr), "dropped": len(idx) - len(kept),
                                      "english_exact": sum(nE(rows[i]["english"]) in TE for i in idx)}
        res["filtered"] = metrics(rows, kept)
    text = json.dumps(res, indent=1)
    if a.out:
        open(a.out, "w").write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
