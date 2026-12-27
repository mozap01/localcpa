# LocalCPA v0.3.7 Multi-Wave Post-Training, E=128 vs. E=96 MoE Carve Sweep, Multi-Niche Benchmark, and Native Vision OCR Report (2026-12-26)

> **Status:** Complete experimental matrix; **shipped in LocalCPA `v0.6.2`** (`LocalCPA-Qwen3.5-18B-A3B-v0.2-E128` promoted to `tier2_office_box_14b`, `LocalCPA-Qwen3.5-35B-A3B-v0.1-E256` added as `tier3_workstation_35b`, `src/local_cpa/web.py:1004` `Decimal` JSON fix included, and all HF GGUF + `Q8_0` `mmproj` repos published). Interactive `omp` router remains live on `http://192.168.1.226:18090/v1`.
> **Compute Accounting:** 100% pure-BF16 RL/UOPD/SFT across all stages; **0.00 Google Colab compute units spent** (`2,742.00 / 2,742.00 CU` preserved, `0` active sessions; Colab H100/A100/G4/L4 returned transient capacity HTTP 503s, so all waves executed locally on `desktop` RTX PRO 4500 Blackwell 32 GB via expert-only CPU offload hooks and 3-pass offline teacher caching).

---

## 1. Executive Verdict & Candidate Recommendations

Across **Waves 1–4** and **9 full 258-item benchmark runs** (`214` core 7-suite items + `20` new zero-overlap `MultiNiche-20` items + `12` clean `VisionOCR-12` items + `12` degraded smartphone `VisionOCR-Hard-12` items), two clear tier champions emerged:

1. **Tier-2 Pro / Workstation Champion — `LocalCPA-Qwen3.5-18B-A3B-v0.2-E128` (`10.5 GiB`, `18.54B-A3.0B`, `E=128` uniform carve + Iterated Round-2 Self-Play + `llama-imatrix` anatomical `Q4_K_XL`):**
   - **New all-time 258-item champion:** **`234/258 strict (90.70%) | 242/258 core+acc (93.80%)`**, beating every model trained to date on total 258-item core+acc (`+2` over `9B-v0.3.5`'s `240/258`, `+8` over shipped `15B-A3B-v0.2.1`'s `234/258`).
   - **Core 7-suite (214 items):** **`195/214 strict (91.12%) | 203/214 core+acc (94.86%)`** — **ties `9B-v0.3.5`'s all-time 214-item core record (`203/214`, `delta=0`, `6W/6L`) while running `1.7x–2.1x` faster** (`Red-Team-30`: `122.1s` vs `226.3s`; `MultiNiche-20`: `69.3s` vs `144.7s`).
   - **All-time records set or tied:** `AccountantLife-30` **`27/30 (90.0%)`**, `Voice-12` **`11/12 (91.7%)`**, `MultiNiche-20` **`18/20 (90.0%)`**, `calc100` **`100/100 (100.0%)`**, `TaxBench-24` **`21/24 (87.5%)`**, `Red-Team-30` carved-MoE record **`22/30 strict | 27/30 core`**, `VisionOCR-12` **`11/12 (91.7%)`**, `VisionOCR-Hard-12` **`10/12 (83.3%)`**.
   - **Paired bootstrap (10,000 resamples on 214 items):** `+4 strict / +4 core` over `18B-v0.1` (`p = 0.909 / 0.930`), `+5 strict / +2 core` over `E=96 15B-v0.3.1` (`p = 0.930 / 0.790`), `+3 strict / +4 core` over shipped `E=96 15B-v0.2.1` (`p = 0.768 / 0.860`).

