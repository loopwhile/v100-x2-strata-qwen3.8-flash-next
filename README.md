# Qwen3.8-Flash-Next on Dual Tesla V100 GPUs with Strata

A reproducible Volta inference and kernel optimization project for Lenovo ThinkStation P520.

## Current configuration (2026-12-05)

| Hardware / runtime | Contract |
|---|---|
| CPU / RAM | Xeon W-2135, 6C/12T; 64 GB |
| GPUs | Tesla V100 SXM2 16 GB ×2, 150 W configured cap each, 135–1245 MHz |
| Production | S12-C1T, IQ3_XXS, Strata 0.1.67 + d1/d2/d3, stock DFlash2 |
| Production topology | GPU0/A and GPU1/B independent 128K INT8 agents |
| Stage 13 target | Independent 256K INT8 agents ×2, image input enabled (CPU vision first) |
| Research | Stage 13, IQ3_XXS and IQ3_S, shared Volta kernels |
| Research base | 0.1.73 + U1 D1/D2/D3; Phase 0–1 complete, Phase 2 pending approval |

Production S12-C1T historical 128K C2 medians: A/B prefill 1039.4/1046.8 tok/s, decode 41.3/45.2 tok/s, TTFT 122.40/121.54 s, quality 4/4 each. IQ3_S historical S11-D4 prefill 893.8/898.0, decode 23.3/23.4. These are historical C2, not new G-series scores. [Consolidated results](docs/CONSOLIDATED_BENCHMARKS.md) · [Stage 12 review](docs/STAGE12_FINAL_REVIEW.md).

## Work directly on P520

From a client terminal:

```bash
ssh p520
cd ~/v100-x2-strata-qwen3.8-flash-next
git pull --ff-only
codex   # or agy
```

Use P520 for all Git, source, Docker, tests and evidence. ThinkPad is an SSH/API client; no separate development checkout is required. CLI sessions are managed by their native resume commands, not a project resume skill. Read [AGENTS.md](AGENTS.md) for shared development and safety rules.

## Serving

On P520, from this repository (only start/stop as needed and with user approval):

```bash
python3 scripts/127-p520-serving.py start
python3 scripts/127-p520-serving.py check
docker ps -a --filter name=p520-llm-
docker stop -t 30 p520-llm-a p520-llm-b
```

| | Agent A | Agent B |
|---|---|---|
| GPU / CPU affinity | 0 / 0-2,6-8 | 1 / 3-5,9-11 |
| Stable model ID | p520-llm-a | p520-llm-b |
| P520 base URL | http://127.0.0.1:8080/v1 | http://127.0.0.1:8081/v1 |
| ThinkPad forwarded URL | http://127.0.0.1:18080/v1 | http://127.0.0.1:18081/v1 |

Keep the existing tunnel, aliases, production and rollback assets unchanged. Exact configuration and recovery: [P520_SERVING.md](docs/P520_SERVING.md).

## Research and measurement

- [Stage 13 plan](docs/STAGE13_PLAN.md), [progress](docs/STAGE13_PROGRESS.md), [source audit](docs/STAGE13_SOURCE_AUDIT.md), [Phase 1 report](docs/STAGE13_PHASE1_REPORT.md).
- [Common G-series benchmark protocol](docs/BENCHMARK_PROTOCOL.md): Micro → Parity → G1 smoke → final G2/G3/G4. One G1 and three batches at each scored gate per model/recipe. V2 uses the unchanged G-series workloads on 256K vision-enabled serving. G4 stays 126968 actual input + 4096 output; full 256K and image quality/stability are separate checks. [Phase 2 plan](docs/STAGE13_PHASE2_PLAN.md).
- [Consolidated C2 benchmark database](docs/CONSOLIDATED_BENCHMARKS.md) and [CSV](docs/consolidated-benchmarks.csv) preserve historical results. [December 1 length/split measurements](artifacts/stage12-followup-20261201/summary.md) are separate historical diagnostics.
- New engines and kernels are developed in isolated builds. Measure real dispatch, parity, cache, CPU/GPU overlap and I/O, and compare only equivalent workload/cache conditions. Do not rerun closed arms or promote based on a speed-only result.

## Layout and provenance

```text
AGENTS.md       Common development contract
docs/           Plans, progress, serving, reports and benchmark protocol
bench/          Versioned workloads and harnesses
docker/         Engine build tooling and independent patches
scripts/        Deployment, historical runners and development utilities
tests/          CPU/static tests
artifacts/      Tracked compact evidence and SHA256 manifests
results/        Gitignored raw data, releases and logs (P520)
.work/          Gitignored source/audit workspaces (P520)
```

Model data remains under `/srv/models/{strata-iq3xxs,strata-iq3s,strata-data}`. Stage 13 original lab directories remain in the P520 home directory. No tracked state/resume file is required. Earlier documentation and prior state are retained in Git: [historical README](https://github.com/loopwhile/v100-x2-strata-qwen3.8-flash-next/blob/6946128d9a6abf327d9f11b1c9971934e4a8879c/README.md) · [historical state](https://github.com/loopwhile/v100-x2-strata-qwen3.8-flash-next/blob/6946128d9a6abf327d9f11b1c9971934e4a8879c/state/current.md). Archived stage handoffs/runners may mention the old ThinkPad workflow and state file; those instructions are closed, not active.

Sources: [Strata](https://github.com/Niko1221/Strata), [V100 fork](https://github.com/jmnargi/Strata-V100), [own P100 research](https://github.com/loopwhile/nvidia-tesla-p100-x2-llm). Check license and pinned revision before adapting code.
