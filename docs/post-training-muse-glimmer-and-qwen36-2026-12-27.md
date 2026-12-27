# Multi-Architecture 266-Item CPA Shootout, `Qwen3.5-9B` Capacity Law, Carved `Qwen3.6-18B-A3B`, and `LocalCPA-Muse-Glimmer-1.5-30B-v0.2` (`257/266` Strict | `259/266` Core) Report (2026-12-27)

> **Status:** Complete 12-checkpoint × 266-item experimental matrix (`3,192` deterministic item evaluations); **`mzeidan/LocalCPA-Muse-Glimmer-1.5-30B-v0.2-GGUF`** (`16.48 GiB` + `1.91 GiB` `mmproj-Q8_0`) published to Hugging Face and mounted live alongside **`LocalCPA-Qwen3.6-18B-A3B-v0.1-E128`** on `http://192.168.1.226:18090/v1`.
> **Compute Accounting:** 100% pure-BF16 post-training across all 5 waves on `desktop` (`RTX PRO 4500 Blackwell 32 GB`); **0.00 Google Colab compute units spent** (`2,741.99 CU` preserved, `0` active endpoints).
> **Zero-Leakage Verification:** Every prompt pool and trace set (`data_v040/`, `data_v041_glimmer/`, `data_v042_glimmer_v02/`) passed `audit_v03_leakage.py` with **`0` violations (`passed: true`)** and zero overlap with blind `TaxBench-24` tools.

---

## 1. Strategic Question & Executive Verdict

After shipping the `v0.6.2` `Qwen3.5` 3-tier suite (`9B-v0.3.5` at `243|248`, `18B-A3B-v0.2` at `242|250`, and `35B-A3B-v0.1` at `240|248`, combined trio union `257|260`), we tested whether continuing to iterate on `Qwen3.5` could break through the remaining universal blind spots, or whether December 2026 open-weight architectures (`Qwen/Qwen3.6-35B-A3B`, `meta-models/Muse-Glimmer-1.5-30B`, `Inkling-2-Mini`, `google/gemma-4-26b-a4b-it`) offered higher headroom.

### Key Verdicts

1. **Stop grinding `Qwen3.5-9B` (`5.28 GiB`) — `9B-v0.3.5` (`243` strict / `248` core) is already at the `9B` single-checkpoint Pareto ceiling.**
   - Two controlled Multi-Teacher On-Policy Distillation (`OPD`) waves (`9B-v0.6-MultiTeacher` at `239|243` with `22/24` `TaxBench-24`, and `9B-v0.6.1-AnchorFused` at `242|246` with `8/8` `HandsOn-8` and `27/30` `Red-Team-30` core) confirmed a zero-sum capacity trade-off at `9B`: transferring `v0.4`'s `+2` `TaxBench-24` gain trades off sycophancy/multi-niche margin, and re-anchoring `Red-Team-30` pulls `TaxBench-24` back to `20/24`. Keep `LocalCPA-Qwen3.5-9B-v0.3.5` as the 16 GB laptop Tier-1 default.

2. **Landmark Workstation / LAN Breakthrough — `LocalCPA-Muse-Glimmer-1.5-30B-v0.2` (`16.48 GiB`, Apache-2.0) achieves `257/266` strict (`96.62%`) | `259/266` core (`97.37%`):**
   - Our first non-Qwen post-training architecture jumped **`+17` strict / `+17` core points** over stock `Muse-Glimmer-1.5-30B` (`240|242 -> 257|259`, 10,000-resample paired bootstrap `95% CI [+8, +27]`, **`p = 1.00000`**).
   - Beats our best shipped `v0.6.2` checkpoint (`LocalCPA-Qwen3.5-18B-A3B-v0.2`, `242|250`) by **`+15` strict (`95% CI [+6, +25]`, `p = 0.9992`) and `+9` core (`95% CI [+1, +17]`, `p = 0.9855`)**, and beats `9B-v0.3.5` (`243|248`) by **`+14` strict (`95% CI [+5, +23]`, `p = 0.9995`)**.
   - **Ties the combined 3-model union of the entire shipped `Qwen3.5` family (`257/266` strict) by itself as a single checkpoint**, hitting **`100.0%` on 6 of 11 suites** (`8/8` `HandsOn-8`, `24/24` blind `TaxBench-24`, `12/12` `VisionOCR-12`, `12/12` `VisionOCR-Hard-12`, `8/8` `AgenticClose-8`, `10/10` acceptable `SMB-10`) plus **`29/30` strict `Red-Team-30`** (all-time record), **`99/100` `calc_ab_100`** (`10/10` ASC 835 Bonds, `9/10` Single Audit), **`19/20` `MultiNiche-20`**, **`27/30` `AccountantLife-30`**, and **`11/12` `Voice-12`**.

