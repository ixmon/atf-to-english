# Data preparation for the Qwen3-4B-Base LoRA model

The published adapter was trained on the "v5b clean pool": `train.json`, **444,303 rows**, sha256
`777331f08b520af4e5085a80706dc16a7ba44b3ba26cb5fb87f2e5f34453a1d9`. The training data is not distributed in this
repository. This page describes how the pool was built so that it can be rebuilt from the public sources, and states
which inputs are internal snapshots.

## Row format

```json
{"pairs": [
  {"atf": "1(disz) udu", "english": "1 sheep", "prov": {"family": "cdli", "license": "CDLI (reuse with citation)", "status": "CLEAR"}},
  {"atf": "...", "english": "...", "prov": {"task": "name_transliteration"}}
]}
```

* `atf`: the source line, optionally followed by neighbouring-line context ` =P= <previous line>` and
  ` =N= <next line>`, and English gloss hints ` =G= <glosses>`. In the v5b pool 206,560 rows carry context.
* `english`: the reference translation.
* `prov`: provenance (source family, licence label, status, tablet id where known). Only `prov.task` affects training:
  rows with `task == "name_transliteration"` (14,774 rows) use the prompt `transliterate name to English: `.

Training applies `tokfix` encoding again at load time, so rows may be stored raw or already normalised.

## Sources and licences

| Source | Licence label in the pool |
|---|---|
| ORACC editions | CC BY-SA 3.0 |
| CDLI translations | reuse with citation |
| CuneiformTranslators | MIT |
| ePSD2 name glosses | CC0 |
| Synthetic rows built from the inventories above | derived from those sources |

By source family, 289,999 rows trace to ORACC, 64,711 to CDLI and 46,362 to CuneiformTranslators (families overlap on
mixed rows); 77,357 rows are synthetic variants built from these sources.

| Provenance status | Rows |
|---|---:|
| CLEAR | 232,817 |
| SAAO_BYSA | 52,599 |
| GREY_AUDIT_CLEAN | 49,902 |
| CDLI_UNNAMED_ADDBACK | 22,958 |
| GREY | 22,250 |
| UNMATCHED (reclaimed chunks) | 17,648 |
| AUX (name transliteration) | 14,774 |
| SYNTHETIC | 11,170 |
| CDLI_UR3_ADDBACK | 11,054 |
| RINAP_BYSA | 4,673 |
| CDLI witness alignments | 4,458 |
| Total | 444,303 |

## Exclusions

* Non-commercial material is excluded. 652 AkkLove rows (CC BY-NC-ND) were removed, and a scan of the provenance
  licence strings finds 0 rows labelled NC / non-commercial.
* 376 rows matching an internal strict-drop list were removed.
* eBL material is not part of this pool. (The older T5 recipes in this repository use eBL pairs; those are a separate
  data lineage.)
* Evaluation sets are kept out of training by a leak check ("LeakGuard") that compares tablet ids and normalised
  source text against the held-out sets. Its positive controls passed 50/50.

## Deduplication

Only exact duplicates are removed when pools are combined (normalised ATF + English key). Near-duplicates are **not**
removed from training. Instead, at scoring time `--exclude-train-exact` drops evaluation rows whose source exactly
matches a training source, and both the full and the filtered scores are reported.

## What an external rebuild needs

The pool was assembled by internal build scripts from pinned snapshots of the sources above, plus internal audit
inputs: provenance and licence tables, the strict-drop list, and the leak-check index built from the held-out sets.
Those audit inputs and the held-out sets are not published. A rebuild from public sources can follow the same rules
(sources and licences above, NC and eBL exclusion, exact deduplication, leak check against your own held-out split),
but it will not be byte-identical to `train.json`, and scores will differ accordingly.

The Epoch 1 order was the first 444,320 draws of a block schedule (`order_v5b`, sha256
`36f43d0c0bdb28aae06416d5eb39f5681724b43c1fd24f667a32f78e99a4ba52`) that is also not distributed. Without it, Epoch 1
can be approximated with a seeded permutation (`build_order.py permutation`), but Epoch 2's coverage order depends on
which rows Epoch 1 missed, so the published adapter cannot be reproduced bit-for-bit from public inputs alone.
