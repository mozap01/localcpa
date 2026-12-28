---
name: localcpa-model-training
description: >-
  LocalCPA post-training, MoE carving, Gated-DeltaNet quantization (`Tacita-SeqGPTQ-d10`,
  RCO/GSQ), speculative VLM serving (`DFlash-2` + `--mmproj`), and 336-item deterministic
  evaluation laws across `Qwen3.5` (4B/9B), `Qwen3.6` (18B-A3B), `Qwen3.8` (27B),
  `Muse-Glimmer-1.5-30B`, and `Gemma-4`. Activate BEFORE training, carving, quantizing,
  benchmarking, or promoting any open-weight checkpoint for LocalCPA.
---

# LocalCPA Post-Training, Compression & Runtime Laws

Read the matching engineering report below before running post-training, MoE expert carving, quantization, or `MODEL_TIERS` promotion (and load global `home-lan-compute` for `desktop` GPU etiquette and `hf-model-release` before uploading GGUFs).

## 1. Active 4-Tier Production Winners (`336`-Item Deterministic Matrix)

- **Tier 0.5 (`8–12 GB` PCs / `4–6 GB` GPUs):** `LocalCPA-Qwen3.5-4B-v0.1-UD-Tacita-SeqGPTQ-d10` (`2.64 GiB` + `0.34 GiB` `mmproj-Q8_0`, `284` strict | `295/336` core `87.8%`, `98/100` `calc_ab_100`, `4.3 GiB` loaded VRAM).
- **Tier 1 (`16 GB` Macs / `8 GB` RTX PCs):** `LocalCPA-Qwen3.5-9B-v0.3.5-UD-Tacita-SeqGPTQ-d10` (`5.28 GiB` + `0.58 GiB` `mmproj-Q8_0`, `313` strict | `318/336` core `94.6%`, `30/30` `RT30` core, `70/70` `MessyAuditDocs-70`).
- **Tier 2 (`24–36 GB` Macs / `16 GB` RTX PCs):** `LocalCPA-Qwen3.6-18B-A3B-v0.2-E128-UD-Tacita-v3-Q4_K_XL` (`10.72 GiB` + `0.84 GiB` `mmproj-F16`, `312` strict | `321/336` core `95.5%`, `100/100` `calc_ab_100`, `70/70` `MessyAuditDocs-70`).
- **Tier 3 (`32–128 GB` Macs / `24–32 GB` RTX Workstations & LAN):** `LocalCPA-Muse-Glimmer-1.5-30B-v0.2-UD-Q4_K_XL` (`16.48 GiB` + `1.91 GiB` `mmproj-Q8_0` + `1.75 GiB` `dflash-Muse-Glimmer-1.5-30B-Q4_K.gguf` for `2.254×` / `106.7 tok/s`, **`324` strict | `326/336` core `97.0%`**, `24/24` `TB24`; `11.78 GiB` `RCO-12G` scores `318|320` at `14.6 GiB` VRAM). Note: for manual Ollama pulls on the 30B repo, always include `:UD-Q4_K_XL` (`ollama run hf.co/mzeidan/LocalCPA-Muse-Glimmer-1.5-30B-v0.2-GGUF:UD-Q4_K_XL`) because tagless `:latest` resolves to `RCO-12G`.

## 2. Canonical Research Reports (Progressive Reading Index)

1. **`v0.1 → v0.3.4` Laws & `9B` Verdict:** [`docs/post-training-and-9b-verdict-2026-12-22.md`](../../../docs/post-training-and-9b-verdict-2026-12-22.md)
   - Pure-BF16 Sparse `UOPD`, Hindsight Rescue, `IntraGPTQ-d10`/`Tacita-SeqGPTQ-d10`, `8B` vs. `Qwen3.5-9B` verdict, and `--reasoning-budget 512` `llama-server` anti-ramble law.
2. **MoE Carving & Gated-DeltaNet Bit Protection:** [`docs/model-compression-research-2026-12-22.md`](../../../docs/model-compression-research-2026-12-22.md) & [`docs/post-training-v035-and-15b-carving-2026-12-25.md`](../../../docs/post-training-v035-and-15b-carving-2026-12-25.md)
   - Uniform stock-`llama.cpp` MoE carving (`35B-A3B` → `11B–18B`), Gated-DeltaNet `attn_v`/`ssm_out` sensitivity, and `Self-Prior Hijack` (`think` vs. `fast`) tool diagnostics.
3. **`v0.3.7–v0.3.9` Multi-Wave MoE & Vision Laws:** [`docs/post-training-v037-multiday-2026-12-26.md`](../../../docs/post-training-v037-multiday-2026-12-26.md)
   - `E=128 > E=96` routed-expert capacity law, uncut `35B-A3B` pure-BF16 expert CPU offload on 32 GB VRAM, MoE `ssm_out >= Q5_K/Q6_K`, stock `Q8_0` `mmproj` vs. synthetic VLM, and live `books.sqlite` `AgenticClose-8`.
4. **Multi-Architecture 266-Item Shootout (`Muse-Glimmer` & `Qwen3.6`):** [`docs/post-training-muse-glimmer-and-qwen36-2026-12-27.md`](../../../docs/post-training-muse-glimmer-and-qwen36-2026-12-27.md)
   - ATEM `--reasoning-budget 640 --chat-template-kwargs '{"reasoning_effort":"low"}'` `<|eom|>` recipient-hijack law, pure-BF16 `StreamedLayerCheckpoint`, and `llama.cpp >= b13726` integration.
5. **Overnight 4-Lane 336-Item Matrix (`4B`, `18B-v0.2`, `Qwen3.8-27B`, `RCO-12G`, `DFlash-2`):** [`docs/post-training-overnight-4lane-2026-12-28.md`](../../../docs/post-training-overnight-4lane-2026-12-28.md)
   - Universal dynamic-`d_mid` `Tacita-SeqGPTQ-d10` (`d_mid != hidden_size` on `4B` & `27B`), 128-token chunked `262K`-vocab softcapped CE+KL backward (`-5.8 GiB` VRAM), `Gemma-4` `<|tool_response>` `offset_mapping` masking, `RCO` vs. `GSQ` Hessian compensation, and simultaneous `--spec-draft-model` (`DFlash-2`) + `--mmproj` serving.

## 3. Non-Negotiable Training & Evaluation Guardrails

- **Zero Benchmark Leakage:** Every training trace pack MUST pass `audit_v03_leakage.py` and `audit_overnight_leakage.py` (`0` violations across all 12 suites / `336` items) before training begins.
- **Pure-BF16 Over 4-Bit QLoRA:** Train in pure `bfloat16` (using `StreamedLayerCheckpoint` + detached `setsid` outside `systemd-run --user` for `27B–35B` models so Ubuntu `systemd-oomd` never kills `user@1000.service`).
- **Non-Blocking Maintainer Review:** Interactive manual CPA workflow review is recommended before cutting a user-facing release, not a blocker to continuing model training, carving, quantization, or runtime ablations.