3. **Mid-Tier MoE Breakthrough — Carved `LocalCPA-Qwen3.6-18B-A3B-v0.1-E128` (`10.72 GiB`, Apache-2.0) beats its uncut `20.82 GiB` `Qwen3.6-35B-A3B` parent (`249/266` vs. `245/266` core):**
   - Uniform `256 -> 128` expert carving + 40/40 split-half ridge refit + 96-step KD + unconditioned `SelfSCRIBE` `Dr. GRPO` improved over uncut cold `Qwen3.6-35B-A3B` by `+4` core points at half the disk footprint and `25%` faster latency (`752s` vs. `992s`), setting an all-time Qwen record of **`23/24` on blind `TaxBench-24`** (`3/3` `NEEDS_FACTS`) and solving `3/6` universal `Qwen3.5` misses (`AL30:COA-04`, `TB24:REFUSE-01`, `VISH12:VIS-W9-02`).

4. **Multi-Family 3-Tier Union Reaches `99.25%` (`264/266` Core):**
   - Combining `Qwen3.5-9B-v0.3.5` (Laptop) + `Qwen3.6-18B-A3B-v0.1-E128` (Mid MoE) + `Muse-Glimmer-1.5-30B-v0.2` (Workstation/LAN Dense+VLM) yields **`262/266` strict (`98.50%`) | `264/266` core (`99.25%`)**, leaving only **2 universal core misses** out of 266 items (`AL30:CHASER-01`, `MN20:MN-10`).

---

## 2. Complete 266-Item Matrix (`12` Checkpoints × `11` Suites)

All runs executed on `desktop` (`llama.cpp` commit `5ddea817b`, build `13726`).

