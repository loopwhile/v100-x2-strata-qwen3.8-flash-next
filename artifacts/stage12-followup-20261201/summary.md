# P520 `S12-C1T` Follow-up: Context-Length Scaling & 2-GPU Layer-Split Measurements (2026-12-01 KST)

> **Status:** All single-batch measurements completed **PASS**, test containers stopped cleanly, and P520 returned to idle (`0 MiB` VRAM used, `135–1245 MHz` clock lock, `150 W` caps).
> **Serving Contract:** Unchanged. Promoted dual-agent serving pair `p520-llm-a` and `p520-llm-b` (`S12-C1T`, release `s12-c1t-20261125T230758`) remain preserved stopped at rest.

---

## 1. Shared Engine & Safety Contract

All 2026-12-01 measurements used the promoted **`S12-C1T`** image and recipe with prefix reuse disabled (`--prompt-cache 0`) and identical 131,072-token engine context:

- **Image**: `strata-v100:stage12-0.1.67-c1` (`sha256:33b61b0432e81c44a6d212ca38be46b4191a989a65c4a0141e2cbc9b116f10ec`)
- **Engine**: pinned `0.1.67` (`d46f5f268f8ed797e83a5c63a69bffbd7a581cf6`) + `stage12-d1/d2/d3.patch`, `/opt/strata/engine/strata` (`c01770d00bd49985f008e39d722b996f0ad476545c8bd50bb96ad8a66ed52dda`)
- **Model / Context / KV**: `IQ3_XXS`, `--max-context 131072`, `--kv int8 --kv-resident 32768`, `--prefill auto:8192`, `--prompt-cache 0`
- **Drafter**: stock DFlash2 (`--draft dflash2 --draft-fallback none --spec 8 --draft-conf 0.7`, `qwen3.8-flash-next-dflash2.q4_0-selq4.pack`)
- **14 Verified `S12-C1T` Env Overrides**: `STRATA_OOMD_ROOM=0`, `STRATA_AVX512BW_IQ=22`, `STRATA_IQ_MT_MIN=1`, `STRATA_IQ_GATHER=1`, `STRATA_IQ256_GATHER=1`, `STRATA_Q2_BITPLANE=1`, `STRATA_MMAP_ADAPT_ASYNC=1`, `STRATA_COLD_OVERLAP=5`, `STRATA_HC_V100=1`, `STRATA_SELECT_SIMT=1`, `STRATA_ATTN_DAILY=1`, `STRATA_GR_UP75=1`, `STRATA_FUSE_WAIT=2`, `STRATA_ROUTE_TAIL_SKIP=7`
- **Host Policy**: `135–1245 MHz` SM clock lock (`v100-clock-lock.service`), `150 W` power caps per V100

---

## 2. Dual-Agent (1 GPU per Agent) Context-Length Scaling (`32K` / `64K` / `128K`)

Two independent 128K-context agents (`A` on GPU0 / CPUs `0-2,6-8`; `B` on GPU1 / CPUs `3-5,9-11`), running concurrent C2-style Project A & Project B requests (`output_tokens` max 4096, min 1024):

| Budget | Run ID / Phase | Cache State | Agent | Prompt / Output (tok) | Prefill (tok/s) | Decode (tok/s) | TTFT (s) | Expert Hit | DFlash2 Accept |
|---|---|---|---|---:|---:|---:|---:|---:|---|
| **32K** | `len-20261201T232216` (`batch-32k`) | Warm (0 major faults) | **A** | `28,663` / `1,591` | `954.7` | `41.8` | `30.15` | `85.1%` | `912 / 1,183` (77.1%) |
| **32K** | `len-20261201T232216` (`batch-32k`) | Warm (0 major faults) | **B** | `28,664` / `2,315` | `960.9` | `47.6` | `29.96` | `88.1%` | `1,293 / 1,589` (81.4%) |
| **64K** | `len-20261201T232216` (`batch-64k`) | Warm (0 major faults) | **A** | `61,431` / `1,374` | `1,028.2` | `47.5` | `59.90` | `88.8%` | `766 / 981` (78.1%) |
| **64K** | `len-20261201T232216` (`batch-64k`) | Warm (0 major faults) | **B** | `61,431` / `1,904` | `1,039.3` | `46.6` | `59.27` | `87.7%` | `1,069 / 1,305` (81.9%) |
| **128K** | `noise-20261201T231243` (`diagnostic-1`) | **Cold post-reboot** (~24 GB OS read/agent) | **A** | `126,967` / `2,076` | `883.8` | `43.5` | `143.90` | `87.3%` | `1,148 / 1,441` (79.7%) |
| **128K** | `noise-20261201T231243` (`diagnostic-1`) | **Cold post-reboot** (~24 GB OS read/agent) | **B** | `126,968` / `1,966` | `889.3` | `45.9` | `143.01` | `88.9%` | `1,063 / 1,314` (80.9%) |
| *128K Ref* | *`c1t-20261125T205904` (Stage 12 median)* | *Warm* | *A / B* | *`126,967` / `126,968`* | *`1,039.4 / 1,046.8`* | *`41.3 / 45.2`* | *`122.40 / 121.54`* | *`86.4–87.1% / 88.1–88.9%`* | *—* |

