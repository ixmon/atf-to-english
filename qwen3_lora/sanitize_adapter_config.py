#!/usr/bin/env python3
"""Rewrite base_model_name_or_path in a PEFT adapter_config.json to the public base model id.

  python qwen3_lora/sanitize_adapter_config.py runs/epoch2/best/adapter_config.json --out adapter_release/adapter_config.json

Only that one field is changed; the adapter weights are not touched.
"""
import argparse
import json


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("config")
    ap.add_argument("--base", default="Qwen/Qwen3-4B-Base")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    cfg = json.load(open(a.config))
    before = cfg.get("base_model_name_or_path")
    cfg["base_model_name_or_path"] = a.base
    json.dump(cfg, open(a.out, "w"), indent=2)
    print(json.dumps({"changed": before != a.base, "base_model_name_or_path": a.base}))


if __name__ == "__main__":
    main()
