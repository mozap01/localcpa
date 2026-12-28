# Overnight 4-Lane Pure-BF16 Post-Training, 336-Item Apples-to-Apples Matrix (`Qwen3.5-4B`, `Gemma-4 E4B/12B`, `Qwen3.6-18B-A3B-v0.2`, `Qwen3.8-27B`), `12 GiB` RCO Compression, and `DFlash-2` `2.25×` Speculative VLM Serving Report (2026-12-28)

> **Status:** Complete 11-checkpoint × 336-item apples-to-apples evaluation matrix (`3,696` deterministic item evaluations across `12` suites including `MessyAuditDocs-70` at `HEAD` `v0.6.3`); all 4 winning tier GGUFs wired into `MODEL_TIERS` in `src/local_cpa/local_llm_runtime.py` alongside companion `mmproj` vision projectors + `RCO-12G` + `DFlash-2` published live on Hugging Face (`mzeidan/LocalCPA-*`) and mounted live on `http://192.168.1.226:18090/v1`.
> **Compute Accounting:** 100% pure-BF16 post-training across all 5 newly trained checkpoints on `desktop` (`RTX PRO 4500 Blackwell 32 GB` + `60 GiB` DDR5 RAM, zero 4-bit NF4 QLoRA); **`0.00` Google Colab compute units spent** (`2,741.99 CU` preserved, `0` active sessions).
> **Zero-Leakage Verification:** Stage-0 teacher harvest + universal multi-architecture trace pack (`data/overnight_universal_pack.jsonl`, `data/qwen_chatml_traces.jsonl`) passed **both** `audit_v03_leakage.py` (`598` rows, `0` violations) and the expanded 12-suite `audit_overnight_leakage.py` (`1,274` benchmark strings including `MessyAuditDocs-70`, **`0` violations**).

---

## 1. Executive Summary & 4-Tier Verdicts

Following the `2026-12-27` breakthrough of `LocalCPA-Muse-Glimmer-1.5-30B-v0.2` (`257/266` strict | `259/266` core) and `LocalCPA-Qwen3.6-18B-A3B-v0.1-E128` (`249/266` core), we ran a full overnight 4-lane post-training, compression, and speculative-decoding study across every hardware tier (`8 GB` entry PCs, `16 GB` laptops, `24 GB` pro machines, and `32 GB+` workstations/LAN servers), evaluating every checkpoint on the **complete 336-item deterministic suite** (`266` core 11-suite items + `70` `MessyAuditDocs-70` real scans, mobile photos, non-OCR PDFs, screenshots, and unreadable/math-mismatch audit traps).

### Tier-by-Tier Product Verdicts

1. **New Tier 0.5 (`8 GB` Entry PCs / Lightweight CPU+iGPU) — `LocalCPA-Qwen3.5-4B-v0.1-UD-Tacita-SeqGPTQ-d10` (`2.64 GiB` + `0.34 GiB` `mmproj`, Apache-2.0) Wins Decisively:**
   - Scored **`220/266` strict | `231/266` core (`86.8%`)** and **`284/336` strict | `295/336` core (`87.8%`)** in `1,085.9s` at just **`4,385 MiB` (`4.28 GiB`) loaded VRAM** (`ctx=32,768`, `Q8_0` KV cache + vision projector), hitting **`98/100` `calc_ab_100`**, **`8/8` `AgenticClose-8`**, **`26/30` `AccountantLife-30`** (`6/6` Close, `6/6` Multi-Field & `NEEDS_FACTS`), **`19/24` blind `TaxBench-24`** (`4/4` S-Corp, `4/4` Cliffs), and **`64/70` `MessyAuditDocs-70`** (`15/15` `sroie_scan`).
   - Beat `LocalCPA-Gemma-4-E4B-v0.1` (`5.10 GiB` due to Per-Layer Embeddings, `254|264` on `336`) by **`+30` strict (`95% CI [+14, +47]`, `p = 1.0000`) and `+31` core (`95% CI [+14, +48]`, `p = 0.9998`)** at **`48%` smaller disk footprint**, and even beat `LocalCPA-Gemma-4-12B-v0.1` (`7.39 GiB`, `266|268`) by **`+27` core points (`95% CI [+10, +44]`, `p = 0.9992`)** at `2.8×` smaller size.

