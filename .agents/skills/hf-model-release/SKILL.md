---
name: hf-model-release
description: >-
  Publish, update, and audit LocalCPA Hugging Face GGUF repositories (`mzeidan/LocalCPA-*`),
  model card YAML metadata, canonical GitHub header backlinks, SHA-256 LFS pins, and
  `local_llm_runtime.py` tier sync. Activate whenever uploading a new GGUF, editing a
  Hugging Face model card, or promoting a checkpoint into LocalCPA's 1-click offline AI tiers.
---

# LocalCPA Hugging Face Model Release & Card Standard

Follow this checklist whenever creating or updating any `mzeidan/LocalCPA-*` repository on Hugging Face so every model is indexed under HF's GGUF filters, links back to `mozap01/localcpa`, and matches LocalCPA's pinned SHA-256 digests.

## 1. Upload Host & Credentials (`desktop` Only)

- Hugging Face auth (`mzeidan`) and GGUF build artifacts live on **`desktop`** (`ssh desktop`), **not** on the MacBook:
  - **CLI:** `/home/m/.local/bin/hf`
  - **Python SDK (`huggingface_hub`):** `/home/m/.hf-cli/venv/bin/python`
- Never copy multi-GB `.gguf` files to the MacBook just to upload them; push directly from `desktop` using `HfApi().upload_file(...)`.

## 2. Mandatory YAML Frontmatter (Prevents Unindexed `0`-Download Cards)

Every `README.md` **MUST** include `library_name: gguf` and `pipeline_tag: text-generation` in its YAML header. Omitting either drops the repo from Hugging Face's `GGUF` / `Text Generation` search filters and hides HF's native **"Use this model" (`llama.cpp` / `Ollama`)** button:

```yaml
---
license: apache-2.0
base_model: Qwen/Qwen3.5-9B          # or Qwen/Qwen3.5-35B-A3B, etc.
base_model_relation: finetune        # use `quantized` for carved+quantized MoE derivatives if required by HF validator
language:
  - en
pipeline_tag: text-generation
library_name: gguf
tags:
  - localcpa
  - accounting
  - cpa
  - bookkeeping
  - tax
  - gaap
  - gasb
  - single-audit
  - irc-7216
  - tool-calling
  - gguf
---
```

## 3. Mandatory Above-the-Fold Header Link Bar & Runtime Callout

Place this exact plain-Markdown link bar (no `shields.io` badge SVGs) immediately below `# <Model Title>` so every visitor landing from HF search sees the canonical repo and 1-click desktop app above the fold on desktop and mobile:

```markdown
# LocalCPA-<Model-Name> (<Quant> GGUF)

[**GitHub (`mozap01/localcpa`)**](https://github.com/mozap01/localcpa) · [**Desktop App (macOS & Windows)**](https://github.com/mozap01/localcpa/releases/latest) · [**PyPI (`pip install localcpa`)**](https://pypi.org/project/localcpa/) · [**CPA Eval (`mozap.io/plug`)**](https://mozap.io/plug)
```

Card body requirements:
1. **Canonical GitHub URL only:** Always link `https://github.com/mozap01/localcpa` (never legacy `github.com/mfzeidan/localcpa`).
2. **Deterministic runtime pairing note:** State near the top that these weights pair with **LocalCPA** (1-click Desktop App or 73-tool MCP/CLI server) so statement tie-outs (`opening + Σ = closing`), ledger postings, and IRS/GAAP/GASB tables execute in deterministic `Decimal` tools (`never auto-posts`).
3. **Hardware tier cross-links & supersession banner:** Cross-link the active Tier-1 (`9B`), Tier-2 (`18B-A3B` MoE), and Tier-3 (`35B-A3B` MoE) repos. When a new checkpoint supersedes an older HF repo, update the older repo's `README.md` with a top `> **Newer generation available:** ...` blockquote pointing to the new repo.
4. **Exact file sizes, SHA-256 digests, `llama-server` flags, & Explicit Scope Boundaries:** Document exact byte count + SHA-256 for every `.gguf` (and optional `mmproj-*.gguf`), recommended `--reasoning-budget 512` `llama-server` flags, and the `Explicit Scope Boundaries` disclaimer (complementary to tax-filing software and CPA judgment).

## 4. Syncing 1-Click Desktop Tiers (`local_llm_runtime.py`)

If promoting the model into `MODEL_TIERS` in `src/local_cpa/local_llm_runtime.py`:
1. Verify `repo_id`, `filename`, exact `size_bytes`, and `expected_sha256` match the live Hugging Face LFS metadata (`HfApi().model_info(repo_id, files_metadata=True)`).
2. Run unit tests before committing:
   ```bash
   PYTHONPATH=src python3 -m unittest tests.test_local_llm_runtime -v
   ```

## 5. Live Post-Publish Verification Command

Run this zero-auth check after any HF upload or card edit to confirm every public `mzeidan/*` model passes metadata and backlink invariants:

```bash
python3 - <<'PY'
import json, urllib.request
models = json.loads(urllib.request.urlopen("https://huggingface.co/api/models?author=mzeidan&full=true").read())
for m in models:
    mid = m["id"]
    lib, tag = m.get("library_name"), m.get("pipeline_tag")
    txt = urllib.request.urlopen(f"https://huggingface.co/{mid}/raw/main/README.md").read().decode()
    ok_lib = (lib == "gguf" and tag == "text-generation")
    ok_hdr = "[**GitHub (`mozap01/localcpa`)**](https://github.com/mozap01/localcpa)" in txt
    no_old = "mfzeidan/localcpa" not in txt
    status = "PASS" if (ok_lib and ok_hdr and no_old) else "FAIL"
    print(f"{status}: {mid} (lib={lib}, tag={tag}, hdr={ok_hdr}, no_old={no_old})")
    assert status == "PASS", mid
PY
```
