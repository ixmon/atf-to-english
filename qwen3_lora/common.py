"""Shared helpers for the Qwen3-4B-Base LoRA ATF -> English pipeline (qwen3_lora).

Reproduces the input/output conventions of the published adapter
montycrypto/unread-atlas-cuneiform-atf-qwen3-4b-lora:

* Input normalisation: the repository's ``data/na/tokfix/tokfix.py`` (Unicode ATF -> CDLI-ASCII,
  ORACC/CDLI language-tag stripping, reversible `&`-escapes). `tokfix` imports two small helper
  modules (`atfutil`, `atfcodec`) and reads `tokenizer/tokfix_spec.json`; copies of the helpers
  and the `safe_chars` table it needs are vendored in `qwen3_lora/vendor` so a fresh clone works.
* Prompt (translation rows): `translate Akkadian to English: <tokfix ATF>\nEnglish: `
* Prompt (auxiliary name-transliteration rows): `transliterate name to English: <tokfix ATF>\nEnglish: `
* Target: `tokfix.encode_tgt(english)` followed by `<|endoftext|>`; loss only on target + EOS.
* Output: cut at the first stop token, strip, undo `&`-escapes, then apply the scoring normaliser.
"""
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
VENDOR = os.path.join(HERE, "vendor")
TOKFIX_DIR = os.path.join(REPO, "data", "na", "tokfix")

PREFIX = "translate Akkadian to English: "
AUX_PREFIX = "transliterate name to English: "
DELIM = "\nEnglish: "
BASE_MODEL = "Qwen/Qwen3-4B-Base"
BASE_REVISION = "906bfd4b4dc7f14ee4320094d8b41684abff8539"
ADAPTER_REPO = "montycrypto/unread-atlas-cuneiform-atf-qwen3-4b-lora"


def load_tokfix():
    """Import the repository tokfix with the vendored helpers available (never shadows a local install)."""
    for p in (VENDOR, TOKFIX_DIR):
        if p not in sys.path:
            sys.path.append(p)
    import tokfix as TF  # noqa: E402
    vend_spec = os.path.join(VENDOR, "tokfix_spec.json")
    local_spec = os.path.join(TF.TOKDIR, "tokfix_spec.json")
    if not os.path.exists(local_spec) and os.path.exists(vend_spec):
        TF.TOKDIR = VENDOR  # only used lazily by tokfix.spec() for the safe_chars table
    return TF


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def load_pairs(path):
    d = json.load(open(path, encoding="utf-8"))
    return d["pairs"] if isinstance(d, dict) else d


def is_aux(p):
    return (p.get("prov") or {}).get("task") == "name_transliteration"


def row_prompt(TF, p):
    """Training/eval prompt for a stored pair (same rule as the run scripts)."""
    if is_aux(p):
        return AUX_PREFIX + TF.encode_input(p["atf"]) + DELIM
    return TF.model_input(p["atf"]) + DELIM


def line_prompt(TF, atf, normalize=True):
    """Prompt for a user-supplied line. normalize=True converts Unicode ATF to tokfix CDLI-ASCII (+ escapes).
    The task prefix is added exactly once here (tokfix.model_input already contains it)."""
    body = TF.encode_input(atf) if normalize else (atf or "")
    return PREFIX + body + DELIM


def decode_output(TF, text):
    """Undo escapes and apply the shared scoring normaliser (compat map + NFC + whitespace collapse)."""
    from textnorm import norm_for_scoring
    return norm_for_scoring(TF.decode(text))


def score_norm(text):
    from textnorm import norm_for_scoring
    return norm_for_scoring(text)


def make_suffix_no_repeat(ngram_size, prompt_len):
    """no_repeat_ngram_size over generated tokens only (positions >= prompt_len). Prompt n-grams never ban anything."""
    from transformers import LogitsProcessor

    class _SuffixNoRepeatNGram(LogitsProcessor):
        def __init__(self, n, prompt_len):
            self.n = int(n)
            self.prompt_len = int(prompt_len)

        def __call__(self, input_ids, scores):
            suffix = input_ids[:, self.prompt_len:]
            if self.n <= 0 or suffix.shape[1] < self.n:
                return scores
            k = self.n - 1
            out = scores.clone()
            for i in range(suffix.shape[0]):
                seq = suffix[i].tolist()
                L = len(seq)
                table = {}
                for j in range(0, L - k):
                    table.setdefault(tuple(seq[j:j + k]), set()).add(seq[j + k])
                banned = table.get(tuple(seq[L - k:]) if k > 0 else ())
                if banned:
                    out[i, sorted(banned)] = -float("inf")
            return out

    return _SuffixNoRepeatNGram(ngram_size, prompt_len)


RECIPES = {
    # name: (num_beams, suffix_no_repeat)
    "greedy_nr0": (1, 0),
    "beam4_snr3": (4, 3),
}


def generate_prompts(model, tok, prompts, recipe="greedy_nr0", gen_batch=8, max_new=512, max_length=1024, device=None):
    """Decode prompts as the evaluation scripts did: left padding, length-sorted batches (gen_batch for greedy,
    gen_batch // 2 for beam search), max_new_tokens 512, stop on eos or pad. Returns (raw_texts, eos_flags)."""
    import torch
    from transformers import LogitsProcessorList
    beams, snr = RECIPES[recipe]
    device = device or next(model.parameters()).device
    prev_side = tok.padding_side
    tok.padding_side = "left"
    stop = sorted({tok.eos_token_id, tok.pad_token_id})
    lens = [len(tok(p, add_special_tokens=False)["input_ids"]) for p in prompts]
    order = sorted(range(len(prompts)), key=lambda i: lens[i])
    out = [None] * len(prompts)
    hit = [False] * len(prompts)
    gb = gen_batch if beams == 1 else max(1, gen_batch // 2)
    with torch.no_grad():
        for s in range(0, len(order), gb):
            idx = order[s:s + gb]
            enc = tok([prompts[i] for i in idx], add_special_tokens=False, return_tensors="pt",
                      padding=True, truncation=True, max_length=max_length).to(device)
            kw = dict(max_new_tokens=max_new, do_sample=False, num_beams=beams, eos_token_id=stop,
                      pad_token_id=tok.pad_token_id, use_cache=True)
            if snr > 0:
                kw["logits_processor"] = LogitsProcessorList([make_suffix_no_repeat(snr, enc["input_ids"].shape[1])])
            g = model.generate(**enc, **kw)[:, enc["input_ids"].shape[1]:]
            for j, i in enumerate(idx):
                seq = g[j].tolist()
                cut = len(seq)
                for k, t in enumerate(seq):
                    if t in stop:
                        cut = k
                        hit[i] = True
                        break
                out[i] = tok.decode(seq[:cut], skip_special_tokens=True).strip()
    tok.padding_side = prev_side
    return out, hit


def load_adapter_model(base, adapter, revision=None, device="cuda", attn_implementation="sdpa"):
    """bf16 base + PEFT adapter. The default autocast_adapter_dtype keeps the LoRA weights in float32 (reference eval)."""
    import torch
    from transformers import AutoTokenizer, AutoModelForCausalLM
    from peft import PeftModel
    kw = {"revision": revision} if revision else {}
    tok = AutoTokenizer.from_pretrained(base, **kw)
    m = AutoModelForCausalLM.from_pretrained(base, dtype=torch.bfloat16, attn_implementation=attn_implementation, **kw)
    model = PeftModel.from_pretrained(m, adapter)
    if device:
        model = model.to(device)
    model.eval()
    model.config.use_cache = True
    return tok, model
