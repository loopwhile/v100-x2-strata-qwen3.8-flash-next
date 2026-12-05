# Common dual-V100 benchmark contract — V100-DUAL-GATES-v2

Applies prospectively to Stage 13 Phase 2 onward and subsequent Stages. V2 changes the serving envelope to 262144 context + vision enabled; v1 retained. G1–G4 inputs, outputs, prompts, sampling and repeats unchanged. Historical C2 and Phase 0–1 are unchanged; no retroactive reruns. This document specifies the contract, not permission to execute GPU work.

## Matrix

| Gate | Nominal input | Effective input (post-template) | Output | Valid dual batches | Purpose |
|---|---:|---:|---:|---:|---|
| Micro | actual kernel shapes | — | — | bounded repeats | isolated latency |
| Parity | fixed reference fixtures | — | — | affected paths | numerical correctness |
| G1 | 1024 | 1024 | 1–256 (max 256) | 1 | functional marker smoke |
| G2 | 32768 | 32768 | exactly 4096 | 3 | 32K input |
| G3 | 65536 | 65536 | exactly 4096 | 3 | 64K input |
| G4 | 126976 | 126968 | exactly 4096 | 3 | nominal 124K input |

Strata 0.1.73 `terminal/serve/server_parts/base.py` (pinned 781d7d55abe30) defines `CTX_SLACK = 8`: the engine rejects prompt + max_new + 8 > context. Prior C2 already reserves these cells. With context 131072, nominal 126976 + 4096 cannot fit. The fixed effective G4 input is 126968, inclusive of chat template/special tokens; do not let the server silently fit/shorten the completion. V2 retains exactly 126968 input although serving capacity is 262144; the 8-cell adjustment is inherited from v1. G4 TTFT target remains 85s for this workload. Reverify actual pinned frontend and engine context overhead; a different slack requires an explicit versioned amendment, not silent calibration. G2/G3 are actual input lengths, unlike old 32K/64K total-context tests.

## Workflow

Micro + Parity for each kernel or impacted shape; bounded G1 for viable engine/memory/integration candidates. G2–G4 only for the final selected candidate per quant/recipe, not each patch. A full final matrix is 10 dual batches per quant (G1 once, each scored gate three valid batches). Unchanged, contract-matching G1 may be reused. Never rerun old C2 for convenience. Optional diagnostic controls need a specific reason and approval; record separately.

Same quant on both independent agents, GPU0/A and GPU1/B, fixed cpusets, 256K INT8 and vision enabled (engine --vision and /health images=true), explicit prefill cap 8192, no prompt cache/prefix reuse, actual DFlash2 and no fallback. Text-only G-series runs the same final vision-enabled recipe, including reader lifecycle; never disable vision for scores. External supervisor records reader/mmproj/config hashes, actual reader mode and process/asset receipts. Health alone is not image correctness. V1–V6 and L1–L4 are separate non-scored checks in Phase 7, not G5. Exact recipe and model/draft/template/image/engine hashes, distinct deterministic A/B prompts, temperature 0, top_p 1, seed 520. Fresh model processes for every scored batch, sequential campaigns per quant. OS page cache is distinct from prefix cache; record pre/post residency, faults and physical reads, compare equivalent cache states, do not drop caches. No forced EOS suppression or artificial duplicate output. Natural early EOS is an invalid fixed-length score, retain it. No automatic retries. If 4096 output cannot be achieved, report BLOCKED/partial and request a versioned workload amendment.

## Reusable tooling

`bench/workloads/v100-gates-v2.json` is the default manifest. `--contract v1` (before subcommand) selects the retained historical envelope; v1 and v2 payloads/summaries cannot be mixed. `bench/g_v100_contract.py` reuses the immutable C2 project seed blocks and tokenizer adapter, not its old scoring contract. It provides:
- `plan`: offline matrix validation and repeat plan; no Docker, GPU or network.
- `prepare`: use the actual server's Python/frontend/tokenizer to materialize exact post-template IDs, payloads and hashes; fails closed if exact length cannot be produced. No inference.
- `run`: one concurrent batch against two already-prepared isolated P520 loopback endpoints; checks explicit opt-in, container placement, engine hash, actual args, health, DFlash2 counters, prompt counts, output counts, overlap and post-health. Saves request/metrics/status and mechanical verdict. No automatic server launch/restart/retry.
- `summarize`: requires one valid G1 or three valid distinct fresh-process scored batches for the selected gate, same recipe/manifest/payloads. Produces mechanical A/B medians, not production certification.

Offline check (P520 repo):

```bash
python3 bench/g_v100_contract.py plan
python3 -m unittest discover -s tests -p 'test_g_v100_contract.py' -v
```

Example preparation, in the same Python environment as the actual Strata API server (e.g. approved CPU-only toolchain container, project and tokenizer mounted; use container-visible paths):

```bash
python3 bench/g_v100_contract.py prepare --gate G1 --config /path/to/agent-a.json --strata-root /opt/strata/terminal --out /path/to/new-g1-payloads
```

Use `run --help` for explicit arguments. Run is a request-layer harness; the stage runner/operator **must** supervise live safety and collect full-lifetime GPU/host/engine telemetry, asset and actual launch receipts, clean startup/cleanup, boot ID, logs and I/O/PSI. Do not run against production containers/ports. Before issuing `--execute`, verify live preflight and authorization, exclusive experiment ownership, both process environments, pack/tokenizer equality and no-fit output behavior. Stop the owned experiments on fatal safety events. The request harness does not itself provide full-lifetime telemetry or a safety watchdog and its mechanical pass is not a complete benchmark PASS. Integrate with the relevant stage supervisor before official measurements.

Record per-agent PP/TG/TTFT/wall, actual input and output, finish, cached tokens, actual concurrent decode interval, DFlash2 accepted/offered, expert/KV hit/miss/slots, CPU wait/H2D, process/full-lifetime GPU power/temperature avg/peak/clock, VRAM/RAM RSS/PSS, MemAvailable/PSI, page faults/reads/swap and Xid/ECC. Preserve raw outputs and invalid runs; SHA256 manifests + concise tracked reports. Mechanical medians are only official when every batch has complete safety/telemetry and valid preflight plus frozen workload, same recipe and quality evidence. Quality/long-context recall, coding, structured output, tool calls and rollback remain separate gates.

## Legacy

Original `bench/workloads/v100-gates-v1.json`, `bench/c2_v100_contract.py`, `bench/workloads/v100-performance-v1.json` and C2 dataset are untouched. C2 used ~126967 actual input and variable output (minimum 1024); new G4 uses fixed 4096. Do not combine results under one label or claim direct causal improvement. Historical records are linked from [consolidated benchmarks](CONSOLIDATED_BENCHMARKS.md).
