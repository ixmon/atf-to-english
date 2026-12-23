# Discoveries from the Qwen3-4B-Base LoRA runs

This note records what the Qwen3-4B-Base LoRA experiments (Epoch 1, Epoch 2, Epoch 3) showed, with the numbers as
measured. The published adapter, [montycrypto/unread-atlas-cuneiform-atf-qwen3-4b-lora](https://huggingface.co/montycrypto/unread-atlas-cuneiform-atf-qwen3-4b-lora),
is the Epoch 2 checkpoint (`ckpt/best`, step 13885 of Epoch 2). Reproduction steps are in [QWEN3_LORA.md](QWEN3_LORA.md).

Metric conventions: chrF and BLEU are sacrebleu corpus scores after the shared scoring normaliser is applied to both
hypothesis and reference. "full" is every row of a slice; "filtered" drops rows whose source exactly matches a training
source (`--exclude-train-exact`). The value-normalised number score is `vnorm_fixed` (share of reference numbers
reproduced). Bootstrap intervals are paired tablet bootstraps, 1,000 resamples, seed 7.

## 1. A block schedule is not an epoch: 102,628 of 444,303 rows were never seen in Epoch 1

Epoch 1 reused the training order built for the earlier T5-large run on the same pool (`order_v5b`). That order is a
576,000-draw block schedule with repeats and quota adjustments, not a permutation. Epoch 1 consumed its first
444,320 draws (13,885 steps x effective batch 32). Those draws covered only **341,675** of the **444,303** training rows,
so **102,628 rows (23.1%) were never trained on**. A startup assertion that assumed the order was a permutation failed
on the first launch and was replaced by this prefix rule, which is how the gap went unnoticed until the order was audited.

Epoch 2 fixed coverage instead of sampling: the 102,628 unseen rows were shuffled (seed 20261221) and placed first,
followed by the 341,675 previously seen rows shuffled (seed 20261222), then 17 wrap-around draws so the stream is again
444,320 draws. Every row was seen at least once. `qwen3_lora/build_order.py epoch2-coverage` rebuilds this order exactly.

| val_site headline chrF | Epoch 1 | Epoch 2 | delta | 95% CI |
|---|---:|---:|---:|---|
| beam4_snr3, full (n=1198) | 52.80 | 54.53 | +1.72 | [+0.90, +2.63] |
| beam4_snr3, filtered (n=924) | 50.27 | 51.97 | +1.70 | [+0.78, +2.66] |
| greedy_nr0, full (n=1198) | 52.30 | 53.51 | +1.22 | [+0.36, +2.10] |
| greedy_nr0, filtered (n=924) | 49.89 | 50.87 | +0.98 | [+0.07, +1.87] |

| val_mix_dedup chrF | Epoch 1 | Epoch 2 | delta | 95% CI |
|---|---:|---:|---:|---|
| beam4_snr3, full (n=1942) | 56.66 | 59.99 | +3.33 | [+2.66, +4.16] |
| beam4_snr3, filtered (n=1316) | 54.37 | 56.71 | +2.34 | [+1.54, +3.12] |
| greedy_nr0, full (n=1942) | 56.00 | 59.79 | +3.79 | [+2.83, +4.73] |
| greedy_nr0, filtered (n=1316) | 53.62 | 56.55 | +2.93 | [+1.87, +4.11] |

Epoch 2 changed two things at once relative to Epoch 1: full coverage of the pool, and a lower learning rate
(5e-5 instead of 2e-4, warmup 200 instead of 300). The gain cannot be attributed to coverage alone.

Lesson: always count unique rows actually consumed by an "epoch". A schedule inherited from another model can silently
skip a large part of the pool.

## 2. Epoch 3 did not improve on Epoch 2: stop at two epochs

Epoch 3 continued from the Epoch 2 best adapter with a fresh uniform permutation (seed 20261223) and lr 2e-5
(warmup 200, cosine to 1e-6). The 400-row development curve (greedy, dev chrF) never rose above its starting value:

| Epoch 3 step | 0 | 2500 | 5000 | 7500 | 10000 | 12500 | 13885 |
|---|---:|---:|---:|---:|---:|---:|---:|
| dev400 chrF | 54.24 | 54.19 | 53.53 | 53.06 | 53.35 | 53.57 | 53.56 |

The best Epoch 3 checkpoint is step 0, and its adapter weights are byte-identical (same sha256
`2ff11317f51263600ca6f5fd98d28360a7b19e83d99b5a5742843bf4d3efe489`) to the Epoch 2 best. Its dev and held-out-style
evaluation scores equal Epoch 2 exactly (paired delta 0.00, CI [0.00, 0.00]). Two epochs is the stopping point for this recipe.

## 3. greedy_nr0 vs beam4_snr3

| Recipe | Settings | Speed |
|---|---|---|
| `greedy_nr0` | greedy, `no_repeat_ngram_size=0` | dev val_site + val_mix_dedup (3,949 rows): 1,482 s vs 2,992 s, 2.02x faster |
| `beam4_snr3` | 4 beams, suffix-only no-repeat 3-gram | held-out gate_965 + test_site_final (2,974 rows): 591 s vs 1,411 s, 2.39x faster for greedy_nr0 |

Development sets (Epoch 2 adapter):

| Slice | n | beam4_snr3 chrF | greedy_nr0 chrF |
|---|---:|---:|---:|
| val_site headline, full | 1198 | 54.53 | 53.51 |
| val_site headline, filtered | 924 | 51.97 | 50.87 |
| val_site link-clean, full | 1099 | 53.97 | 52.97 |
| val_mix_dedup, full | 1942 | 59.99 | 59.79 |
| val_mix_dedup, filtered | 1316 | 56.71 | 56.55 |

Held-out test sets (each evaluated once, Epoch 2 adapter):

| Test set | Decode | n | chrF | BLEU | filtered n | filtered chrF | filtered BLEU | vnorm_fixed numbers |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| test_site_final | beam4_snr3 | 2009 | 59.41 | 42.42 | 1563 | 57.06 | 40.89 | 92.65% (668/721) |
| test_site_final | greedy_nr0 | 2009 | 60.91 | 45.61 | 1563 | 58.55 | 43.86 | 95.15% (686/721) |
| gate_965 | beam4_snr3 | 965 | 37.98 | 18.22 | 964 | 37.93 | 18.17 | 47.85% (156/326) |
| gate_965 | greedy_nr0 | 965 | 36.99 | 18.68 | 964 | 36.89 | 18.50 | 47.55% (155/326) |

test_site_final by language (full): beam4_snr3 Sumerian 52.79 chrF (n=937), Akkadian 65.15 chrF (n=886);
greedy_nr0 Sumerian 53.68, Akkadian 67.35.

Observations:

* On the development sets and on gate_965, beam4_snr3 has the higher chrF. On test_site_final, greedy_nr0 is higher by
  1.50 chrF, 3.19 BLEU and 2.50 percentage points of vnorm_fixed numbers. The better recipe depends on the test set.
* greedy_nr0 produced 10 outputs without EOS (runaway loops) on val_mix_dedup (1,942 rows), and 0 on val_site,
  test_site_final and gate_965. beam4_snr3 produced 0 on all four sets. The suffix-only constraint blocks repeated
  3-grams in the generated text without banning n-grams that occur in the ATF prompt.
* Both recipes produced 0 rows containing literal `&u....` escapes and 0 empty outputs on all four sets.
* On the 167 name-bearing gate_965 rows for which earlier B2c predictions were saved, beam4_snr3 scored 42.17 chrF vs
  B2c 39.52: +2.65 [+0.73, +4.39] (119 tablets); filtered intersection n=166: 42.00 vs 39.29, +2.71 [+0.71, +4.53].
  greedy_nr0 scored 40.50 vs 39.52: +0.98 [-0.92, +2.86]; filtered intersection: 40.08 vs 39.29, +0.79 [-1.19, +2.58].

## 4. Ship the PEFT adapter, not merged weights

The canonical artifact is the PEFT LoRA adapter: `adapter_model.safetensors`, 264,308,896 bytes (264.3 MB), sha256
`2ff11317f51263600ca6f5fd98d28360a7b19e83d99b5a5742843bf4d3efe489`. PEFT keeps the 504 LoRA tensors (66,060,288
parameters) in float32 and adds the LoRA update to the bf16 base in float32.

Parity was checked on the first 32 val_site headline rows, beam4_snr3, replaying the original evaluation batches:

| Comparison | Exact output matches |
|---|---|
| PEFT adapter vs saved Epoch 2 outputs | 32/32 |
| bf16 merged model vs saved Epoch 2 outputs | 24/32 (chrF 48.64 vs 50.17 on those rows) |

A bf16 merge rounds the update to bf16; the resulting logit differences (about 0.1 on average, up to 1.0625 maximum
absolute difference over the first 4 rows) are enough for beam search to pick different continuations on some rows.
With standalone 32-row batching instead of the original batches, the merged model matched the saved outputs on 26/32
rows and live PEFT on 23/32, while live PEFT matched the saved outputs on only 27/32: batch composition alone changes
some beam-search outputs.

An fp16 merge was not produced. fp16 has a 5-bit exponent and a maximum finite value of 65,504, which leaves little
headroom for outlier activations.

A hand-written float32 "sidecar" loader (forward hooks applying the float32 LoRA delta on top of the bf16 base) ran
without NaN/Inf but did not reproduce PEFT: maximum absolute logit difference 1.15625 on non-padding positions (mean
0.0768), and under beam4_snr3 it changed the leading capitalisation of one of two smoke-test lines. Use PEFT itself.

## 5. Model comparison

Development sets, chrF (full / filtered):

| Model | val_site headline (n=1198 / 924) | val_mix_dedup (n=1942 / 1316) |
|---|---|---|
| Qwen3-4B LoRA Epoch 2, beam4_snr3 | 54.53 / 51.97 | 59.99 / 56.71 |
| Qwen3-4B LoRA Epoch 2, greedy_nr0 | 53.51 / 50.87 | 59.79 / 56.55 |
| Qwen3-4B LoRA Epoch 1, beam4_snr3 | 52.80 / 50.27 | 56.66 / 54.37 |
| T5-large v5b, beam4 nr3 | 52.36 / 49.47 | 54.87 / 51.88 |
| T5-large v5b, greedy nr3 | 51.27 / 48.44 | 54.22 / 51.30 |

Epoch 2 beam4_snr3 vs T5-large v5b beam4 nr3: val_site headline +2.17 [+1.05, +3.29] full, +2.50 [+1.34, +3.75]
filtered; val_mix_dedup +5.13 [+4.20, +5.99] full, +4.83 [+3.75, +5.96] filtered.

Comparison with B2c (an earlier model trained on a different pool) needs care, because B2c's training data overlaps
many val_site rows:

| Comparison (chrF) | n | Epoch 2 | B2c | delta | 95% CI |
|---|---:|---:|---:|---:|---|
| beam4_snr3, val_site headline full | 1198 | 54.53 | 56.41 | -1.89 | [-3.48, -0.36] |
| beam4_snr3, val_site headline filtered intersection | 599 | 54.13 | 52.76 | +1.37 | [-0.02, +2.79] |
| beam4_snr3, shared_unseen fixed slice | 539 | 54.84 | 53.34 | +1.50 | [-0.00, +3.19] |
| greedy_nr0, val_site headline full | 1198 | 53.51 | 56.41 | -2.90 | [-4.43, -1.47] |
| greedy_nr0, val_site headline filtered intersection | 599 | 52.97 | 52.76 | +0.22 | [-1.10, +1.69] |
| greedy_nr0, shared_unseen fixed slice | 539 | 53.43 | 53.34 | +0.09 | [-1.40, +1.82] |

On the full val_site headline B2c scores higher; on rows unseen by either training set the difference reverses or
disappears, and none of the unseen-row intervals excludes 0. Within shared_unseen, the 84 rows (28 tablets) whose
tablets are unseen by both training sets scored 41.87 chrF (beam4_snr3) and 40.08 (greedy_nr0), vs B2c 39.47 and
T5-large v5b 37.83 (beam4) / 38.40 (greedy).

shared_unseen vs T5-large v5b (fixed slice, n=539): beam4_snr3 54.84 vs 51.80, +3.04 [+1.67, +4.50].

vnorm_fixed numbers, Epoch 2: val_site headline beam4_snr3 90.82% (277/305), greedy_nr0 89.18% (272/305);
val_mix_dedup beam4_snr3 83.33% (1120/1344), greedy_nr0 85.42% (1148/1344).

## 6. Encoding, prompt and scorer pitfalls

* **Prompt prefix added twice.** `tokfix.model_input()` already prepends `translate Akkadian to English: `. A smoke
  test that added the prefix again produced `translate Akkadian to English: translate Akkadian to English: ...`.
  Build prompts with one helper and check the rendered prompt before a long run.
* **Escapes must be decoded.** Model outputs can contain reversible `&`-escapes (for example `&u0161`). Decode them
  (`tokfix.decode`) before scoring; otherwise escaped characters are scored as literal text.
* **Same normaliser on both sides.** References and hypotheses go through the same scoring normaliser
  (`textnorm.norm_for_scoring`: compatibility-character map, NFC, whitespace collapse).
* **`TOKFIX_NO_PREFIX` and related switches** change tokfix behaviour for other experiments. The Qwen3 runs used the
  default prefix; leave these environment variables unset when reproducing.
* **Number score versions.** The saved `--exclude-train-exact` output also contains a legacy
  `value_normalised_numbers` field (for example 82.7 on val_mix_dedup for beam4_snr3) computed with an incomplete list
  of spelled-out numbers. Reports use `vnorm_fixed` (83.33 on the same slice). Do not mix the two.
* **Always report full and filtered.** Full val_site favours models whose training data overlaps it; the filtered and
  shared-unseen views can reverse a ranking (see section 5).
* **Beam search and batching.** Left padding depends on the other sequences in the batch, so beam-search outputs can
  change with batch composition (section 4).

## 7. Training on a single GPU or unified-memory machine

* LoRA only: r=32, alpha=64, dropout 0, on `q_proj k_proj v_proj o_proj gate_proj up_proj down_proj`; embeddings and
  `lm_head` frozen; 66,060,288 trainable parameters. Base weights in bf16.
* Gradient checkpointing (non-reentrant) with `use_cache=False` and `enable_input_require_grads()`.
* `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` reduces fragmentation.
* Before the full run, a worst-case smoke step (micro-batch 4, sequence length 1024, random tokens) checks peak memory;
  micro-batch 4 x accumulation 8 is used if it passes under 24 GB peak allocated, otherwise micro-batch 2 x 16. The
  smoke weights are restored afterwards. Epoch 2 smoke: peak allocated 16.61 GB.
* Epoch 2 training: peak allocated 17.44 GB, peak reserved 19.71 GB, 62,065 s wall time (about 17.3 h), 7.16 samples/s.
* On unified-memory systems the GPU shares system RAM, so a watchdog that samples `MemAvailable` (stop below 16 GB)
  and free disk (stop below 20 GB) and ends only its own training process protects the rest of the machine.
* Windowed length bucketing (window 2,048) cut padding: pad ratio at micro-batch 4 fell from 1.93 to 1.01 in Epoch 2.
* Keep the best checkpoint by development chrF plus the last 2 step checkpoints.