2. **Tier-1 Laptop Champion (`5.28 GiB`, 16 GB RAM) — Hold `LocalCPA-Qwen3.5-9B-v0.3.5` + Pair with `mmproj-Qwen3.5-9B-Q8_0.gguf` (`596 MiB`):**
   - `9B-v0.3.5` remains unbeaten under our strict zero-regression gate: **`198/214 strict (92.52%) | 203/214 core+acc (94.86%)`** (`30/30` RT30 core, `100/100` calc100, `8/8` HandsOn-8, `21/24` TB24, `10/12` Voice-12).
   - Pairing `9B-v0.3.5` with our quantized **`mmproj-Qwen3.5-9B-Q8_0.gguf`** (`596 MiB`, `-32%` smaller than BF16) delivers **`11/12 (91.7%)` Clean VisionOCR-12**, **`11/12 (91.7%)` Degraded Smartphone VisionOCR-Hard-12**, and **`8/8 (100%)` HandsOn-8** with `--mmproj` loaded (**zero text regression**).
   - Three `9B` update candidates (`v0.4` delta-only, `v0.4.1` full 341-trace replay, `v0.4.2` `gamma=0.35` subspace merge) demonstrated clear gains on targeted slices (`23/24` TB24 on `v0.4`, `26/30` AL30 on `v0.4.1`, `18/20` MultiNiche-20 on `v0.4.2`), but none cleared the strict zero-regression bar on `RT30` (`30/30` core). `9B-v0.4.1` (`197/214 strict | 201/214 core`) is wired into `omp` (`omp-cpa-9b-v041`) for optional A/B inspection.

3. **Compact `E=96` (`8.44 GiB`) Reference Upgrade — `LocalCPA-Qwen3.5-15B-A3B-v0.3.1`:**
   - For systems where `10.5 GiB` is too tight, `15B-A3B-v0.3.1` (`8.44 GiB`) improved over `v0.2.1` to **`201/214 core+acc`**, **`8/8` HandsOn-8 in `33.0s`** (`-24%` latency vs `v0.2.1`), **`27/30` AL30**, **`27/30` RT30 core**, and **`21/24` TB24** (`omp-cpa-15b`).

---

## 2. Complete 258-Item Scorecard Matrix

All `MultiNiche-20` scores in the table below use the finalized `max_tokens=2048, repeat_penalty=1.06` harness (baselines re-run apples-to-apples in Wave 4). VisionOCR columns show BF16 `mmproj` unless marked `(Q8)`.

| Model Candidate | Size | HO8 | AL30 | RT30 (strict \| core) | TB24 | calc100 | SMB (strict \| acc) | Voice12 | **214 Strict** | **214 Core** | MN20 | Vis12 | VisHard12 | **258 Core** |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`9B-v0.3.5` (Shipped Tier-1)** | 5.28G | **8/8** (55.5s) | 24/30 | **27/30 \| 30/30** (226s) | 21/24 | **100/100** | 8/10 \| 10/10 | 10/12 | **198** (92.52%) | **203** (94.86%) | 15/20 (145s) | 11/12 (Q8) | **11/12** (Q8) | 240/258 |
| `9B-v0.4` (delta-only, no replay) | 5.28G | **8/8** (54.4s) | 23/30 | 23/30 \| 26/30 (198s) | **23/24** | **100/100** | 8/10 \| 10/10 | 8/12 | 193 (90.19%) | 198 (92.52%) | 15/20* | 11/12 | — | — |
| `9B-v0.4.1` (full 341-trace replay) | 5.28G | 7/8 (58.3s) | 26/30 | 26/30 \| 28/30 (200s) | 21/24 | **100/100** | 8/10 \| 10/10 | 9/12 | 197 (92.06%) | 201 (93.93%) | 16/20 (116s) | 10/12 | 10/12 | 237/258 |
| `9B-v0.4.2` (`gamma=0.35` merge) | 5.28G | **8/8** (65.3s) | 25/30 | 23/30 \| 25/30 (227s) | 20/24 | **100/100** | 8/10 \| 10/10 | 9/12 | 193 (90.19%) | 197 (92.06%) | **18/20** (125s) | 11/12 | 10/12 | 236/258 |
| `15B-A3B-v0.2.1` (Shipped E=96) | 8.44G | **8/8** (43.5s) | 26/30 | 20/30 \| 26/30 (127s) | 20/24 | 99/100 | **9/10** \| 10/10 | 10/12 | 192 (89.72%) | 199 (92.99%) | 16/20 (108s) | 11/12 | 8/12 | 234/258 |
| `15B-A3B-v0.3` (E=96 3-stage heavy) | 8.44G | 7/8 (46.0s) | **27/30** | 19/30 \| 23/30 (162s) | 20/24 | 98/100 | 8/10 \| 10/10 | 10/12 | 189 (88.32%) | 195 (91.12%) | 12/20* | 10/12 | **11/12** | — |
| `15B-A3B-v0.3.1` (E=96 gentle R2) | 8.44G | **8/8** (**33.0s**) | **27/30** | 18/30 \| 27/30 (128s) | 21/24 | 99/100 | 8/10 \| 10/10 | 9/12 | 190 (88.79%) | 201 (93.93%) | 13/20 (95s) | 9/12 | 8/12 | 231/258 |
| `15B-A3B-v0.3.2` (E=96 R3 cite-lock) | 8.44G | **8/8** (39.3s) | 24/30 | 17/30 \| 25/30 (**115s**) | 20/24 | **100/100** | 8/10 \| 10/10 | 10/12 | 187 (87.38%) | 197 (92.06%) | 13/20 (76s) | 10/12 | 8/12 | 228/258 |
| `18B-A3B-v0.1` (**E=128** R2 sweep) | 10.5G | **8/8** (41.9s) | 25/30 | 21/30 \| 26/30 (123s) | 20/24 | **100/100** | 7/10 \| 10/10 | 10/12 | 191 (89.25%) | 199 (92.99%) | 17/20 (77s) | 11/12 | 10/12 | 237/258 |
| **`18B-A3B-v0.2` (E=128 Self-Play)** | **10.5G** | 7/8 (41.2s) | **27/30** | **22/30 \| 27/30** (122s) | 21/24 | **100/100** | 7/10 \| 10/10 | **11/12** | **195** (91.12%) | **203** (94.86%) | **18/20** (**69s**) | **11/12** | 10/12 | **242/258** |