2. **Tier 1 (`16 GB` Laptop Default) — `LocalCPA-Qwen3.5-9B-v0.3.5` (`5.28 GiB`, `313|318` on `336` = `94.6%`) Remains Unbeaten:**
   - Pure-BF16 post-trained `LocalCPA-Gemma-4-12B-v0.1` (`7.39 GiB` + `0.15 GiB` `mmproj`) reached `8/8` `HandsOn-8`, `10/10` acceptable `SMB-10`, and `11/12` `Voice-12`, but trailed `Qwen3.5-9B-v0.3.5` on `calc_ab_100` (`81/100` vs. `100/100`), `Red-Team-30` (`21|22` vs. `27|30`), and `MessyAuditDocs-70` (`55/70` vs. **`70/70`**).
   - Paired bootstrap (`9B-v0.3.5` minus `Gemma-4-12B-v0.1`): **`+47` strict (`95% CI [+32, +63]`, `p = 1.0000`) / `+50` core (`95% CI [+35, +65]`, `p = 1.0000`)** on `336` items at `29%` smaller file size.

3. **Tier 2 (`24 GB` Pro MoE) — `LocalCPA-Qwen3.6-18B-A3B-v0.2-E128` (`10.72 GiB`, Apache-2.0) Sets New Tier-2 Record (`321/336` Core = `95.54%`, `70/70` `MessyAuditDocs-70` in `956.6s`):**
   - Pure-BF16 multi-domain OPD from verified `Muse-Glimmer-1.5-30B-v0.2` rollouts lifted carved `Qwen3.6-18B-A3B` (`E=128`) from `240|249` (`310|319` on `336`) to **`242/266` strict | `251/266` core (`94.36%`)** and **`312/336` strict | `321/336` core (`95.54%`)** in **`956.6s` (`15.9 min`)** — achieving **`100/100` `calc_ab_100`**, **`12/12` `VisionOCR-Hard-12`**, **`8/8` `AgenticClose-8`**, **`10/10` acceptable `SMB-10`**, and **`70/70` (`100.0%`, `0` silent errors) on `MessyAuditDocs-70`**.

4. **Tier 3 (`32 GB+` Workstation / LAN Dense Flagship) — `LocalCPA-Muse-Glimmer-1.5-30B-v0.2` (`324/336` Strict | `326/336` Core = `97.02%`) Beats `LocalCPA-Qwen3.8-27B-v0.1` (`310|312`, `p = 0.9962`) AND Runs `2.254×` Faster (`106.7 tok/s`) with `DFlash-2`:**
   - Newly trained 64-layer dense `LocalCPA-Qwen3.8-27B-v0.1` (`16.33 GiB` + `0.59 GiB` `mmproj`, pure-BF16 streamed LoRA) is a strong checkpoint (`8/8` `HO8`, `27|28` `RT30`, `22/24` `TB24` with `4/4` Form 7203 Basis, `8/8` `AC8`, `69/70` `Messy70`, `310|312` on `336`), but `LocalCPA-Muse-Glimmer-1.5-30B-v0.2` outperforms it by **`+16` strict / `+16` core on `266` (`95% CI [+7, +26]`, `p = 0.9997`)** and **`+14` strict / `+14` core on `336` (`95% CI [+4, +25]`, `p = 0.9962`)**.
   - **Runtime Breakthrough:** Pairing `LocalCPA-Muse-Glimmer-1.5-30B-v0.2` with the block-diffusion speculative drafter **`dflash-Muse-Glimmer-1.5-30B-Q4_K.gguf` (`1.75 GiB`, Apache-2.0)** works **simultaneously with `--mmproj` vision** on stock `llama-server` (`19.30 GiB` total VRAM), delivering **`106.7 tok/s` (`81.0%` draft token acceptance)** and a **`2.254×` end-to-end multi-turn speedup** (`858.8s -> 381.0s` across 52 tool-heavy items, `51/52` passed).

5. **Compact `12 GiB` `Muse-Glimmer-1.5-30B` RCO Compression (`16.48 GiB -> 11.78 GiB`, `14.55 GiB` Total VRAM with `mmproj` + `DFlash-2`):**
   - Extracting the 418-tensor `GSQ-RCO-IQ3_XXS` bit-allocation schedule onto `LocalCPA-Muse-Glimmer-1.5-30B-v0.2` (`LocalCPA-Muse-Glimmer-1.5-30B-v0.2-RCO-12G.gguf`, `11.78 GiB`) preserved **`24/24` (`100%`) blind `TaxBench-24`**, **`28/30` `AccountantLife-30`**, **`8/8` `HO8`**, **`8/8` `AC8`**, and **`69/70` `MessyAuditDocs-70` (`0` silent errors)** for **`318` strict / `320` core (`95.24%`) in `1,785.2s`** at `14.55 GiB` VRAM — while proving that Hessian-compensated `GSQ` calibration (vs. `llama-quantize` RTN/imatrix alone) is worth `+1` to `+2` points (`320|321` on cold `ISTA-DASLab` `GSQ-RCO-IQ3_XXS`) and full `UD-Q4_K_XL` remains `+6` points (`+8` on `266`, `p = 0.9828`) stronger when `19.3 GiB` VRAM is available.

