# Qwen3-4B-Base LoRA: reproduction guide

Published adapter: [montycrypto/unread-atlas-cuneiform-atf-qwen3-4b-lora](https://huggingface.co/montycrypto/unread-atlas-cuneiform-atf-qwen3-4b-lora)
(Epoch 2 best checkpoint). Findings: [DISCOVERIES.md](DISCOVERIES.md). Data: [DATA_PREPARATION.md](DATA_PREPARATION.md).

## Install

```bash
uv sync                                   # repository environment (T5 recipes)
pip install "peft==0.22.0" "sacrebleu>=2.6"   # extra packages for the LoRA code
```

The recorded runs used peft 0.22.0, transformers 5.12.0 and torch 2.12.0. `pyproject.toml` is unchanged.

## Inference

```bash
python qwen3_lora/infer_lora.py --text "lugal-e e2-gal mu-un-du3" --recipe greedy_nr0
# The king built the palace,
python qwen3_lora/infer_lora.py --input lines.txt --recipe beam4_snr3 --out translations.txt
python qwen3_lora/infer_lora.py --json eval_pairs.json --out hyps.json --recipe beam4_snr3
```

Unicode ATF is converted to CDLI-ASCII automatically (`š` -> `sz`, `ṣ` -> `s,`, `ṭ` -> `t,`, subscripts, half
brackets). Output escapes are decoded. Use `--adapter` for a local adapter folder and `--base` for a local base model.

## Training

```bash
# orders
python qwen3_lora/build_order.py epoch1-prefix --schedule order_v5b.json --draws 444320 --out order_epoch1.json
python qwen3_lora/build_order.py epoch2-coverage --data train.json --epoch1-order order_epoch1.json --out order_epoch2.json
# or, without the v5b schedule:
python qwen3_lora/build_order.py permutation --data train.json --seed 42 --out order_perm.json

# Epoch 1: fresh LoRA, lr 2e-4, warmup 300, cosine to 10%
python qwen3_lora/train_lora.py --stage epoch1 --base Qwen/Qwen3-4B-Base --revision 906bfd4b4dc7f14ee4320094d8b41684abff8539 \
    --data train.json --order order_epoch1.json --dev dev.json --out runs/epoch1

# Epoch 2: continue from Epoch 1 best, lr 5e-5, warmup 200, cosine to 5e-6
python qwen3_lora/train_lora.py --stage epoch2 --data train.json --order order_epoch2.json \
    --init-adapter runs/epoch1/best --dev dev.json --out runs/epoch2
```

| Setting | Epoch 1 | Epoch 2 |
|---|---|---|
| Initialisation | Qwen/Qwen3-4B-Base, new LoRA | Epoch 1 best adapter |
| LoRA | r=32, alpha=64, dropout 0, attention + MLP projections | same |
| Learning rate | 2e-4, warmup 300, cosine to 2e-5 | 5e-5, warmup 200, cosine to 5e-6 |
| Steps | 13,885 (444,320 draws) | 13,885 (444,320 draws) |
| Effective batch | 32 (micro-batch 4 x accumulation 8) | same |
| Max sequence length | 1024 | 1024 |
| Length bucketing | window 2,048 | window 2,048 |
| Optimiser | AdamW, weight decay 0, grad clip 1.0 | same |
| Seed | 42 | 42 |
| Best checkpoint | dev chrF, step 12500 | dev chrF, step 13885 |

The development subset used in the recorded runs was a fixed 400-row sample of the internal val_site headline slice.
Any held-out development file in the same row format works with `--dev`; without `--dev`, the final checkpoint is
saved as `best/`.

## Evaluation

```bash
python qwen3_lora/infer_lora.py --json eval_pairs.json --out hyps_beam4.json --recipe beam4_snr3
python qwen3_lora/score.py hyps_beam4.json --exclude-train-exact train.json
```

`score.py` reports chrF, BLEU and vnorm_fixed numbers for all rows and, with `--exclude-train-exact`, for the rows
whose source does not exactly match a training source.

## Release packaging

```bash
python qwen3_lora/sanitize_adapter_config.py runs/epoch2/best/adapter_config.json --out adapter_release/adapter_config.json
```

This replaces a local `base_model_name_or_path` with `Qwen/Qwen3-4B-Base`. Load the adapter with PEFT on the bf16 base
and do not call `merge_and_unload()` if you want the reference outputs (see DISCOVERIES.md, section 4).

## Code map

| File | Purpose |
|---|---|
| `qwen3_lora/common.py` | tokfix loading, prompts, output decoding, decode recipes, suffix-only no-repeat processor |
| `qwen3_lora/train_lora.py` | LoRA training for Epoch 1 and Epoch 2 |
| `qwen3_lora/build_order.py` | order builders (permutation, Epoch 1 prefix, Epoch 2 coverage) |
| `qwen3_lora/infer_lora.py` | translation of lines or JSON pair files |
| `qwen3_lora/score.py` | chrF, BLEU, vnorm_fixed, `--exclude-train-exact` |
| `qwen3_lora/vnorm.py` | vnorm_fixed number scoring |
| `qwen3_lora/sanitize_adapter_config.py` | adapter config clean-up |
| `qwen3_lora/vendor/` | helper modules imported by tokfix (`atfutil`, `atfcodec`), `textnorm`, `normalize_numbers`, and the tokfix `safe_chars` table |