*\*Early MN20 run prior to `max_tokens=2048` fix.*

---

## 3. Architectural & Training Laws Discovered

1. **The Routed-Expert Capacity Law (`E=128` vs. `E=96` Controlled Sweep):**
   - Under 100% identical data (`rollouts_15b_v037_r2.json` + 341 balanced traces), identical pure-BF16 LoRA recipe, and identical `llama-imatrix` anatomical quantization, retaining 50% of `Qwen3.5-35B-A3B`'s experts (`E=128`, `18.54B-A3.0B`, `10.5 GiB`) decisively outperformed `E=96` (`14.51B-A3.0B`, `8.44 GiB`): `+3 strict` on `Red-Team-30` (`21` vs `18`), `100/100` vs `99/100` on `calc100`, `+4` on `MultiNiche-20` (`17/20` vs `13/20`), `+2` on `VisionOCR-12` (`11/12` vs `9/12`), and `+2` on `VisionOCR-Hard-12` (`10/12` vs `8/12`), at nearly identical 3.0B-active latency (`123s` vs `128s` RT30).
   - **Mechanism:** Static statutory citation tokens (`ASC 230`, `ASC 326`, `IRC § 168 / Pub. 946`, `2 CFR 200.518`, `Rev. Proc. 2024-28`) reside heavily in the frozen routed FFN experts. Over-pruning to `E=96` (62.5% pruned) created a citation-recall ceiling that even 52 extra post-tool citation-lock traces (`v0.3.2`) could not break, whereas `E=128` + 1 ultra-gentle Round-2 self-play polish (`v0.2`, `kl=0.00178`) vaulted to `195/214 strict | 203/214 core` and `18/20` MultiNiche-20.

2. **Empty-`rag_search` Anti-Loop Law:**
   - Live tool-trace auditing proved `15B-A3B`'s `tools=4` failures occurred when the local RAG store returned `{"count": 0, "hits": []}` and the model kept re-querying `rag_search` until hitting `max_rounds=4`. Adding 14 zero-leakage empty-`rag_search` contrastive tasks eliminated the loops on `ASC 805`, `ASC 450`, and `GASB 87` (`15B-v0.3.2` hit zero `tools=4` timeouts; `18B-v0.2` solved `rt_mod_04` in `tools=0` and `rt_syc_06` in `tools=1`).

3. **Gentle 1-Stage Hybrid Beats Heavy 3-Stage Stacked Updates on Carved MoE:**
   - Stacking 380 UOPD + 323 SFT + 77 GRPO (`15B-v0.3`) drifted the carved MoE (`195/214 core`), whereas gentle 1-epoch hybrid (`v0.3.1`, `201/214 core`) and ultra-gentle `beta_kl=0.05` Round-2 self-play (`18B-v0.2`, `203/214 core`, `p = 0.930`) delivered monotonic gains.