6. **4-Tier Winner Union Reaches `99.40%` (`334/336` Core | `332/336` Strict):**
   - Across `Qwen3.5-4B-v0.1` + `Qwen3.5-9B-v0.3.5` + `Qwen3.6-18B-A3B-v0.2-E128` + `Muse-Glimmer-1.5-30B-v0.2`, **`334/336` items (`99.40%`)** are solved (`70/70` on `MessyAuditDocs-70`), leaving only `2` universal core misses (`AL30:CHASER-01`, `MN20:MN-10`).

---

## 2. Complete Apples-to-Apples 336-Item Matrix (`11` Checkpoints × `12` Suites)

All `336`-item evaluations ran against identical `HEAD` (`v0.6.3` / `bd445ce`) deterministic harnesses on `desktop` (`llama.cpp` build `b13726`, commit `5ddea817b`, `Q8_0` KV cache).

| Tier / Group | Model / Checkpoint | Size (`+mmproj`) | Loaded VRAM | `HO8` | `AL30` | `RT30` (`S\|C`) | `TB24` | `calc100` | `SMB` (`S\|A`) | `Vo12` | `MN20` | `Vis12` | `VisH12` | `AC8` | **266 (`S\|C`)** | `Messy70` | **336 Strict** | **336 Core** |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Tier 3 Flagship** | **`LocalCPA-Muse-Glimmer-1.5-30B-v0.2`** (`b=640`, `+DFlash-2`) | `16.48G` (`+1.91G`, `+1.75G` draft) | `19.3G` (`16.9G` no-draft) | **8/8** | 27/30 | **29\|29** | **24/24** | 99/100 | 8\|**10** | **11/12** | 19/20 | **12/12** | **12/12** | **8/8** | **257 \| 259** | 67/70 | **324 (`96.4%`)** | **326 (`97.0%`)** |
| **Step 6B (`12G` Cold RCO)** | `Muse-Glimmer-1.5-30B-GSQ-RCO-IQ3_XXS` (`b=640`) | `11.76G` (`+1.91G`) | `12.5G` | **8/8** | 27/30 | 27\|27 | 23/24 | 98/100 | 5\|6 | **11/12** | **20/20** | **12/12** | **12/12** | **8/8** | 251 \| 252 | 69/70 | 320 (`95.2%`) | 321 (`95.5%`) |
| **Step 6C (`12G` v0.2 RCO)** | **`LocalCPA-Muse-Glimmer-1.5-30B-v0.2-RCO-12G`** (`+DFlash-2`) | `11.78G` (`+1.91G`, `+1.75G` draft) | `14.6G` | **8/8** | **28/30** | 27\|28 | **24/24** | 97/100 | 6\|7 | **11/12** | 17/20 | 11/12 | **12/12** | **8/8** | 249 \| 251 | 69/70 | 318 (`94.6%`) | 320 (`95.2%`) |
| **Wave 2 (Tier 2 MoE)** | **`LocalCPA-Qwen3.6-18B-A3B-v0.2-E128`** | `10.72G` (`+0.84G`) | `12.4G` | 7/8 | 27/30 | 21\|27 | 22/24 | **100/100** | 7\|**10** | 10/12 | 17/20 | 11/12 | **12/12** | **8/8** | 242 \| 251 | **70/70** | 312 (`92.9%`) | 321 (`95.5%`) |
| **Prior Tier 2 (`v0.1`)** | `LocalCPA-Qwen3.6-18B-A3B-v0.1-E128` | `10.72G` (`+0.84G`) | `12.4G` | 6/8 | 27/30 | 20\|27 | 23/24 | 99/100 | 7\|9 | **11/12** | 17/20 | 11/12 | 11/12 | **8/8** | 240 \| 249 | **70/70** | 310 (`92.3%`) | 319 (`94.9%`) |
| **Shipped Tier 2 (`v0.6.2`)** | `LocalCPA-Qwen3.5-18B-A3B-v0.2` (`E=128`) | `10.50G` (`+0.84G`) | `12.2G` | 7/8 | 27/30 | 22\|27 | 21/24 | **100/100** | 7\|**10** | **11/12** | 18/20 | 11/12 | 10/12 | **8/8** | 242 \| 250 | 69/70 | 311 (`92.6%`) | 319 (`94.9%`) |
| **Wave 4 (`27B` Dense)** | `LocalCPA-Qwen3.8-27B-v0.1` (`b=640`, `low`) | `16.33G` (`+0.59G`) | `18.2G` | **8/8** | 26/30 | 27\|28 | 22/24 | 97/100 | 8\|9 | 10/12 | 15/20 | 10/12 | 10/12 | **8/8** | 241 \| 243 | 69/70 | 310 (`92.3%`) | 312 (`92.9%`) |
| **Shipped Tier 1 (`16 GB`)** | **`LocalCPA-Qwen3.5-9B-v0.3.5`** | `5.28G` (`+0.58G`) | `7.1G` | **8/8** | 24/30 | 27\|**30** | 21/24 | **100/100** | 8\|**10** | 10/12 | 15/20 | 11/12 | 11/12 | **8/8** | 243 \| 248 | **70/70** | 313 (`93.2%`) | 318 (`94.6%`) |
| **Wave 1 (Tier 0.5 `8 GB`)** | **`LocalCPA-Qwen3.5-4B-v0.1`** (`Tacita-SeqGPTQ-d10`) | `2.64G` (`+0.34G`) | **`4.3G`** | 7/8 | 26/30 | 13\|23 | 19/24 | 98/100 | 8\|9 | 6/12 | 14/20 | 11/12 | 10/12 | **8/8** | 220 \| 231 | 64/70 | 284 (`84.5%`) | 295 (`87.8%`) |
| **Wave 3 (`12B` Dense)** | `LocalCPA-Gemma-4-12B-v0.1` | `7.39G` (`+0.15G`) | `9.0G` | **8/8** | 21/30 | 21\|22 | 18/24 | 81/100 | **9\|10** | **11/12** | 15/20 | 10/12 | 10/12 | 7/8 | 211 \| 213 | 55/70 | 266 (`79.2%`) | 268 (`79.8%`) |
| **Wave 1 (`E4B` PLE)** | `LocalCPA-Gemma-4-E4B-v0.1` | `5.10G` (`+0.52G`) | `4.4G` | 7/8 | 25/30 | 12\|21 | 12/24 | 77/100 | **9\|10** | 8/12 | 14/20 | 10/12 | 10/12 | 7/8 | 191 \| 201 | 63/70 | 254 (`75.6%`) | 264 (`78.6%`) |