| Group | Model / Checkpoint | License | Size (`+mmproj`) | `HO8` | `AL30` | `RT30` (`S\|C`) | `TB24` | `calc100` | `SMB` (`S\|A`) | `Voice12` | `MN20` | `Vis12` | `VisH12` | `AC8` | **266 Strict** | **266 Core** |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Shipped `v0.6.2`** | `LocalCPA-Qwen3.5-9B-v0.3.5` | Apache-2.0 | `5.28G` (`+0.58G`) | **8/8** | 24/30 | 27\|**30** | 21/24 | **100/100** | 8\|10 | 10/12 | 15/20 | 11/12 | 11/12 | **8/8** | 243 (`91.4%`) | 248 (`93.2%`) |
| **Shipped `v0.6.2`** | `LocalCPA-Qwen3.5-18B-A3B-v0.2` (`E=128`) | Apache-2.0 | `10.5G` (`+0.84G`) | 7/8 | 27/30 | 22\|27 | 21/24 | **100/100** | 7\|10 | 11/12 | 18/20 | 11/12 | 10/12 | **8/8** | 242 (`91.0%`) | 250 (`94.0%`) |
| **Shipped `v0.6.2`** | `LocalCPA-Qwen3.5-35B-A3B-v0.1` (`E=256`) | Apache-2.0 | `19.8G` (`+0.84G`) | **8/8** | 26/30 | 22\|28 | 19/24 | **100/100** | 8\|10 | 10/12 | **19/20** | 10/12 | 10/12 | **8/8** | 240 (`90.2%`) | 248 (`93.2%`) |
| **Cold Shootout** | `Qwen3.6-35B-A3B` (Uncut Cold) | Apache-2.0 | `20.8G` (`+0.84G`) | 7/8 | 27/30 | 26\|28 | 20/24 | 95/100 | 8\|10 | 10/12 | **19/20** | 11/12 | 10/12 | **8/8** | 241 (`90.6%`) | 245 (`92.1%`) |
| **Cold Shootout** | `Muse-Glimmer-1.5-30B` (Dense Cold) | Apache-2.0 | `14.6G` (`+1.91G`) | 7/8 | **28/30** | 25\|25 | **24/24** | 86/100 | 8\|10 | 11/12 | **19/20** | **12/12** | **12/12** | **8/8** | 240 (`90.2%`) | 242 (`91.0%`) |
| **Cold Shootout** | `Inkling-2-Mini` (3-Loop MoE Cold) | Apache-2.0 | `16.4G` (`+0.98G`) | **8/8** | 26/30 | 23\|26 | **24/24** | 92/100 | 8\|10 | 10/12 | 16/20 | 8/12 | 9/12 | **8/8** | 232 (`87.2%`) | 237 (`89.1%`) |
| **Cold Shootout** | `Gemma-4-26B-A4B-it` (MoE Cold) | Apache-2.0 | `15.8G` (`+1.16G`) | **8/8** | 24/30 | 22\|23 | 20/24 | 91/100 | 8\|10 | 9/12 | 17/20 | 10/12 | 8/12 | **8/8** | 225 (`84.6%`) | 228 (`85.7%`) |
| **Wave 1 (Pure BF16)** | `LocalCPA-Qwen3.6-18B-A3B-v0.1-E128` | Apache-2.0 | `10.7G` (`+0.84G`) | 6/8 | 27/30 | 20\|27 | 23/24 | 99/100 | 7\|9 | 11/12 | 17/20 | 11/12 | 11/12 | **8/8** | 240 (`90.2%`) | 249 (`93.6%`) |
| **Wave 2 (Pure BF16)** | `LocalCPA-Qwen3.5-9B-v0.6-MultiTeacher` | Apache-2.0 | `5.28G` (`+0.58G`) | 7/8 | 25/30 | 23\|25 | 22/24 | **100/100** | 8\|10 | 9/12 | 15/20 | 11/12 | 11/12 | **8/8** | 239 (`89.8%`) | 243 (`91.4%`) |
| **Wave 3 (Pure BF16)** | `LocalCPA-Muse-Glimmer-1.5-30B-v0.1` (`b=240`) | Apache-2.0 | `16.5G` (`+1.91G`) | 7/8 | 26/30 | 28\|28 | **24/24** | 91/100 | 8\|10 | 11/12 | 18/20 | **12/12** | **12/12** | **8/8** | 245 (`92.1%`) | 247 (`92.9%`) |
| **Wave 4 (Pure BF16)** | `LocalCPA-Qwen3.5-9B-v0.6.1-AnchorFused` | Apache-2.0 | `5.28G` (`+0.58G`) | **8/8** | 26/30 | 25\|27 | 20/24 | **100/100** | 8\|10 | 9/12 | 16/20 | 11/12 | 11/12 | **8/8** | 242 (`91.0%`) | 246 (`92.5%`) |
| **Wave 5 (`b=180` cap)** | `LocalCPA-Muse-Glimmer-1.5-30B-v0.2` (`b=180`) | Apache-2.0 | `16.5G` (`+1.91G`) | **8/8** | 26/30 | 27\|27 | 22/24 | 90/100 | 8\|10 | 11/12 | **19/20** | 11/12 | **12/12** | **8/8** | 242 (`91.0%`) | 244 (`91.7%`) |
| **Wave 5 (`b=640` uncapped)** | **`LocalCPA-Muse-Glimmer-1.5-30B-v0.2` (`b=640`)** | Apache-2.0 | `16.5G` (`+1.91G`) | **8/8** | 27/30 | **29\|29** | **24/24** | 99/100 | 8\|10 | 11/12 | **19/20** | **12/12** | **12/12** | **8/8** | **257 (`96.6%`)** | **259 (`97.4%`)** |

---

## 3. Architectural, Post-Training, & Runtime Laws Discovered

### 3.1 The ATEM Mid-Sentence `<|eom|>` Force-Injection Trap (`b=180` -> `b=640` = `+15` Strict Points on Identical Weights!)

The single sharpest runtime law of this study came from comparing **identical `LocalCPA-Muse-Glimmer-1.5-30B-v0.2` weights** under two `llama-server` configurations:
- `--reasoning-budget 180 --chat-template-kwargs '{"reasoning_effort":"medium"}'` -> `242/266` strict (`90/100` `calc_ab_100`, `22/24` `TB24`, `27/30` `RT30`, `4,251s` wall-clock)
- `--reasoning-budget 640 --chat-template-kwargs '{"reasoning_effort":"low"}'` -> **`257/266` strict (`99/100` `calc_ab_100`, `24/24` `TB24`, `29/30` `RT30`, `3,326s` wall-clock — `+15` points AND `22%` faster!)**