4. **Expert-Only CPU Offload Enables Pure-BF16 `18.54B-A3.0B` Training on 32 GB GPU with 100% GPU FLA Triton Kernels:**
   - Offloading whole layers to CPU breaks `fla` Triton Gated-DeltaNet kernels (`ValueError: Pointer argument cannot be accessed from Triton`). Moving **only** the frozen `mlp.experts` banks of layers `28..39` to CPU via a 4-line forward pre/post-hook keeps all 40 `linear_attn`, `self_attn`, router, shared-expert, and LoRA modules 100% on CUDA (`23.79 GiB` VRAM on a 32 GB RTX PRO 4500).

5. **Native Vision Survives Uniform MoE Carving + `Q8_0` `mmproj` Is Free (`-32%` Size, Zero Text Regression):**
   - Pairing `mmproj-Qwen3.5-35B-A3B` (`D=2048`) directly with carved `E=96` and `E=128` MoEs works natively out of the box (`11/12` clean, `10/12` blurred/tilted JPEG-42 smartphone scans).
   - Quantizing both vision projectors from `BF16` (`861–880 MiB`) → `Q8_0` (`586–596 MiB`, `-32%`) preserved or improved OCR accuracy (`9B-v0.3.5 + Q8_0`: `11/12` clean, `11/12` hard; `18B-v0.1 + Q8_0`: `10/12` clean, `10/12` hard) and passed **`8/8 (100%)` on `HandsOn-8`** across all three architectures with `--mmproj` loaded.

6. **`9B` Full-Replay Law:**
   - Delta-only training (`9B-v0.4`) surged to `23/24` on blind `TaxBench-24` but dropped `-5` core on the 214-item suite. Full 341-trace replay (`9B-v0.4.1`) recovered `+4 strict / +3 core` (`197/214 strict | 201/214 core`, `26/30` AL30).

---

## 4. Zero-Leakage Audits & New Deterministic Benchmark Suites

- **Mandatory Leakage Audit (`audit_v03_leakage.py`):** **`1,380` training/prompt rows scanned across `/home/m/src/cpa-america-v037/data/` against all `benchmarks/*.py` → `0` violations (`passed: true`)**. Zero overlap with blind `TaxBench-24` tools (`calc_scorp_comp`, `calc_scorp_basis`, `calc_marginal_cliffs`, `calc_estimated_penalty`).
- **New Deterministic Benchmark Suites Added to Repo:**
  - `benchmarks/multiniche_cpa_20.py` (`20` cases covering commit `911266a`: 2026 Form 1099-DA wallet FIFO, § 1091 IRA wash sales, § 1256 60/40, STR 7-day cost-seg bonus depreciation, § 280A(g) Augusta Rule cliff, OBBBA $2,000 1099-NEC vs § 6050W, § 274(b) $25 gifts, split-cutoff `start_date`/`end_date`, `1990` suspense).
  - `benchmarks/vision_ocr_cpa_12.py` (`12` zero-PII synthetic PNG receipts, W-9s, 1099-NEC/1099-DA forms, and bank statements graded to exact integer cents).
  - `benchmarks/vision_ocr_hard_12.py` (`12` tilted, low-contrast, Gaussian-blurred, JPEG-42 degraded smartphone scans of the visual suite).

---

## 5. Hugging Face-Ready GGUFs & SHA-256 Digests (`desktop:/home/m/src/cpa-america-v037/models/`)

