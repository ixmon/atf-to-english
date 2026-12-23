#!/usr/bin/env python3
"""Train a Qwen3-4B-Base LoRA adapter for ATF -> English (Unread Atlas recipe, run llm_e2).

Published adapter = Epoch 1 from the base model, then Epoch 2 continued from Epoch 1's best adapter.

  # Epoch 1 (fresh LoRA on the base model; order = first 444,320 draws of the v5b block schedule)
  python qwen3_lora/train_lora.py --stage epoch1 --data data/train.json --order order_epoch1.json --out runs/epoch1

  # Epoch 2 (continue from Epoch 1 best; order from build_order.py --mode epoch2-coverage)
  python qwen3_lora/train_lora.py --stage epoch2 --data data/train.json --order order_epoch2.json \
      --init-adapter runs/epoch1/best --out runs/epoch2

Any stage can be overridden flag by flag. Data format: {"pairs": [{"atf": ..., "english": ..., "prov": {...}}, ...]}
or a plain list of such objects. Rows whose prov.task == "name_transliteration" use the auxiliary prompt.
See docs/QWEN3_LORA.md.
"""
import argparse
import json
import math
import os
import random
import shutil
import sys
import time

os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402

STAGE_DEFAULTS = {
    # lr, warmup, floor, order prefix length (None = use the whole order file)
    "epoch1": dict(lr=2e-4, warmup=300, floor=0.10, prefix=13885 * 32),
    "epoch2": dict(lr=5e-5, warmup=200, floor=0.10, prefix=None),
    "custom": dict(lr=5e-5, warmup=200, floor=0.10, prefix=None),
}


def parse_args():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", choices=sorted(STAGE_DEFAULTS), default="custom")
    ap.add_argument("--base", default=C.BASE_MODEL, help="base model id or local path")
    ap.add_argument("--revision", default=None, help="base model revision (published run: %s)" % C.BASE_REVISION)
    ap.add_argument("--data", required=True, help="training pairs JSON")
    ap.add_argument("--expect-data-sha256", default=None, help="abort unless --data has this sha256")
    ap.add_argument("--order", default=None, help="JSON list (or {\"order\": [...]}) of row indices; default: seeded permutation")
    ap.add_argument("--order-seed", type=int, default=42, help="seed for the default permutation when --order is omitted")
    ap.add_argument("--init-adapter", default=None, help="continue from this PEFT adapter (Epoch 2)")
    ap.add_argument("--out", required=True, help="checkpoint directory (best/ and checkpoint-<step>/)")
    ap.add_argument("--rundir", default=None, help="where logs/summaries go (default: --out)")
    ap.add_argument("--lr", type=float, default=None)
    ap.add_argument("--warmup", type=int, default=None)
    ap.add_argument("--floor", type=float, default=None, help="cosine floor as a fraction of --lr")
    ap.add_argument("--steps", type=int, default=0, help="0 = consume the whole (bucketed) order")
    ap.add_argument("--schedule-steps", type=int, default=0, help="cosine horizon (0 = total steps)")
    ap.add_argument("--eff-batch", type=int, default=32)
    ap.add_argument("--micro-batch", type=int, default=0, help="0 = choose by worst-case smoke test (4 if it fits, else 2)")
    ap.add_argument("--window", type=int, default=2048, help="windowed length-bucketing window")
    ap.add_argument("--max-len", type=int, default=1024)
    ap.add_argument("--max-new", type=int, default=512)
    ap.add_argument("--gen-batch", type=int, default=8)
    ap.add_argument("--dev", default=None, help="optional dev JSON (same row format); greedy_nr0 chrF selects best/")
    ap.add_argument("--dev-indices", default=None, help="optional JSON list of dev row indices to keep")
    ap.add_argument("--eval-every", type=int, default=2500)
    ap.add_argument("--lora-r", type=int, default=32)
    ap.add_argument("--lora-alpha", type=int, default=64)
    ap.add_argument("--lora-dropout", type=float, default=0.0)
    ap.add_argument("--max-grad-norm", type=float, default=1.0)
    ap.add_argument("--mem-frac", type=float, default=0.0, help="torch per-process CUDA memory fraction (0 = no cap)")
    ap.add_argument("--smoke-limit-gb", type=float, default=24.0)
    ap.add_argument("--no-smoke", action="store_true")
    ap.add_argument("--keep-last", type=int, default=2)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--log-steps", type=int, default=10)
    ap.add_argument("--max-steps", type=int, default=0, help="probe: stop after N optimizer steps")
    ap.add_argument("--device", default="cuda")
    a = ap.parse_args()
    d = STAGE_DEFAULTS[a.stage]
    for k in ("lr", "warmup", "floor"):
        if getattr(a, k) is None:
            setattr(a, k, d[k])
    a.prefix = d["prefix"]
    return a