**Causal Mechanism:**
1. In `src/local_cpa/web.py`, `run_local_llm_chat(..., no_think=True)` sends per-request `"chat_template_kwargs": {"enable_thinking": False}`.
2. In `llama-server`, a per-request `chat_template_kwargs` dict overrides the server's `--chat-template-kwargs` dict. Because `Muse-Glimmer`'s `chat_template.jinja` ignores `enable_thinking` and reads `reasoning_effort`, omitting `reasoning_effort` causes Jinja to fall back to **`reasoning_effort = 'xhigh'` (`Reasoning strength: 512.`)**.
3. Prompted with `Reasoning strength: 512.` and `cpa_system_prompt.md` (Rule #3: `check_je`; Rule #4: `rag_search`), `Muse-Glimmer` writes a ~250-token `<|start|>assistant to=self<|message|>` checklist reviewing Rules 1–5.
4. When `--reasoning-budget 180` (or `240`) expires right in the middle of the sentence discussing Rule #3 (`check_je`) or Rule #4 (`rag_search`), `llama-server`'s `muse.cpp` grammar **force-injects `<|eom|><|start|>assistant`** while the final tokens in context are `"verify it with check_je"` — hijacking the recipient token `to=<recipient>` from `to=user` into `to=check_je` or `to=rag_search` until `max_turns=3` is exhausted!
5. Raising `--reasoning-budget` to `640` with `--chat-template-kwargs '{"reasoning_effort":"low"}'` lets `to=self` reach its natural `<|eom|>` (`~25–40` tokens on `low` effort, well under `640` even on `xhigh` fallback), eliminating the mid-sentence recipient hijack and driving `ASC 835 Bond` from `4/10 -> 10/10` and `calc_ab_100` to `99/100`.

### 3.2 Real-`dispatch_calc` Turn-2 Direct-Answer Law (Curing Over-Verification Loops)

Live `tool_trace` inspection on `Muse-Glimmer-v0.1` showed that even when a frontier dense model calls `calc_bond` accurately on Turn 1, literal adherence to `cpa_system_prompt.md` Rule #3 (`check_je`) and Rule #4 (`rag_search`) causes it to spend Turns 2 and 3 re-verifying a journal entry that `calc_bond` already verified (`"je_check": {"balanced": true}`).
- **Law:** Post-training trajectories for tool-use agents must include the **real production system prompt + distractor verification tools (`[calc_bond, calc_single_audit, check_je, rag_search, calc_expr]`) + real `dispatch_calc(...)` JSON outputs** (including post-2024 `2 CFR § 200.518` `$1,000,000.00` Type A floors), explicitly demonstrating Turn-1 calculator call -> immediate Turn-2 `to=user` answer without redundant `check_je` or empty `rag_search` retries.

### 3.3 Pure-BF16 `StreamedLayerCheckpoint` for `55.5 GiB` Dense VLMs on a Single `32 GB` GPU

To post-train `meta-models/Muse-Glimmer-1.5-30B` (`52` layers, `hidden_size=6656`, `vocab_size=202,048`, `55.46 GiB` BF16) on a single `32 GB` RTX PRO 4500 + `60 GiB` system RAM with **zero 4-bit NF4 quantization and zero swap thrashing**:
- **Split load + hook cleanup:** Load `layers[0..19]`, `norm`, `rotary_emb`, and `lm_head` on `cuda:0` (`20.93 GiB` static VRAM) and `embed_tokens` + `layers[20..51]` on `cpu` (`~30 GiB` RAM) via explicit `device_map` + `remove_hook_from_submodules(model)`, dropping `vision_tower` from active RAM during text training.
- **Custom `StreamedLayerCheckpoint(torch.autograd.Function)`:** Streams `layers[20..51]` onto `cuda:0` **strictly one layer (`0.90 GiB`) at a time** during `no_grad` forward and single-layer backward recomputation (unlike PyTorch's `checkpoint(..., use_reentrant=False)`, which leaves `torch.is_grad_enabled() == True` during forward). Verified to **`max_grad_diff = 8.54e-04`** against official `MuseGlimmerForConditionalGeneration.forward` at a rock-steady **`25.08–26.00 GiB` peak VRAM**.
- **Architecture-specific invariants:** Preserve `position_embeddings = None` on every 4th NoPE full-attention layer (`layer_rope_theta[i] == 0`), compute `lm_head` only at unmasked `active_pos` indices (`[N_active, 202048]`, saving `>3 GiB` logit VRAM), apply exact `20.0 * tanh((logits * output_multiplier) / 20.0)` softcapping, anchor with Top-64 base self-distillation (`alpha_kl = 0.25`, `kl ~ 0.0158`), and merge LoRA deltas shard-by-shard onto the 12 original safetensors files on disk so `vision_tower` stays 100% byte-identical (`12/12 + 12/12` `VisionOCR`).

### 3.4 Shared-System-Prompt Keyword-Hijack Trap in Multi-Teacher OPD

In Wave 2 (`9B-v0.6-MultiTeacher`), domain keyword routing (`"needs_facts" in prompt_raw.lower()`) matched the shared `<|im_start|>system` guardrail (`"...so the deterministic engine returns NEEDS_FACTS..."`), routing `200/252` (`79.4%`) trajectories to `T_tax` (`lora_9b_v04`) and starving `T_anchor` (`9B-v0.3.5`) to `22/252`. Stripping `<|im_start|>system...<|im_end|>` before domain routing in Wave 4 (`9B-v0.6.1-AnchorFused`) restored true user-query routing (`{'anchor': 175, 'tax': 46, 'pract': 50}`) and recovered `+3` points (`239|243 -> 242|246`).

### 3.5 Per-Architecture `llama-server` Template Laws & Build Hygiene

- **`Muse-Glimmer-1.5-30B`:** Serve with `--reasoning-format deepseek --reasoning-budget 640 --reasoning-preserve --chat-template-kwargs '{"reasoning_effort":"low"}'`. Requires `llama.cpp >= b13726` (`5ddea817b`). In `transformers`, `tool_calls[i]["function"]["arguments"]` must be a Python `dict`.
- **`Gemma-4-26B-A4B-it`:** Jinja defaults `enable_thinking=false` and `preserve_thinking=false`; requires `--chat-template-kwargs '{"enable_thinking":true,"preserve_thinking":true}'`.
- **`Inkling-2-Mini`:** Serve with `--chat-template-kwargs '{"reasoning_effort":"low"}' --reasoning-budget 200` (not yet in `transformers 5.17.0` `MODEL_MAPPING`).
- **`llama.cpp` shared-library ABI invariant:** Never rebuild `--target llama-server` alone when `libllama.so` changes — always build `--target llama-server llama-imatrix llama-quantize` together so `llama-imatrix` does not `SIGSEGV` (`rc=139`) against a newer `libllama.so`.

---

## 4. Published Hugging Face Artifacts & Next-Release Desktop Runtime Integration Notes

### 4.1 Published Hugging Face Repository: [`mzeidan/LocalCPA-Muse-Glimmer-1.5-30B-v0.2-GGUF`](https://huggingface.co/mzeidan/LocalCPA-Muse-Glimmer-1.5-30B-v0.2-GGUF)

| Artifact | Size | Exact Bytes | SHA-256 |
|---|---:|---:|---|
| `LocalCPA-Muse-Glimmer-1.5-30B-v0.2-UD-Q4_K_XL.gguf` | `16.48 GiB` | `17,699,185,216` | `76cf412a0dc413244671266e4fb3e1b07dc58dd50733e89b7973739709f61808` |
| `mmproj-Muse-Glimmer-1.5-30B-Q8_0.gguf` | `1.91 GiB` | `2,055,298,080` | `c4710bf65bd1434e801932207a8912944b0b00153c748949fd76b266f7e5eb48` |

*(Additional local candidate on `desktop:/home/m/src/cpa-bakeoff-2026-12-26/trained_models/`: `LocalCPA-Qwen3.6-18B-A3B-v0.1-E128-UD-Tacita-v3-Q4_K_XL.gguf`, `11,512,969,536` B, SHA-256 `66276e3e668649274bacd4637798f870f63d3828f330dca88509dc99b6087d9c`, `240|249`.)*

### 4.2 Checklist Before Promoting `Muse-Glimmer-1.5-30B-v0.2` into 1-Click `MODEL_TIERS` (`src/local_cpa/local_llm_runtime.py`)

Per `AGENTS.md` §2.8, `src/local_cpa/local_llm_runtime.py` was intentionally left untouched pending interactive workflow sign-off and engine bundle upgrade. When promoting `Muse-Glimmer-1.5-30B-v0.2` into `MODEL_TIERS` in a future desktop release:
1. **Upgrade `PINNED_LLAMA_ENGINES` in `src/local_cpa/local_llm_runtime.py` from `b13604` to `>= b13726` (`5ddea817b+`)** across all 6 OS/arch archives (with updated byte counts & SHA-256 pins) so prebuilt `llama-server` supports `muse-glimmer` and `muse-glimmer-1.5` `mtmd`.
2. **Add optional `chat_template_kwargs: Optional[str]` to `ModelTierSpec`** (`'{"reasoning_effort":"low"}'`) and set `reasoning_format="deepseek"`, `reasoning_budget=640` on the `Muse-Glimmer` tier.
3. **Preserve `reasoning_effort` on `no_think=True` requests in `src/local_cpa/web.py`:** Merge `"reasoning_effort": "low"` alongside `"enable_thinking": False` (or omit `enable_thinking` when targeting `muse-glimmer`) so per-request `chat_template_kwargs` never resets Jinja to `xhigh`.