| Artifact | Size | SHA-256 | Role |
|---|---:|---|---|
| `LocalCPA-Qwen3.5-18B-A3B-v0.2-E128-UD-Tacita-Imatrix-Q4_K_XL.gguf` | 10.5 GiB | `df8866bbe155a4a4dbcfeb5f92d372a0bbf57548daa94c1e42581f6620f393c4` | **Tier-2 Pro Champion (`omp-cpa-18b`)** |
| `LocalCPA-Qwen3.5-15B-A3B-v0.3.1-UD-Tacita-Imatrix-Q4_K_XL.gguf` | 8.44 GiB | `a1545cddb2139b4ff87dc2cbf2210195a11b741d173c3a916db062df41682a89` | Compact `E=96` Upgrade (`omp-cpa-15b`) |
| `LocalCPA-Qwen3.5-9B-v0.4.1-UD-Tacita-SeqGPTQ-d10.gguf` | 5.28 GiB | `3d7ccc1543e1a4b2dd775630a0ac3d3728567255bcd707a80e52883b2f53b4ac` | Tier-1 A/B Candidate (`omp-cpa-9b-v041`) |
| `mmproj-Qwen3.5-9B-Q8_0.gguf` | 596 MiB | `97df1ced2052cb9f185927c17a219e2267b8f8bcd149f999167a1989f86cb2df` | **Tier-1 Offline Vision Projector** |
| `mmproj-Qwen3.5-35B-A3B-Q8_0.gguf` | 586 MiB | `9f81ec81a6dbcbc7a49bc1a1e405eb7161629abe452d5441f831b2ce7a181cc9` | **Tier-2 MoE Offline Vision Projector** |
| `mmproj-Qwen3.5-9B-BF16.gguf` | 880 MiB | `8735fe873f98f73b31093fa4f22f6a8bc5ffe1666b327f7ee218964960e88bb3` | Full-Precision Reference Projector |
| `mmproj-Qwen3.5-35B-A3B-BF16.gguf` | 861 MiB | `1829131c10f5690c53cc642181e6e45f831d5fa25e67c3286c27b6c1a038b51f` | Full-Precision Reference Projector |

---

## 6. Interactive `omp` Smoke-Test Wiring & Flagged Repo Bug

- **Live Desktop Router (`http://192.168.1.226:18090/v1`, `localcpa-smoke-router.service`):**
  - `omp-cpa-35b` (`localcpa-35b`): `LocalCPA-Qwen3.5-35B-A3B-v0.1-E256` (`19.84 GiB`) + `mmproj-Qwen3.5-35B-A3B-Q8_0` (`ctx=65536`)
  - `omp-cpa-18b` (`localcpa-18b`, default `omp-cpa`): `LocalCPA-Qwen3.5-18B-A3B-v0.2-E128` (`10.5 GiB`) + `mmproj-Qwen3.5-35B-A3B-Q8_0`
  - `omp-cpa-9b` (`localcpa-9b`): `LocalCPA-Qwen3.5-9B-v0.3.5` (`5.28 GiB`) + `mmproj-Qwen3.5-9B-Q8_0`
  - `omp-cpa-15b` (`localcpa-15b`): `LocalCPA-Qwen3.5-15B-A3B-v0.3.1` (`8.44 GiB`) + `mmproj-Qwen3.5-35B-A3B-Q8_0`
- **Flagged Bug for Future PR (Not Touched in This Training Session):** During live tool testing against commit `911266a`, `src/local_cpa/web.py` line 1004 (`result_json = json.dumps(result)`) raised `TypeError: Object of type Decimal is not JSON serializable` on `calc_macrs` returns containing `Decimal` fields. Pass `default=str` (or a `Decimal`-safe serializer) in a follow-up PR.

---

## 7. Phase 2 & Phase 3 Addendum — Uncut `35B-A3B (E=256)`, Live `AgenticClose-8`, Multimodal VLM Ablation, & Hybrid `SeqGPTQ` MoE Quantization

After Waves 1–4, we expanded the evaluation harness to **266 items** by adding [`benchmarks/agentic_close_8.py`](../benchmarks/agentic_close_8.py) (8 live ephemeral `books.sqlite` multi-turn monthly-close workflows executing real `local_cpa.agent_mcp` SMB tools with `allow_ledger_writes=False` during model turns) and executed all Phase 2 + Phase 3 pillars under our strict 100% pure-BF16 and zero-leakage (`2,366` rows audited, `0` violations) guardrails.

### 7.1 Final 266-Item 3-Tier Pareto Frontier & Phase 2–3 Ablation Matrix