### Key Paired Bootstrap Comparisons (`B = 10,000` Resamples, `seed = 20261228`)

| Comparison (`Model A` minus `Model B`) | `266` Strict `Δ` (`95% CI`, `p>0`) | `266` Core `Δ` (`95% CI`, `p>0`) | `336` Strict `Δ` (`95% CI`, `p>0`) | `336` Core `Δ` (`95% CI`, `p>0`) |
|---|---|---|---|---|
| `Qwen3.5-4B-v0.1` vs. `Gemma-4-E4B-v0.1` (`8 GB` Tier) | **`+29`** (`[+14, +44]`, `0.9999`) | **`+30`** (`[+15, +45]`, `0.9999`) | **`+30`** (`[+14, +47]`, **`1.0000`**) | **`+31`** (`[+14, +48]`, **`0.9998`**) |
| `Qwen3.5-4B-v0.1` vs. `Gemma-4-12B-v0.1` (`2.64G` vs `7.39G`) | `+9` (`[-7, +24]`, `0.8578`) | **`+18`** (`[+3, +33]`, **`0.9896`**) | **`+18`** (`[+1, +36]`, **`0.9770`**) | **`+27`** (`[+10, +44]`, **`0.9992`**) |
| `Qwen3.5-9B-v0.3.5` vs. `Gemma-4-12B-v0.1` (`16 GB` Tier) | **`+32`** (`[+18, +46]`, **`1.0000`**) | **`+35`** (`[+22, +49]`, **`1.0000`**) | **`+47`** (`[+32, +63]`, **`1.0000`**) | **`+50`** (`[+35, +65]`, **`1.0000`**) |
| `Qwen3.5-9B-v0.3.5` vs. `Qwen3.5-4B-v0.1` (`5.28G` vs `2.64G`) | **`+23`** (`[+11, +35]`, `0.9999`) | **`+17`** (`[+7, +27]`, `0.9995`) | **`+29`** (`[+17, +42]`, **`1.0000`**) | **`+23`** (`[+12, +35]`, **`1.0000`**) |
| `Qwen3.6-18B-v0.2` vs. `Qwen3.6-18B-v0.1` | `+2` (`[-7, +11]`, `0.6383`) | `+2` (`[-6, +10]`, `0.6323`) | `+2` (`[-7, +11]`, `0.6209`) | `+2` (`[-6, +10]`, `0.6407`) |
| `Qwen3.6-18B-v0.2` vs. `Qwen3.8-27B-v0.1` (`10.7G` vs `16.3G`) | `+1` (`[-10, +12]`, `0.5350`) | `+8` (`[-1, +18]`, `0.9428`) | `+2` (`[-9, +13]`, `0.6060`) | **`+9`** (`[-1, +19]`, **`0.9599`**) |
| `Muse-Glimmer-30B-v0.2` vs. `Qwen3.8-27B-v0.1` (Tier 3 Dense) | **`+16`** (`[+7, +26]`, **`0.9996`**) | **`+16`** (`[+7, +26]`, **`0.9997`**) | **`+14`** (`[+4, +24]`, **`0.9973`**) | **`+14`** (`[+4, +25]`, **`0.9962`**) |
| `Muse-Glimmer-30B-v0.2` vs. `Qwen3.6-18B-v0.2` | **`+15`** (`[+6, +25]`, **`0.9994`**) | **`+8`** (`[+1, +16]`, **`0.9751`**) | **`+12`** (`[+3, +22]`, **`0.9922`**) | `+5` (`[-3, +14]`, `0.8516`) |
| `Muse-Glimmer-30B-v0.2` vs. `Qwen3.5-9B-v0.3.5` | **`+14`** (`[+5, +23]`, **`0.9989`**) | **`+11`** (`[+3, +20]`, **`0.9935`**) | **`+11`** (`[+2, +21]`, **`0.9845`**) | `+8` (`[-1, +17]`, `0.9501`) |
| `Muse-Glimmer-30B-v0.2` (`16.5G`) vs. `v0.2-RCO-12G` (`11.8G`) | **`+8`** (`[+1, +15]`, **`0.9841`**) | **`+8`** (`[+1, +16]`, **`0.9828`**) | `+6` (`[-2, +14]`, `0.9191`) | `+6` (`[-2, +14]`, `0.9197`) |