def mem_available_gb():
    try:
        for ln in open("/proc/meminfo"):
            if ln.startswith("MemAvailable"):
                return int(ln.split()[1]) / 1048576
    except OSError:
        pass
    return -1.0


def main():
    a = parse_args()
    import numpy as np
    import torch
    from transformers import AutoTokenizer, AutoModelForCausalLM
    from peft import LoraConfig, PeftModel, get_peft_model
    from sacrebleu.metrics import BLEU, CHRF

    TF = C.load_tokfix()
    dev_device = a.device
    rundir = a.rundir or a.out
    os.makedirs(a.out, exist_ok=True)
    os.makedirs(rundir, exist_ok=True)
    if a.mem_frac and dev_device.startswith("cuda"):
        torch.cuda.set_per_process_memory_fraction(a.mem_frac)
    torch.manual_seed(a.seed); random.seed(a.seed); np.random.seed(a.seed)

    def log(msg):
        print(time.strftime("%H:%M:%S"), msg, flush=True)

    if a.expect_data_sha256:
        got = C.sha256(a.data)
        assert got == a.expect_data_sha256, "data sha256 mismatch: %s" % got
    P = C.load_pairs(a.data)
    N = len(P)
    log("DATA rows %d sha256 %s" % (N, C.sha256(a.data)))

    if a.order:
        OJ = json.load(open(a.order))
        O = OJ["order"] if isinstance(OJ, dict) else OJ
        if a.prefix:
            assert len(O) >= a.prefix, (len(O), a.prefix)
            O = O[:a.prefix]
    else:
        O = list(range(N))
        random.Random(a.order_seed).shuffle(O)
        log("ORDER default seeded permutation seed %d" % a.order_seed)
    assert min(O) >= 0 and max(O) < N, "order index out of range"
    log("ORDER draws %d unique %d" % (len(O), len(set(O))))

    tok = AutoTokenizer.from_pretrained(a.base, **({"revision": a.revision} if a.revision else {}))
    EOS, PAD = tok.eos_token_id, tok.pad_token_id
    STOP = sorted({EOS, PAD})
    assert tok.eos_token == "<|endoftext|>", tok.eos_token

    def encode_pair(p):
        pid = tok(C.row_prompt(TF, p), add_special_tokens=False)["input_ids"]
        tid = tok(TF.encode_tgt(p["english"]), add_special_tokens=False)["input_ids"] + [EOS]
        return (pid + tid)[:a.max_len], ([-100] * len(pid) + tid)[:a.max_len]

    def collate(batch):
        m = max(len(x[0]) for x in batch)
        ids = torch.full((len(batch), m), PAD, dtype=torch.long)
        lab = torch.full((len(batch), m), -100, dtype=torch.long)
        att = torch.zeros((len(batch), m), dtype=torch.long)
        for i, (x, y) in enumerate(batch):
            ids[i, :len(x)] = torch.tensor(x); lab[i, :len(y)] = torch.tensor(y); att[i, :len(x)] = 1
        return ids.to(dev_device), att.to(dev_device), lab.to(dev_device)

    t0 = time.time()
    ENC = [encode_pair(p) for p in P]
    LEN = [len(e[0]) for e in ENC]
    BO = []
    for s in range(0, len(O), a.window):
        BO.extend(sorted(O[s:s + a.window], key=lambda i: LEN[i]))  # stable: ties keep order
    assert sorted(BO) == sorted(O)
    log("BUCKET window %d tokenize %.1fs mean_len %.1f" % (a.window, time.time() - t0, float(np.mean(LEN))))

    DEV = []
    if a.dev:
        DEV = C.load_pairs(a.dev)
        if a.dev_indices:
            keep = json.load(open(a.dev_indices))
            keep = keep["indices"] if isinstance(keep, dict) else keep
            DEV = [DEV[i] for i in keep]

    kw = {"revision": a.revision} if a.revision else {}
    m = AutoModelForCausalLM.from_pretrained(a.base, dtype=torch.bfloat16, attn_implementation="sdpa", **kw)
    if a.init_adapter:
        model = PeftModel.from_pretrained(m, a.init_adapter, is_trainable=True)
        log("INIT adapter %s" % a.init_adapter)
    else:
        cfg = LoraConfig(r=a.lora_r, lora_alpha=a.lora_alpha, lora_dropout=a.lora_dropout, bias="none",
                         task_type="CAUSAL_LM",
                         target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"])
        model = get_peft_model(m, cfg)
    model.config.use_cache = False
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model.enable_input_require_grads()
    model = model.to(dev_device)
    trainable = [(n, p) for n, p in model.named_parameters() if p.requires_grad]
    assert all("lora_" in n for n, _ in trainable), "unexpected trainable non-LoRA parameter"
    tp = sum(p.numel() for _, p in trainable)
    log("trainable %s" % format(tp, ","))
    params = [p for _, p in trainable]

    def set_train_mode():
        model.train(); model.config.use_cache = False
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})

    def dev_eval(step):
        if not DEV:
            return None
        t = time.time()
        raw, hit = C.generate_prompts(model, tok, [C.row_prompt(TF, r) for r in DEV], "greedy_nr0",
                                      gen_batch=a.gen_batch, max_new=a.max_new, device=dev_device)
        preds = [C.decode_output(TF, x) for x in raw]
        refs = [C.score_norm(r["english"]) for r in DEV]
        rec = {"step": step, "n": len(DEV), "decode": "greedy_nr0",
               "chrF": round(CHRF().corpus_score(preds, [refs]).score, 2),
               "BLEU": round(BLEU().corpus_score(preds, [refs]).score, 2),
               "empty": sum(p == "" for p in preds), "no_eos": sum(not h for h in hit),
               "seconds": round(time.time() - t, 1)}
        with open(os.path.join(rundir, "dev_curve.jsonl"), "a") as f:
            f.write(json.dumps(rec) + "\n")
        log("DEV " + json.dumps(rec))
        set_train_mode()
        return rec

    best = {"chrF": -1.0, "step": None}
    saved = []

    def save_best(rec):
        nonlocal best
        score = rec["chrF"] if rec else 0.0
        if rec is None or score > best["chrF"]:
            best = {"chrF": score if rec else None, "step": rec["step"] if rec else None}
            bd = os.path.join(a.out, "best")
            shutil.rmtree(bd, ignore_errors=True)
            model.save_pretrained(bd)
            json.dump(best, open(os.path.join(bd, "best_metrics.json"), "w"))

    # worst-case smoke test: one forward/backward at micro-batch x max_len, then restore weights
    if a.micro_batch:
        MB = a.micro_batch
    elif a.no_smoke or not dev_device.startswith("cuda"):
        MB = 4
    else:
        init = {n: p.detach().to("cpu", copy=True) for n, p in trainable}

        def smoke(bs):
            opt = torch.optim.AdamW(params, lr=a.lr, weight_decay=0.0)
            g = torch.Generator().manual_seed(0)
            ids = torch.randint(1000, 5000, (bs, a.max_len), generator=g).to(dev_device)
            att = torch.ones_like(ids); lab = ids.clone(); lab[:, :a.max_len // 2] = -100
            torch.cuda.reset_peak_memory_stats(); set_train_mode()
            ok = True
            try:
                loss = model(input_ids=ids, attention_mask=att, labels=lab).loss
                loss.backward(); torch.nn.utils.clip_grad_norm_(params, a.max_grad_norm)
                opt.step(); opt.zero_grad(set_to_none=True); torch.cuda.synchronize()
            except torch.cuda.OutOfMemoryError:
                ok = False
            peak = torch.cuda.max_memory_allocated() / 1e9
            del opt; torch.cuda.empty_cache()
            with torch.no_grad():
                for n, p in trainable:
                    p.data.copy_(init[n].to(p.device))
            rec = {"batch": bs, "seq_len": a.max_len, "pass": ok, "peak_cuda_alloc_gb": round(peak, 2),
                   "mem_available_after_gb": round(mem_available_gb(), 1)}
            log("SMOKE " + json.dumps(rec))
            return rec

        s4 = smoke(4)
        if s4["pass"] and s4["peak_cuda_alloc_gb"] < a.smoke_limit_gb and (s4["mem_available_after_gb"] < 0 or s4["mem_available_after_gb"] > 16):
            MB = 4
        else:
            s2 = smoke(2)
            if not (s2["pass"] and s2["peak_cuda_alloc_gb"] < a.smoke_limit_gb):
                log("SMOKE both configs failed; abort"); sys.exit(4)
            MB = 2
        del init
    assert a.eff_batch % MB == 0
    ACC = a.eff_batch // MB
    total_steps = a.steps or math.ceil(len(BO) / a.eff_batch)
    SCHED = a.schedule_steps or total_steps
    RUN_STEPS = min(total_steps, a.max_steps) if a.max_steps else total_steps
    log("CHOSEN micro_batch=%d accum=%d eff=%d total_steps=%d" % (MB, ACC, a.eff_batch, total_steps))

    opt = torch.optim.AdamW(params, lr=a.lr, weight_decay=0.0)

    def lr_at(s):
        if s < a.warmup:
            return a.lr * (s + 1) / a.warmup
        pr = min(1.0, (s - a.warmup) / max(1, SCHED - a.warmup))
        return a.lr * (a.floor + (1 - a.floor) * 0.5 * (1 + math.cos(math.pi * pr)))

    def rotate():
        while len(saved) > a.keep_last:
            shutil.rmtree(saved.pop(0), ignore_errors=True)  # only this run's own step checkpoints

    if dev_device.startswith("cuda"):
        torch.cuda.reset_peak_memory_stats()
    tstart = time.time(); seen = 0; ptr = 0; curve = []; evals = []; mn = mem_available_gb()
    set_train_mode()
    if DEV:
        rec = dev_eval(0); evals.append(rec)
    save_best(evals[-1] if evals else None)
    for step in range(RUN_STEPS):
        for g_ in opt.param_groups:
            g_["lr"] = lr_at(step)
        acc_loss = 0.0
        for _ in range(ACC):
            rows = BO[ptr:ptr + MB]; ptr += MB
            if not rows:
                break
            ids, att, lab = collate([ENC[i] for i in rows])
            loss = model(input_ids=ids, attention_mask=att, labels=lab).loss / ACC
            loss.backward(); acc_loss += float(loss.detach())
            seen += len(rows)
        torch.nn.utils.clip_grad_norm_(params, a.max_grad_norm); opt.step(); opt.zero_grad(set_to_none=True)
        mn = min(mn, mem_available_gb())
        if (step + 1) % a.log_steps == 0 or step == 0:
            el = time.time() - tstart
            curve.append({"step": step + 1, "loss": round(acc_loss, 4), "lr": lr_at(step), "elapsed_s": round(el, 1), "samples": seen})
            log("step %d loss %.4f lr %.2e elapsed %.0fs samples %d min_mem_available %.1fG" % (step + 1, acc_loss, lr_at(step), el, seen, mn))
        if (step + 1) % a.eval_every == 0 and (step + 1) != RUN_STEPS:
            d = os.path.join(a.out, "checkpoint-%d" % (step + 1)); model.save_pretrained(d); saved.append(d)
            if DEV:
                rec = dev_eval(step + 1); evals.append(rec); save_best(rec)
            rotate()
    d = os.path.join(a.out, "checkpoint-%d" % RUN_STEPS); model.save_pretrained(d); tok.save_pretrained(d); saved.append(d)
    if DEV:
        rec = dev_eval(RUN_STEPS); evals.append(rec); save_best(rec)
    elif RUN_STEPS:
        save_best({"chrF": 0.0, "step": RUN_STEPS})
    rotate()
    wall = time.time() - tstart
    summ = {"stage": a.stage, "run_steps": RUN_STEPS, "total_steps": total_steps, "schedule_steps": SCHED,
            "micro_batch": MB, "accum": ACC, "eff_batch": a.eff_batch, "samples_seen": seen,
            "lr": a.lr, "warmup": a.warmup, "floor": a.floor, "wall_s": round(wall, 1),
            "min_mem_available_gb": round(mn, 1), "trainable": tp, "best": best, "evals": evals, "curve": curve}
    if dev_device.startswith("cuda"):
        summ["peak_cuda_alloc_gb"] = torch.cuda.max_memory_allocated() / 1e9
    json.dump(summ, open(os.path.join(rundir, "train_summary.json"), "w"), indent=1)
    log("TRAIN DONE " + json.dumps({k: v for k, v in summ.items() if k != "curve"}))


if __name__ == "__main__":
    main()