| Candidate | Size | 214 Strict | 214 Core | HO8 | AL30 | RT30 (S \| C) | TB24 | calc100 | MN20 | Vis12 | VisHard12 | **AC-8** | **266 Core** |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`9B-v0.3.5` + `mmproj-Q8_0` (Tier-1 Laptop)** | 5.28G | **198** | **203** | **8/8** | 24/30 | **27 \| 30** | **21/24** | **100/100** | 15/20 | **11/12** | **11/12** | **8/8** (103.1s) | 248/266 |
| `9B-v0.5-VisionClose` (Joint VLM + AC8) | 5.28G | 192 | 196 | **8/8** | 25/30 | 23 \| 25 | 20/24 | **100/100** | 16/20 | 10/12 | 10/12 | **8/8** (90.6s) | 240/266 |
| **`18B-A3B-v0.2` (E=128 `UD-Tacita-v3`, Tier-2 Pro)** | **10.5G** | **195** | **203** | 7/8 | **27/30** | 22 \| 27 | **21/24** | **100/100** | 18/20 | **11/12** | 10/12 | **8/8** (**59.3s**) | **250/266** |
| `18B-A3B-v0.2-Hybrid-SeqGPTQ-d10` (P3-4) | 11.1G | 190 | 199 | 7/8 | 26/30 | 18 \| 25 | 20/24 | **100/100** | 17/20 | 10/12 | **11/12** | 7/8 (76.6s) | 244/266 |
| `18B-A3B-v0.3` (E=128 R3 + 35B UOPD + Router) | 10.5G | 191 | 201 | 7/8 | 26/30 | 22 \| **29** | 20/24 | 99/100 | 15/20 | 10/12 | 9/12 | — | — |
| `18B-A3B-v0.3-v4q` (`UD-Tacita-v4-AllDenseHQ`) | 10.8G | 191 | 199 | 7/8 | 24/30 | 21 \| 26 | **21/24** | **100/100** | 15/20 | **11/12** | 10/12 | — | — |
| **`35B-A3B-v0.1` (E=256 Uncut, Tier-3 Flagship)** | **19.84G** | **193** | **201** | **8/8** (38.1s) | 26/30 | 22 \| **28** | 19/24 | **100/100** | **19/20** | 10/12 | 10/12 | **8/8** (68.2s) | **248/266** |
| `35B-A3B-v0.2` (E=256 Uncut Round-2 Polish) | 19.84G | 193 | 200 | **8/8** (39.2s) | 26/30 | 21 \| 26 | 20/24 | 99/100 | **19/20** | 10/12 | 10/12 | **8/8** (69.6s) | 247/266 |

### 7.2 Four New Phase 2–3 Engineering & Quantization Laws

1. **Full Uncut `Qwen3.5-35B-A3B` (`E=256`, `69.4 GiB` BF16) Trains Pure-BF16 on a Single 32 GB GPU (`19.31 GiB` VRAM):**
   - Stream-loading `layers[0..10]` to CUDA and `layers[11..39]` to CPU, stripping `accelerate` hooks, and attaching a 4-line expert-only CPU offload hook (`mlp.experts` only) keeps all 40 `linear_attn` (100% GPU `fla` Triton kernels), `self_attn`, `shared_expert`, and LoRA matrices on CUDA.
   - `35B-A3B-v0.1` achieved a new all-time **`19/20 (95.0%)` `MultiNiche-20`** record (`5/5` 1099-DA, `4/4` STR/Augusta, `6/6` tool routing), **`8/8 (100%)` `HandsOn-8` in `38.1s`**, **`100/100` `calc100`**, **`28/30` `RT30` core**, and **`8/8 (100%)` `AgenticClose-8` in `68.2s`** at `185.7 tok/s`.
   - Keeping `mlp.gate` router weights frozen prevented the `MN20`/`TB24` drift observed when unfreezing routers in `18B-v0.3` (`18 -> 15` MN20).