Notes:
- `noise-20261201T231243` ran immediately after a host reboot (`boot_id: c573e789...`) during acoustic noise measurement (`4,163 / 3,306` major faults, `24.4 / 23.8 GB` OS storage read), explaining the lower prefill (`883.8 / 889.3 tok/s`) vs warm `S12-C1T` (`1,039.4 / 1,046.8 tok/s`).
- In `batch-32k`, Agent B decoded faster (`47.6` vs `41.8 tok/s`) despite generating more tokens (`2,315` vs `1,591`) because both stayed within `--kv-resident 32768` (`99.39% / 99.56%` KV VRAM hit), B had higher expert hit rate (`88.1%` vs `85.1%`) and DFlash2 acceptance (`81.4%` vs `77.1%`), and B ran its final ~10.4 s solo after A completed.

---

## 3. Single-Agent 2-GPU Layer Split (`S12-SPLIT`: `split-20261201T233451`)

One 128K-context agent spanning **both GPUs** (`"gpu": [0, 1]`, `"layer_split": "auto"`, CPUs `0-11`) running Project A at `32K`, `64K`, and `128K` with warm page cache (`0` major faults):

- **Auto Layer Split Placement (`K=26`)**:
  - `CUDA0`: layers `0–25` (`3.10 GiB` dense weights)
  - `CUDA1`: layers `26–47` + output head + DFlash2 (`6,107` expert slots / `11.21 GiB`)
  - Combined expert caches hold **14,573 of 24,576 profiled pairs (~98.5% of routed mass)**, pushing decode expert cache hit rate from `85–89%` (1-GPU) to **`98.7–99.0%`**.
  - Pipeline-parallel chunk relay (`8192` tokens/chunk) across 2 GPUs plus uncontended 12-thread CPU access (`0-11`).

| Budget | Phase | Prompt / Output (tok) | Prefill (tok/s) | Decode (tok/s) | TTFT (s) | Wall (s) | Expert Hit | DFlash2 Accept |
|---|---|---:|---:|---:|---:|---:|---:|---|
| **32K** | `solo-32k` | `28,663` / `2,182` | **1,394.8** | **81.8** | **20.65** | `47.29` | `99.0%` | `1,275 / 1,584` (80.5%) |
| **64K** | `solo-64k` | `61,431` / `2,220` | **1,587.1** | **82.9** | **38.84** | `65.59` | `98.9%` | `1,356 / 1,643` (82.5%) |
| **128K** | `solo-128k` | `126,967` / `2,259` | **1,698.5** | **85.5** | **74.94** | `101.33` | `98.7%` | `1,493 / 1,729` (86.3%) |

### Comparison vs 1-GPU Dual-Agent (`S12-C1T` Warm)

- **Prefill**: `955–1,047 tok/s` (1-GPU) → **`1,394.8–1,698.5 tok/s`** (2-GPU split, **+46% to +63%**), cutting 128K TTFT from `122.40 s` to **`74.94 s`**.
- **Decode**: `41.3–47.6 tok/s` (1-GPU) → **`81.8–85.5 tok/s`** (2-GPU split, **~1.8x to ~2.0x**), driven primarily by raising decode expert cache hit rate to `98.7–99.0%` across the doubled VRAM budget.

---

## 4. Receipts

- [noise-20261201T231243-progress.json](noise-20261201T231243-progress.json)
- [len-20261201T232216-progress.json](len-20261201T232216-progress.json)
- [split-20261201T233451-progress.json](split-20261201T233451-progress.json)
