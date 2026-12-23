#!/usr/bin/env python3
"""Translate ATF lines to English with the Qwen3-4B-Base LoRA adapter.

  # plain lines (one ATF line per line; Unicode ATF or CDLI-ASCII)
  python qwen3_lora/infer_lora.py --input lines.txt --recipe greedy_nr0
  python qwen3_lora/infer_lora.py --text "lugal-e e2-gal mu-un-du3" --recipe beam4_snr3

  # JSON eval file ({"pairs": [...]} or a list; rows keep their other fields, "hyp" is added)
  python qwen3_lora/infer_lora.py --json val.json --out hyps.json --recipe beam4_snr3

Recipes: greedy_nr0 (fast default) and beam4_snr3 (4 beams, suffix-only no-repeat 3-gram over generated tokens).
Beam-search output can depend on batch composition, because left padding depends on the other lines in the batch.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default=C.BASE_MODEL)
    ap.add_argument("--revision", default=None, help="base revision (published run used %s)" % C.BASE_REVISION)
    ap.add_argument("--adapter", default=C.ADAPTER_REPO)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--input", help="text file, one ATF line per line")
    src.add_argument("--text", action="append", help="one ATF line (repeatable)")
    src.add_argument("--json", help="JSON pairs file")
    ap.add_argument("--out", default=None)
    ap.add_argument("--recipe", choices=sorted(C.RECIPES), default="greedy_nr0")
    ap.add_argument("--gen-batch", type=int, default=8)
    ap.add_argument("--max-new", type=int, default=512)
    ap.add_argument("--no-normalize-input", action="store_true",
                    help="treat input as already tokfix-encoded (stored training/eval rows are encoded by tokfix anyway)")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()

    TF = C.load_tokfix()
    rows = None
    if a.json:
        rows = C.load_pairs(a.json)
        rows = rows[:a.limit] if a.limit else rows
        prompts = [C.row_prompt(TF, r) for r in rows]
    else:
        lines = a.text if a.text else [l.rstrip("\n") for l in open(a.input, encoding="utf-8") if l.strip()]
        prompts = [C.line_prompt(TF, s, normalize=not a.no_normalize_input) for s in lines]

    tok, model = C.load_adapter_model(a.base, a.adapter, a.revision, device=a.device)
    raw, hit = C.generate_prompts(model, tok, prompts, a.recipe, gen_batch=a.gen_batch, max_new=a.max_new, device=a.device)
    hyps = [C.decode_output(TF, x) for x in raw]

    if rows is not None:
        out = []
        for r, h in zip(rows, hyps):
            d = {k: v for k, v in r.items() if k not in ("hyp", "cands")}
            if "english" in d:
                d["english"] = C.score_norm(d["english"])
            d["hyp"] = h
            out.append(d)
        text = json.dumps(out, ensure_ascii=False)
    else:
        text = "\n".join(hyps)
    if a.out:
        open(a.out, "w", encoding="utf-8").write(text + ("\n" if rows is None else ""))
    else:
        print(text)
    print("[infer] recipe=%s n=%d no_eos=%d empty=%d" % (a.recipe, len(hyps), sum(not h for h in hit), sum(h == "" for h in hyps)),
          file=sys.stderr)


if __name__ == "__main__":
    main()