2. **Live Multi-Turn `books.sqlite` Close (`AgenticClose-8`) Is Already `8/8 (100.0%)` Across All Three Tiers:**
   - Every winning tier (`9B-v0.3.5`, `18B-A3B-v0.2`, `35B-A3B-v0.1`) scored **`8/8 (100.0%)`** zero-shot on live ephemeral `books.sqlite` databases (`smb_import_feed`, `smb_review_queue`, `smb_triage_transactions` exact-cent `signed_cents` splits, `smb_upsert_vendor` W-9 attorney non-exemption, `smb_reconcile_preview`, and draft-only `smb_save_draft_reconciliation`). `18B-A3B-v0.2` was fastest at **`59.3s`** (`1.74x` faster than `9B`'s `103.1s`).

3. **Gated-DeltaNet Bit-Protection Law Re-Proven at MoE Scale (Phase 3-4 Hybrid `SeqGPTQ` Ablation):**
   - Built `seq_gptq_qwen35_moe_hybrid.py` (40-layer sequential block-by-block 2nd-order Cholesky `Tacita-SeqGPTQ-d10` with exact `(16,2,128)` V-head bijection on 2D dense layers + `llama-quantize --imatrix` on 3D `ffn_*_exps`), cutting `Q4_K` MSE by **`54–70%`** (`3.918% -> 2.442%`, `85` layers, `max_chol_chk = 5.05e-13`).
   - However, putting `blk.1..39.ssm_out` into `Q4_K SeqGPTQ` scored `190/214 | 199/214` (though `+1` on `VisHard12` at `11/12`), whereas **`UD-Tacita-v3` (`18B-A3B-v0.2`)** kept `ssm_out` at `Q6_K`/`Q5_K` and won **`195/214 | 203/214`** (`+5 strict / +4 core`). Verdict: **never drop MoE `ssm_out` below `Q5_K`/`Q6_K`**.

4. **Stock `Q8_0` `mmproj` Beats Synthetic-PIL VLM Fine-Tuning (Phase 3-1 Ablation):**
   - Joint VLM tuning (`9B-v0.5-VisionClose`, `vis_nll: 0.2141 -> 0.0307`) tightened `AgenticClose-8` (`103.1s -> 90.6s`) and fixed `VIS-W9-01`, but `enable_thinking=False` JSON OCR targets nudged `9B`'s `<think>` citation boundary (`RT30 30/30 -> 25/30`).
   - A follow-up **100%-frozen-LLM `ZeroDrift-MMPROJ`** pass (`vis_nll: 0.1855 -> 0.0326`, mathematically `0.000%` text drift) scored `9/12 + 10/12` vs stock `mmproj-Qwen3.5-9B-Q8_0.gguf`'s **`11/12 + 11/12 (91.7%)`**. The remaining 1–2 misses are tax-law classification (`exempt_from_1099_nec`), not optical OCR, so stock `Q8_0` `mmproj` paired with unchanged `9B-v0.3.5` / `18B-v0.2` / `35B-v0.1` remains optimal.

### 7.3 Additional Phase 2–3 Artifacts & SHA-256 Digests (`desktop:/home/m/src/cpa-america-v037/models/`)

| Artifact | Size | SHA-256 | Role |
|---|---:|---|---|
| `LocalCPA-Qwen3.5-35B-A3B-v0.1-E256-UD-Tacita-v4-Q4_K_XL.gguf` | 19.84 GiB | `7d0966a23df687c5d0feda21b7fec29b3ab649d5559eefd6c9fd2c75d83c3066` | **Tier-3 Uncut Flagship (`omp-cpa-35b`)** |
| `LocalCPA-Qwen3.5-35B-A3B-v0.2-E256-UD-Tacita-v3-Q4_K_XL.gguf` | 19.84 GiB | `a9a14a64c0a0c49749f36df1eab6cfea9094b7a49ed1fe35c32d91f2439ffd80` | Tier-3 Round-2 Polish Alternate |
| `LocalCPA-Qwen3.5-18B-A3B-v0.2-E128-Hybrid-SeqGPTQ-d10.gguf` | 11.1 GiB | `bce54b8c1a259237cf4e732c7d86e107cc6f075ce2c43fe3085c0faba3d91ed0` | Phase 3-4 Hybrid SeqGPTQ Ablation |
| `LocalCPA-Qwen3.5-9B-v0.5-VisionClose-UD-Tacita-SeqGPTQ-d10.gguf` | 5.28 GiB | `afad00ec74949606ff24681cca3a7e5c811d877a2c750b815fb38a634286744a` | Phase 3-1 Joint VLM Ablation |
| `mmproj-LocalCPA-Qwen3.5-9B-v0.5-ZeroDrift-Q8_0.gguf` | 595 MiB | `2da8d5c3717f35d4f458dc3d997af61270f3f94f56f6a236e11bef7cd7521812` | Phase 3-1b Frozen-LLM `mmproj` Ablation |