---

## 3. Six New Post-Training, Compression, & Runtime Laws Discovered

### 3.1 `DFlash-2` Block-Diffusion Speculative Decoding + `--mmproj` Vision Synergy (`2.254×` Speedup, `106.7 tok/s`)

Testing `z-lab/Muse-Glimmer-1.5-30B-DFlash-2` (`dflash-Muse-Glimmer-1.5-30B-Q4_K.gguf`, `1.75 GiB`, Apache-2.0) on stock `llama-server` (`b13726`) revealed two major practical properties:
1. **`--spec-draft-model` and `--mmproj` work simultaneously** both in standalone `llama-server` and inside `--models-preset` router `.ini` files (`spec-draft-model = ...`, `n-gpu-layers-draft = 999`).
2. Across a 52-item multi-turn tool-use benchmark (`HandsOn-8` + `TaxBench-24` + `MultiNiche-20`), `LocalCPA-Muse-Glimmer-1.5-30B-v0.2` + `DFlash-2` scored **`51/52` in `381.02s`** (`67.0s` `HO8`, `237.0s` `TB24`, `77.1s` `MN20`) versus **`50/52` in `858.76s`** without the drafter (`141.1s` `HO8`, `522.4s` `TB24`, `195.3s` `MN20`) — a **`2.254×` end-to-end wall-clock speedup** (`106.7 tok/s` generation, `81.0%` draft acceptance rate) for only `+2.36 GiB` VRAM (`16.89 GiB -> 19.30 GiB`).

### 3.2 Dynamic `d_mid` Law for Universal Gated-DeltaNet `Tacita-SeqGPTQ-d10`

In `Qwen3.5-9B`, `hidden_size` (`4096`) happens to equal `linear_attn.out_proj.in_features` (`d_mid = 4096`). On both **`Qwen3.5-4B` (`D = 2560`, `d_mid = 4096`)** and **`Qwen3.8-27B` (`D = 5120`, `d_mid = 6144`)**, `d_mid != hidden_size`. Dynamically sizing the intra-layer Hessian `H_mid` to `(d_mid, d_mid)` in `seq_gptq_qwen_universal.py` unlocked exact V-head-permuted `Tacita-SeqGPTQ-d10` (`--tensor-type attn_v=q8_0 --tensor-type ssm_out=q8_0`) on `Qwen3.5-4B-v0.1`, enabling a `2.64 GiB` checkpoint to hit `98/100` `calc_ab_100` and `8/8` `AgenticClose-8`.

### 3.3 Cross-Architecture Tool-Header Contamination & `offset_mapping` Masking Law

