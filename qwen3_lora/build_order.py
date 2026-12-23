#!/usr/bin/env python3
"""Build training orders (row-index streams) for the Qwen3-4B LoRA recipe. CPU only, deterministic.

Modes
  permutation        one seeded uniform permutation of all rows, plus wrap draws so the stream length is a
                     multiple of --eff-batch (Epoch 3 used seed 20261223).
  epoch1-prefix      first --draws entries of a block-schedule order file (Epoch 1 used the first 444,320
                     draws of the v5b schedule order_v5b, sha256 36f43d0c...a4ba52).
  epoch2-coverage    Epoch 2 order: rows never drawn in the Epoch 1 stream, shuffled (seed 20261221), then the
                     rows Epoch 1 did see, shuffled (seed 20261222), then wrap draws from the unseen block.
                     Epoch 1 saw 341,675 of 444,303 rows, so 102,628 rows had never been trained on.

Examples
  python qwen3_lora/build_order.py permutation --data train.json --seed 20261223 --out order_perm.json
  python qwen3_lora/build_order.py epoch1-prefix --schedule order_v5b.json --draws 444320 --out order_epoch1.json
  python qwen3_lora/build_order.py epoch2-coverage --data train.json --epoch1-order order_epoch1.json --out order_epoch2.json
"""
import argparse
import hashlib
import json
import math
import random


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def load_order(p):
    o = json.load(open(p))
    return o["order"] if isinstance(o, dict) else o


def n_rows(p):
    d = json.load(open(p))
    return len(d["pairs"] if isinstance(d, dict) else d)


def pad_to_multiple(stream, n, eff):
    target = math.ceil(n / eff) * eff if n % eff else n
    # for a permutation of n rows, published runs padded to 13,885 * 32 = 444,320 draws for n = 444,303
    need = target - len(stream)
    assert need >= 0
    return stream + stream[:need], need


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["permutation", "epoch1-prefix", "epoch2-coverage"])
    ap.add_argument("--data", help="training pairs JSON (row count)")
    ap.add_argument("--n-rows", type=int, default=0)
    ap.add_argument("--seed", type=int, default=20261223)
    ap.add_argument("--schedule", help="epoch1-prefix: block-schedule order file")
    ap.add_argument("--draws", type=int, default=444320)
    ap.add_argument("--epoch1-order", help="epoch2-coverage: the Epoch 1 stream")
    ap.add_argument("--unseen-seed", type=int, default=20261221)
    ap.add_argument("--seen-seed", type=int, default=20261222)
    ap.add_argument("--eff-batch", type=int, default=32)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    N = a.n_rows or (n_rows(a.data) if a.data else 0)
    meta = {"mode": a.mode, "n_rows": N, "eff_batch": a.eff_batch}

    if a.mode == "permutation":
        assert N > 0
        perm = list(range(N))
        random.Random(a.seed).shuffle(perm)
        order, wrap = pad_to_multiple(perm, N, a.eff_batch)
        meta.update(seed=a.seed, wrap=wrap)
    elif a.mode == "epoch1-prefix":
        O = load_order(a.schedule)
        assert len(O) >= a.draws
        order = O[:a.draws]
        meta.update(schedule_sha256=sha(a.schedule), draws=a.draws, unique=len(set(order)))
    else:
        assert N > 0 and a.epoch1_order
        E1 = load_order(a.epoch1_order)
        seen = sorted(set(E1))
        unseen = sorted(set(range(N)) - set(seen))
        u = list(unseen); random.Random(a.unseen_seed).shuffle(u)
        s = list(seen); random.Random(a.seen_seed).shuffle(s)
        core = u + s
        assert len(core) == N and len(set(core)) == N
        order, wrap = pad_to_multiple(core, N, a.eff_batch)
        assert all(i in set(unseen) for i in order[N:])
        meta.update(epoch1_order_sha256=sha(a.epoch1_order), epoch1_draws=len(E1), epoch1_unique_seen=len(seen),
                    epoch1_unseen=len(unseen), unseen_seed=a.unseen_seed, seen_seed=a.seen_seed, wrap=wrap,
                    layout="shuffled unseen + shuffled seen + wrap unseen[:wrap]")
    if N:
        assert min(order) >= 0 and max(order) < N
    json.dump({"order": order}, open(a.out, "w"))
    meta.update(draws=len(order), unique=len(set(order)), steps=len(order) // a.eff_batch, order_sha256=sha(a.out))
    print(json.dumps(meta, indent=1))


if __name__ == "__main__":
    main()