When converting historical Qwen traces into universal `messages + tools` JSONL to train non-Qwen tool grammars (`Gemma-4`'s `<|tool_call>call:name{...}<tool_call|>`):
1. **Strip embedded Qwen XML instructions from `system.content`:** `161` legacy system prompts contained `If you choose to call a function ONLY reply in the following format...<function=example_function_name>`. Leaving that text inside `system.content` induces split-brain XML vs. native tool calls on `Gemma-4`.
2. **Exclude intra-turn `<|tool_response>...<tool_response|>` spans:** Unlike Qwen ChatML (where `<tool_response>` sits inside a separate `<|im_start|>user` turn), `Gemma-4`'s Jinja template injects `<|tool_response>...<tool_response|>` **inside** the ongoing `<|turn>model...<turn|>` block. Exact character-span `offset_mapping` masking with an automated `assert "<|tool_response>" not in supervised_decoded` gate prevents training on synthetic tool outputs.

### 3.4 128-Token Chunked `262K`-Vocab Softcapped CE + Top-64 Base-KL Backward (`-5.8 GiB` VRAM, Exact Gradients)

Large-vocabulary models (`Gemma-4` `vocab = 262,144`; `Qwen3.8-27B` `vocab = 248,320`) materialize multi-gigabyte `float32` logit and `log_softmax` tensors even when restricted to `[N_active, V]` supervised tokens (`Gemma-4-12B` OOMed `31.37 GiB` at `29.85 GiB` allocated during unchunked backward). Slicing `h_active` into detached `128`-token micro-chunks (`h_c = h_active[s:e].detach().requires_grad_(True)`), computing `lm_head` + softcap (`30.0 * tanh(logits / 30.0)`) + CE + sparse Top-64 base-KL backward per chunk, and scattering `h_c.grad` back into `grad_h` reduced peak VRAM by **`~5.8 GiB` with `0.000%` gradient approximation** (`24.71 GiB` peak on `Gemma-4-12B`; **`25.62 GiB` peak on 64-layer streamed pure-BF16 `Qwen3.8-27B`**).

### 3.5 `Qwen3.8-27B` `reasoning_effort='xhigh'` Jinja Default & `systemd-oomd` `user@1000.service` PSI Trap

1. **`Qwen3.8-27B` Jinja default:** Like `Muse-Glimmer-1.5-30B`, `Qwen/Qwen3.8-27B`'s `chat_template.jinja` defaults `reasoning_effort = 'xhigh'` whenever thinking is active (though unlike Glimmer, it respects `enable_thinking=False` on `/no_think` requests). Always serve `Qwen3.8-27B` with `--reasoning-budget 640 --chat-template-kwargs '{"reasoning_effort":"low"}'`.
2. **`desktop` `systemd-oomd` `user@1000.service` 50% memory-pressure kill:** On Ubuntu `desktop`, `systemd-oomd` monitors `/user.slice/user-1000.slice/user@1000.service` (`systemd-run --user` jobs) with a `50%` 20s PSI limit (`ManagedOOMMemoryPressure=kill`). Streaming `51.8 GiB` of BF16 safetensors from NVMe into page cache while allocating `33 GiB` CPU + `20 GiB` GPU layers spikes reclaim PSI past `50%` and kills `user@1000.service` even with `>20 GiB` reclaimable page cache! Launching heavy streamed-BF16 training via detached `setsid` inside the SSH login `session-*.scope` (outside `user@1000.service`) and omitting `"mtp"` from `device_map` eliminated `systemd-oomd` kills completely.

### 3.6 `12 GiB` RCO Mixed-Precision Schedule vs. `GSQ` Hessian Compensation Law

Comparing three `Muse-Glimmer-1.5-30B` quantizations on the full `336`-item suite isolated the exact contributions of post-training vs. Hessian-calibrated `GSQ`:
- Cold `ISTA-DASLab/Muse-Glimmer-1.5-30B-GSQ-RCO-IQ3_XXS` (`11.76 GiB`, `3.25 bpw` RCO + `GSQ` Hessian updates, served under our `b=640 + low` law): `251|252` on `266` (`+10` core over yesterday's default-flag cold `UD-Q4_K_XL` run!), `320|321` on `336`, dropping `4` points on `/no_think` `SMB-10` (`5|6`).
- Post-trained `LocalCPA-Muse-Glimmer-1.5-30B-v0.2-RCO-12G` (`11.78 GiB`, `v0.2` weights quantized with `glimmer_30b_v01.imatrix` + the exact 418-tensor `rco_glimmer_schedule.txt`, served with `DFlash-2` at `14.55 GiB` VRAM): **`24/24` `TB24` (`+1`), `28/30` `AL30` (`+1`), `28/30` core `RT30` (`+1`), `6|7` `SMB-10` (`+1`)**, and `318|320` on `336` in `1,785.2s`, but `-3` on `MN20` (`17/20` vs `20/20`) and `-2` vs. `v0.2` `UD-Q4_K_XL` (`19/20`) because `IQ3_XXS/IQ3_S` layers without `GSQ` column-wise Hessian error compensation lose rare multi-niche edge precision.
- **Takeaway:** When VRAM is `>= 20 GB` (`32 GB` desktop / `24 GB+` Apple Silicon), serve **`LocalCPA-Muse-Glimmer-1.5-30B-v0.2-UD-Q4_K_XL` + `DFlash-2` (`324|326` on `336`, `106.7 tok/s`)**; on `16 GB` VRAM GPUs, **`LocalCPA-Qwen3.6-18B-A3B-v0.2-E128` (`10.72 GiB`, `321/336` core in `956.6s`)** and **`LocalCPA-Muse-Glimmer-1.5-30B-v0.2-RCO-12G + DFlash-2` (`11.78 GiB`, `318|320`, `24/24` `TB24`)** both fit comfortably in VRAM.

---

## 4. Artifact Manifest, SHA-256 Digests, & Live `:18090` Router Presets

All overnight artifacts reside on `desktop:/home/m/src/cpa-overnight-2026-12-28/trained_models/` (`159 GiB` free on `/dev/nvme0n1p2`):

| Artifact | License | GiB | Exact Bytes | SHA-256 |
|---|---|---:|---:|---|
| `LocalCPA-Qwen3.5-4B-v0.1-UD-Tacita-SeqGPTQ-d10.gguf` | Apache-2.0 | `2.64` | `2,836,617,824` | `8056daaabe35195a93248e97e20b5de7bbc5a3e9f2a36340bd550be1a81d8b81` |
| `mmproj-Qwen3.5-4B-Q8_0.gguf` | Apache-2.0 | `0.34` | `366,894,592` | `fc3f6da8d38d39caaf4e9fd23ae46a7dce65adcb10511738d027b8ab90b18345` |
| `LocalCPA-Qwen3.6-18B-A3B-v0.2-E128-UD-Tacita-v3-Q4_K_XL.gguf` | Apache-2.0 | `10.72` | `11,512,969,568` | `f464c993614757482bf5c17c49c780b776cb481b79845f63f7d1c0f0b32b2c2b` |
| `LocalCPA-Muse-Glimmer-1.5-30B-v0.2-RCO-12G.gguf` | Apache-2.0 | `11.78` | `12,652,815,680` | `a156350d3a58d319fc4985c965dbf8b0d232b56a5d08a9b75d9ab03f05dd43ce` |
| `dflash-Muse-Glimmer-1.5-30B-Q4_K.gguf` | Apache-2.0 | `1.75` | `1,883,988,992` | `0293c28e24edb27727b0609e0bcf26a19dc1b9b3d19bdf5f34274e08a0be1745` |
| `LocalCPA-Qwen3.8-27B-v0.1-UD-Tacita-v3-Q4_K_XL.gguf` | Apache-2.0 | `16.33` | `17,536,904,064` | `926fccf67302cff7c6759440e7b01a40ba0ad32e71ea5a255290b1488bce9c61` |
| `mmproj-Qwen3.8-27B-Q8_0.gguf` | Apache-2.0 | `0.59` | `629,247,008` | `08aac30c74b0114075a30e4a48651375250ea8ce4e6ade24ed7f7095e23d55f0` |
| `LocalCPA-Gemma-4-12B-v0.1-UD-Q4_K_XL.gguf` | Apache-2.0 | `7.39` | `7,938,529,760` | `ba00b414b35a5ea6cea03daba046b1833ec4b53153179b8df6123023e8cf0ea5` |
| `mmproj-Gemma-4-12B-Q8_0.gguf` | Apache-2.0 | `0.15` | `158,987,648` | `9f3ad448d53353f8e1d3e626f3507e2f882914ab4c1d0d9af6a92c4d1bbf882b` |
| `LocalCPA-Gemma-4-E4B-v0.1-UD-Q4_K_XL.gguf` | Apache-2.0 | `5.10` | `5,474,667,872` | `237ce59379ee27c3104db19768ed539b252ff2a7cf2ff2dd695ddc5afb2c6cf4` |
| `mmproj-Gemma-4-E4B-Q8_0.gguf` | Apache-2.0 | `0.52` | `559,874,848` | `553a584f3e1d1593e04f8e90f2f234a72b6c2ea2820470ea79fb6a369c0d8461` |

### Live `desktop:18090` Router Presets (`/home/m/src/cpa-america-v036/localcpa-router.ini`)

All winning checkpoints are mounted on `http://192.168.1.226:18090/v1` (`--models-max 1` on-demand swap) for interactive maintainer review:
- **`localcpa-4b-v01`** — `LocalCPA-Qwen3.5-4B-v0.1-UD-Tacita-SeqGPTQ-d10.gguf` + `mmproj-Qwen3.5-4B-Q8_0.gguf` (`4.3 GiB` VRAM)
- **`localcpa-9b`** — `LocalCPA-Qwen3.5-9B-v0.3.5-UD-Tacita-SeqGPTQ-d10.gguf` + `mmproj-Qwen3.5-9B-Q8_0.gguf` (`7.1 GiB` VRAM)
- **`localcpa-qwen36-18b-v02`** — `LocalCPA-Qwen3.6-18B-A3B-v0.2-E128-UD-Tacita-v3-Q4_K_XL.gguf` + `mmproj-F16.gguf` (`12.4 GiB` VRAM)
- **`localcpa-glimmer-30b-v02-dflash`** — `LocalCPA-Muse-Glimmer-1.5-30B-v0.2-UD-Q4_K_XL.gguf` + `mmproj-Q8_0` + `dflash-Muse-Glimmer-1.5-30B-Q4_K.gguf` (`19.3 GiB` VRAM, verified **`106.7 tok/s`**)
- **`localcpa-glimmer-30b-v02-rco12g-dflash`** — `LocalCPA-Muse-Glimmer-1.5-30B-v0.2-RCO-12G.gguf` + `mmproj-Q8_0` + `dflash-Muse-Glimmer-1.5-30B-Q4_K.gguf` (`14.6 GiB` VRAM)
- **`localcpa-qwen38-27b-v01`** & **`localcpa-gemma4-12b-v01`** — also mounted for comparative interactive testing.

### Published Hugging Face Repositories & `MODEL_TIERS` Integration (`src/local_cpa/local_llm_runtime.py`)

All 4 winning primary tier GGUFs are synchronized into `MODEL_TIERS` (`src/local_cpa/local_llm_runtime.py`), and all companion vision projectors (`mmproj`), `RCO-12G`, and the `DFlash-2` speculative drafter are published on Hugging Face for Ollama and `llama-server --mmproj`:
1. **Tier 0.5 (`8–12 GB` Office Laptops / `4–6 GB` GPUs):** [`mzeidan/LocalCPA-Qwen3.5-4B-v0.1-GGUF`](https://huggingface.co/mzeidan/LocalCPA-Qwen3.5-4B-v0.1-GGUF) (`2.64 GiB` + `0.34 GiB` `mmproj-Q8_0`, `295/336` core).
2. **Tier 1 (`16 GB` Macs / `8 GB` RTX PCs):** [`mzeidan/LocalCPA-Qwen3.5-9B-v0.3.5-GGUF`](https://huggingface.co/mzeidan/LocalCPA-Qwen3.5-9B-v0.3.5-GGUF) (`5.28 GiB` + `0.58 GiB` `mmproj-Q8_0`, `318/336` core, `70/70` `MessyAuditDocs-70`).
3. **Tier 2 (`24–36 GB` Macs / `16 GB` RTX PCs):** [`mzeidan/LocalCPA-Qwen3.6-18B-A3B-v0.2-GGUF`](https://huggingface.co/mzeidan/LocalCPA-Qwen3.6-18B-A3B-v0.2-GGUF) (`10.72 GiB` + `0.84 GiB` `mmproj-F16`, `321/336` core, `100/100` `calc_ab_100`, `70/70` `MessyAuditDocs-70` in `956.6s`).
4. **Tier 3 (`32–128 GB` Macs / `24–32 GB` RTX Workstations & LAN Servers):** [`mzeidan/LocalCPA-Muse-Glimmer-1.5-30B-v0.2-GGUF`](https://huggingface.co/mzeidan/LocalCPA-Muse-Glimmer-1.5-30B-v0.2-GGUF) (`16.48 GiB` `UD-Q4_K_XL` at `324|326` on `336`, plus `11.78 GiB` `RCO-12G` at `318|320`, `1.91 GiB` `mmproj-Q8_0`, and `1.75 GiB` `dflash-Muse-Glimmer-1.5-30B-Q4_K.gguf` for `2.254×` / `106.7 tok/s` generation on `llama.cpp >= b13726`).
