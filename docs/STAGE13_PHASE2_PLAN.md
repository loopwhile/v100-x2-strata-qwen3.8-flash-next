# Stage 13 Phase 2 — 256K Memory, Expert Cache & Vision Optimization

- 작성일: 2026-12-05 KST
- 상태: **계획 확정 / P520 실행 승인 대기**. 본 커밋은 문서 승인·등록이며 GPU 실행, 운영 중단, 운영 승격 승인이 아니다.
- 상위 계약: [Stage 13 계획](STAGE13_PLAN.md), [진행 기록](STAGE13_PROGRESS.md), [AGENTS.md](../AGENTS.md), [G-series](BENCHMARK_PROTOCOL.md), [운영 계약](P520_SERVING.md).
- 완료된 Phase 0 (`5dc47d841194`), Phase 1 (`6946128d9a6a`), 환경 개편 (`3acb31dcf4e0`, `8f26fcde64aa`)은 재실행하지 않는다.

## 1. 목표 및 불변 조건

두 독립 GPU에서 동일 quant의 256K Vision-enabled 에이전트 A/B를 동시 실행하며 IQ3_XXS 및 IQ3_S를 순차 개발한다. Stage 13 최종 목표는 각 모델의 각 에이전트 PP 1500+ / TG 50+ tok/s, G4 TTFT <=85s이다. 2026-12-06 사용자 지정 TG 목표 개정; PP/TTFT 및 G1–G4 입력/출력/반복 유지. Phase 2는 이를 위한 메모리 기반 연구이며 목표의 달성 보장이나 공식 성능 판정 단계가 아니다.

- P520 전용 checkout, W-2135 6C/12T, RAM 64GB, V100 SXM2 16GB ×2, 150W configured cap, 135–1245 MHz 정책, GPU0/A cpuset 0-2,6-8, GPU1/B 3-5,9-11 불변. RAM/GPU/PSU/OS/sysctl/swap/fan/tunnel 변경 금지.
- 262144 context, INT8 KV, `--vision` 및 검증된 reader/mmproj/API (CPU 우선), 명시적 prefill auto:8192 최대, prompt-cache 0, DFlash2 spec8/conf0.7 및 fallback none 유지. 기존 route tail skip 7을 동일-route 비교에 유지하되 추가 근사 금지. route=0 품질 참조와 장문 품질은 별도 검증; route 7을 exact routing이라고 부르지 않는다.
- 공통 연구 엔진: Strata 0.1.73 source `781d7d55abe30e99eb9394a8601f68536cf99f6c` + stage13-u1-d1.patch + stage12-d2.patch + stage12-d3.patch. Phase 1 binary SHA256 `730d37f3fffa3ff4fc1f2ab71a7308777514d8ec125e7ec0db4baef68a7c2114`. 14 overrides 및 모델별 pack/selector/config는 [Phase 1](STAGE13_PHASE1_REPORT.md)에서 재사용·검증. 신규 엔진 전환 금지.
- S12-C1T 및 rollback 자산, 모델 파일, stable ports/IDs 보존. 사용 중인 운영을 임의 중단하지 않는다. 실험 전 사용자 승인과 live preflight 필요. 실험용 이름/포트/빌드 분리. Phase 2 종료 후 Phase 3 자동 착수 금지.

## 2. 근거와 우선순위

[Phase 1 보고서](STAGE13_PHASE1_REPORT.md), [short TSV](../artifacts/stage13-phase1-20261205/short-comparison.tsv), [CUPTI window TSV](../artifacts/stage13-phase1-20261205/gpu-window-summary.tsv) 기반. 아래는 선정 엔진의 dual 8192-input/384-output 진단, 공식 G-series 점수 아님.

| 항목 | IQ3_XXS A/B | IQ3_S A/B |
|---|---:|---:|
| PP tok/s | 567.0/567.2 | 225.2/225.2 |
| TG tok/s | 38.6/39.8 | 24.7/24.3 |
| Expert slots | 5587 | 4552 |
| Expert hit | 84.0/82.9% | 75.6/75.5% |
| Peak VRAM MiB | 15473/15473 | 15479/15479 |
| CPU expert ms/window | 31.70/35.32 | 69.96/68.75 |
| GPU-reach wait ms/window | 16.12/16.35 | 16.73/16.58 |
| Process read GiB | 0.691/5.617 | 14.092/14.644 |
| Major faults | 27/96 | 813/755 |
| Post-request PSS MiB | 27416/21696 | 20068/20158 |
| KV hit | 99.12/99.08% | 99.12/99.13% |

- 이전 .67과 비교의 cache 상태 및 CUPTI 단일 GPU 진단 조건이 달라 인과적 개선율로 사용 금지. 프로세스별 read 합은 host block-device read와 구분한다. PSS와 page cache를 중복 합산하지 않는다. CPU/GPU/PCIe 타이머 중첩을 단순 합산하지 않는다.
- IQ3_S는 slot 18.5% 감소, miss 약 1.48배, CPU 비용이 높다. 먼저 expert 배치, storage/page fault, H2D/wait 감소를 검증한다. GPU Gate/Up packed-sign의 Phase 1 단일 GPU 진단 전체 decode 시간 감소 상한은 XXS 약 1.3%, S 약 3.3% (해당 kernel 제거 가정). 실제 이득은 더 작을 수 있어 후속 Phase 4로 둔다.
- 역사적 C2 느린 A: XXS 1039.4 PP/41.3 TG/122.40s; S 893.8 PP/23.3 TG/142.30s. 목표까지 각각 PP +44.3%/+67.8%, TG +21.1%/+114.6%, TTFT -30.6%/-40.0% 필요. TG 시간 24.21→20.00 ms/token, 42.92→20.00 ms/token. 기존 C2와 G4는 output 계약이 다르므로 직접 causal 비교 금지.
- 명목 VRAM 차이 911/905 MiB는 실제 안전 가용량이 아니다. 실제 total/free, late allocation, guard, long-context workspace 확인 전 cache로 전환 금지.

## 3. 실행 순서

| ID | 범위 | 산출물 |
|---|---|---|
| S13-M0 | G-series 실환경 연동 + memory inventory | 안전 supervisor 및 계측/실제 dispatch 계약 |
| S13-M1 | Scratch lifetime/allocator | 검증된 안전 VRAM budget |
| S13-M2 | Expert capacity/placement | quant별 held-out profile 및 cache 정책 |
| S13-M3 | KV/host RAM/page cache/staging | quant별 KV/host 배치 |
| S13-MV | Vision reader/CPU/RAM/API | 실제 이미지 인식 및 동시 처리 |
| S13-M4 | 통합 및 종료 | 공통 패치와 XXS/S recipe, report |

M0/MV/M4는 기존 M1–M3를 보완하는 단계다. M1–M3는 의존성을 따라 진행하되 M2 offline 분석과 M3 source audit는 GPU 실행 없이 병행 가능하다. M3가 VRAM/host budget을 바꾸면 M2의 offline 계획을 갱신한다. 공통 구현 한 번, 실제 quant/shape guard와 모델별 검증 분리. 실험 ID는 stage/quant/candidate/run별 고유하게 기록한다.

### M0 — Integration & Memory Audit

1. P520에서 최신 HEAD, boot ID, GPU/CPU/ports/containers, free VRAM/RAM/disk, cap/clock/ECC/journal, model/draft/engine/config hash 및 argv/env 검증. 이미 확보된 원본 해시/원시 증거는 재사용하되 변경 또는 누락만 재검증. 원시 로그 399개의 위치 및 checksum manifest 확인; 두 P520 복사본은 off-host backup 아님.
2. `bench/g_v100_contract.py`의 plan/prepare/run/summarize와 stage runner/supervisor 연결. 기존 offline tests 18/18 결과는 역사적 보존; 변경된 테스트만 포함한 관련 suite 재실행. 요청 harness 자체는 lifecycle/watchdog가 아니다. 생성·종료·실패 시 cleanup·신호 처리·telemetry 누락 fail-closed를 CPU/mock으로 검증한 뒤 승인된 실험만 실행.
3. v2 manifest 기준 실제 server Python/frontend/tokenizer로 G1/G2/G3/G4 각각 A/B payload calibration, chat-template 포함 정확한 token ID/hash, 8 slack 및 no-fit/rejection 검증. G2–G4는 prepare만; 장문 inference 금지. G1 실제 dual smoke는 각 quant 필요 범위 1회, marker 및 DFlash2/health/overlap 검증. 짧은 marker가 overlap 조건을 충족하지 못하면 실패를 보존하고 원인 확인; 임의 contract 완화 금지.
4. 시작부터 종료까지 GPU cap/clock/power avg+peak/temp/VRAM/Xid/ECC, host MemAvailable/RSS/PSS/smaps private/shared/pinned, faults, storage read/PSI/swap, engine counters 수집. 기존 안전 임계값을 source/runner/receipts에서 확인하고 시작 전에 기록. 누락/위반 시 owned 실험 정지, no blind retry. transient power와 configured cap 구분.
5. Memory inventory: dense, expert cache, KV resident/host KV, draft, prefill/decode/verify scratch, attention/cuBLAS workspace, graph, staging, allocator overhead, CPU expert buffers, private/pinned/file-backed RAM. Ready/prefill/decode/verify/cleanup 및 실제 allocation/free/peak/late allocation, stream/event lifetime별 분류. 가능한 경우 actual shape bounded fixtures 사용. 준비 상태 성공은 256K 안정성 증명 아님.

6. 실제 GGUF trained context=262144, engine `--vision`, API `/health` max_context=262144/images=true, M-RoPE, CPU reader/mmproj hash/threads/cpuset 및 실제 image_url smoke를 확인한다. Phase 1의 .67 공통 frontend는 이 기능의 증거가 아니므로 pinned .73 또는 검증된 호환 frontend를 격리 이미지에서 검증한다. G1은 fresh process로 별도 실행, 이미지 smoke는 비채점. 부족하면 BLOCKED; 128K/vision-off 우회 금지.

M0 완료 조건: exact calibration, 실제 G1 또는 명시 BLOCKED, 안전 supervisor 검증 및 quant별 inventory, 256K dual-ready 및 실제 이미지 smoke, isolated ownership/cleanup proof. 실패 또는 안전 계측 누락 시 관련 GPU 개발 차단. M0 G1은 성능 ranking에 사용하지 않는다.

### M1 — VRAM Scratch & Allocator

- 소스: pinned [expert_cache.cpp](https://github.com/Niko1221/Strata/blob/781d7d55abe30e99eb9394a8601f68536cf99f6c/engine/src/core/expert_cache.cpp), [expert_cache.hpp](https://github.com/Niko1221/Strata/blob/781d7d55abe30e99eb9394a8601f68536cf99f6c/engine/include/strata/core/expert_cache.hpp), [generate.cpp](https://github.com/Niko1221/Strata/blob/781d7d55abe30e99eb9394a8601f68536cf99f6c/engine/src/program/generate.cpp), prefill/prefill.cpp, core/verify.cpp. 실제 patched tree에서 open_sized/slot_stride, segmented cache, prefill borrow, auto reserve, KV grow, shared arena 사용 여부 확인. 이미 존재하는 기능 재구현 금지.
- M1-A allocation lifetime 및 overlap map; M1-B shared scratch arena (동시 사용하지 않는 buffer만, event/stream dependency 및 graph address 안정성 확인); M1-C existing borrow/reclaim 및 복구 비용; M1-D quant별 slot padding/alignment/guard (guard 제거 금지); M1-E graph/workspace 중복; M1-F 실제 peak/late allocation 기반 planner.
- 자체 P100 [K21 연구](https://github.com/loopwhile/nvidia-tesla-p100-x2-llm/blob/d14190f5103ed6cd2ab8140946a2e9d18f2856a4/docs/x2/K21_LONG_CONTEXT_PREFILL_RESEARCH.md) shared compute arena는 원리만 참고. 타 엔진 lifetime을 그대로 가정하지 않는다. 외부 patch license 확인, 미확인 코드 복제 금지.
- M1은 먼저 동일 expert capacity에서 bytes 절감/정합성/시간 비용을 검증하고 안전 reserve를 유지한 후 확보 bytes만 M2에 전달. S의 역사적 4607 slots/8.78 GiB에서 평균 약 1.95 MiB/slot, 256/512 MiB 절감 시 약 131/262 slots에 해당하는 예시; actual layer stride가 우선.
- Canary/guard, byte parity, graph replay, fallback shapes, allocation/free event 및 재사용 전 동기화 검증. 256K QSA indexer/RoPE/M-RoPE/draft/embedding workspace 포함. 실제 8192 chunk 이하의 bounded single-GPU fixtures부터 시작. QSA fixture 상한 등 AGENTS.md 준수. 절감량이 noise/overhead보다 작거나 안정성 회귀하면 폐기.

### M2 — Expert Capacity & Placement

- 256K + Vision 기준선에서 slot/hit을 다시 확인한다. Phase 1 128K 수치를 그대로 가정하지 않는다.
- 모델별 native-pack 실제 expert layout, stride, layer별 routing count/weight/routed mass, reuse distance, prefill/decode 차이, CPU format별 miss 비용, H2D 및 GPU wait를 분석. 기존 profile/adapter/slot 정책부터 확인. Phase 1 raw에서 expert-level trace의 충분성 확인; 없으면 별도 승인 범위의 최소 계측 또는 offline fixture로 확보. 추측한 trace를 실측으로 표기 금지.
- M2-A 기존 frequency profile 및 model-specific 재평가. M2-B offline frequency, layer/byte-aware, cost-aware placement 대조. 예시 priority = frequency × measured avoidable critical-path latency / aligned slot bytes. CPU 총 시간을 모두 avoidable로 가정하지 않는다. 유효 slot/byte budget, layer/format compatibility, residency constraints, transfer/eviction cost 고려. 동일 slots/bytes에서 정책 효과를 먼저 분리하고 M1 확보 budget 효과를 별도 비교.
- M2-C offline cache simulation: capacity curve, held-out hits/misses/weighted routed mass, miss cost, eviction/prefetch bytes, reuse. Profile 학습/검증 입력 분리(A/B 및 task 유형, prefill/decode, 긴 context 가능한 trace), 공식 G payload를 tuning에 사용하지 않는다. 모델 간 profile 재사용 금지. 데이터 부족은 BLOCKED 또는 탐색 한계로 기록.
- M2-D 기존 adaptive replacement/prefetch 정책과 borrow 복구 평가. In-flight buffer/slot ownership, no eviction before consumption, exact-byte copy, routing/verification invariance를 확인. Runtime verify scheduling 및 복잡한 replacement 개선은 Phase 4 D5/D7와 중복 개발하지 않는다.
- XXS hit 88% 초기, 92% 주요, 95% 도전; S 85% 초기, 90% 주요, 92–95% 도전 (탐색 목표, 합격선 아님). Short mean hit XXS 83.45%, S 75.55%; 목표 90%라면 기존 miss 약 39.6%/59.1% 감소, 95%라면 69.8%/79.6% 감소. miss 비용 균일 가정의 산술이지 실제 속도 예측 아님.
- 필요시 민감도 분석: throughput_new = throughput_old / (1 - f*r), f는 실제 critical-path miss 관련 시간 비중, r은 그 비용의 감소율. historical C2와 short hit의 혼용은 가설로만 표기. 실측 f 없음, speedup guarantee 금지. Slot/hit 상승만으로 채택하지 않는다.

### M3 — KV Resident, Host RAM, Page Cache & Staging

- 기존 KV INT8 resident 32768 기준. Short KV hit 99%대는 256K hit를 보장하지 않는다. Pinned full host-KV 및 indexer/RoPE/draft 증분을 실제 geometry로 검증. 예시 12 QSA layers × 1056 B/cell이면 128K→256K agent당 약 1.55 GiB, dual 3.09 GiB host KV 증가 (추정, 전체 RAM 아님). kv-grow와 resident streaming 조합은 지원/정합성 확인 전 활성화 금지. 실제 long-shape fixture에서 resident/host bytes, KV hit, PCIe, CPU 비용, numerical parity를 확인하고 변화의 필요성을 판단. 감소/증가/elastic 후보는 실제 budget/dispatch/safe fallback 근거가 있을 때만. 과거 S6 resident 24576 C2 실패 및 cache 4400 startup 실패, S8 40960 분석을 참고하며 무근거 재실행 금지. Context 축소, 품질 하향 금지.
- File-backed model pages의 두 프로세스 공유, private resident copies, pinned memory, CPU/host KV, page cache 및 physical read를 분리. smaps PSS/anonymous/shared, fincore residency, /proc/PID/io read_bytes, host block IO/major faults/MemAvailable/PSI/swap 계측. `STRATA_OOMD_ROOM=0` 유지; drop_caches 금지. Cache warm/cold 상태를 명시하고 일치하지 않으면 인과 비교 불가로 기록. 새로운 SSD spill/swap 의존성 금지.
- 기존 D2 mmap bounce ring / cold mode 5 보존. ring depth/size, batching, stream overlap, pin budget, CPU source access의 실측 병목을 확인한다. 중복 ring/allocator 구현 금지. pinned 증가로 usable page cache를 잠식하는 경우 비용을 함께 계산. shared arena는 실제 mmap/format/guard 및 라이선스 확인 후 검토, 별도의 대규모 복사·새 저장소 파일 생성은 범위/승인 확인.
- CPU expert buffers, H2D transfer volume/count/union, wait-excluded overlap, major faults와 verified output 비교. memory pressure 완화가 GPU 연산/critical path를 개선하는지 확인.

### MV — Vision Optimization

- Pinned upstream [setup.py](https://github.com/Niko1221/Strata/blob/781d7d55abe30e99eb9394a8601f68536cf99f6c/terminal/setup.py), [reader policy](https://github.com/Niko1221/Strata/blob/781d7d55abe30e99eb9394a8601f68536cf99f6c/terminal/strata_control/vision_reader.py), terminal/tools/vision/own, serve/server.py, engine/src/program/generate.cpp 감사. 24GB 미만 CPU reader 기본, GPU reader 약 1–1.4GB VRAM 비용(소스 주석). SM70 GPU reader 실측 미검증.
- 공식 matched mmproj: mmproj-Qwen3.8-Flash-Next-BF16.gguf, 907543008 bytes, SHA256 b1a82259702816a5330d7bd7607cd9676b11780e79ff7348c21103ff3ce49bd0. 기존 보존 자산 확인/검증, 없으면 다운로드 별도 승인. 동일 read-only 파일 공유 가능성과 private weights/workspaces 비용 실측.
- MV-A CPU strata-vision 빌드; MV-B AVX512BW/AVX2 actual dispatch, ISA guard와 embedding parity; MV-C threads/cpuset 및 CPU expert 경합; MV-D shared file-backed/duplicate private memory; MV-E persistent/on-demand lifetime; MV-F OpenAI image_url, embedding/token accounting, M-RoPE, graph reset 및 실제 DFlash2 호환성; MV-G A/B 동시 이미지; MV-H image A/text B 및 반대 방향 필요시. 작은 fixture부터. GPU vision은 CPU 병목 및 안전 VRAM 근거 후 별도 검토.
- 각 reader는 agent cpuset 내에서 실행. 외부 OCR/remote service, silent text-only fallback 금지. 이미지 경로 DFlash2 미지원 시 BLOCKED/호환성 연구로 기록, text G-series는 DFlash2/no fallback 유지. Text scoring 중 vision-off 금지. Reader lifecycle을 최종 recipe에 고정하고 supervisor에서 reader/mmproj/config hash 및 actual mode 기록.
- Phase 7 비채점 V1 객체/색상, V2 스크린샷 텍스트/코드, V3 복수 이미지, V4 dual concurrent images, V5 image/text 동시, V6 vision→text/session reset. 독립 정답 fixture와 실제 인식 결과 검증; HTTP 200/health만 PASS 아님. Phase 2는 필요한 smoke/parity만.

### M4 — Integration / Phase 2 closure

- S13-M4-XXS 및 S13-M4-S: 공통 엔진/패치 한 세트와 quant별 profile, capacity, KV/staging/vision reader recipe. 실패한 후보 배제, 독립 ON/OFF/guard/fallback 유지. 결합 후 resource interaction, parity, micro, viable final memory recipe G1 수행 (동일 계약 G1 재사용 가능). 신규 kernel이 scratch를 바꾸면 후속 phase에서 재검증.
- Final long-context G2/G3/G4는 Phase 6 선정 후보에서만. Phase 2에서는 long-shape Micro/Parity를 사용하고 실제 장문 진단이 불가피하면 목적/최소 범위/안전성을 명시하여 별도 승인 요청.
- Phase 2 report에 실제 측정/미측정, 후보별 CANDIDATE/PASS/REJECT/BLOCKED/SKIPPED, source/patch/binary/model hashes, actual dispatch, byte budget, measured bottlenecks, A/B separate, raw/checksum paths, rollback preservation을 기록. G1/ready 성공을 256K 안정성 또는 semantic quality로 선언하지 않는다.
- 최종 후보의 메모리 배치와 Phase 3의 actual prefill bottleneck을 명시하고 종료. Phase 4 D6/D7 우선순위는 측정 근거로 전달하되 해당 커널은 이 Phase에서 개발하지 않는다.

## 4. 공통 실험 및 채택 계약

Source audit → 실제 critical path → baseline fixture → reversible patch → incremental build → Parity → bounded Micro → 필요시 G1 → 선택/폐기. 실제 shape와 dispatch/ISA 확인 (SM70 FP16 Tensor Core, DP4A, W-2135 AVX512BW; SM75+ INT8 TC/VNNI 등 금지), numerical tolerances 사전 정의. 같은 input/route/cache/clock/build/shape로 matched ON/OFF; timing noise 근처만 추가 반복. 목표가 상충하면 trade-off를 양 모델별로 보존하고 실제 효과 없이 복잡도만 증가하는 patch는 채택 금지.

| Gate | 입력 | 출력 | Phase 2 실행 |
|---|---:|---:|---|
| Micro | 실제 shape, bounded | — | 필요 범위 |
| Parity | fixed fixture | — | 변경 범위 |
| G1 | 1024 | 1–256 | viable recipe dual 1회, 기능만 |
| G2 | 32768 | 4096 | prepare only |
| G3 | 65536 | 4096 | prepare only |
| G4 | 126968 (nominal 126976) | 4096 | prepare only |

V2는 262144 context + Vision enabled, text-only G1–G4 토큰·반복은 v1 동일. v1 준비 payload/summary의 v2 승계 금지. G4 목표 TTFT는 기존 입력에 적용.

Phase 7 별도 비채점 L1 capacity/boundary (262144, slack 8, output budget 4096이면 post-template+image input 최대 258040; overflow 거절/no fit), L2 near-limit recall, L3 dual 256K stability 및 실제 도달 위치, L4 장문 text+image 혼합 및 image token accounting. 최종 후보에서 승인된 최소 실행, G5/공식 반복 추가 없음. Ready/G4만으로 256K pass 금지.

공식 Phase 6는 모델별 G1 1회 + G2/G3/G4 각 3회, 총 20 dual batches (동일 final G1 승계 가능). G2–G4는 실제 출력 4096, 조기 EOS 무효, no forced EOS/no retries. Phase 2에서 전체 C2, Phase 0/1, 공식 G-series 반복 금지.

채택: numerical/byte parity, route/verification, 실제 hit 또는 비용 개선, CPU wait/H2D/storage/VRAM/RAM 및 safety 비용 종합 개선. 기존 safety guard 유지, no regression 또는 명확히 입증된 quant별 trade-off. 후보의 성능을 G1 marker TPS로 순위화하지 않는다. Full-context 성능/안정성/품질/운영 승격은 Phase 6/7 및 별도 승인. 기존 문서/보고서/benchmark receipts 수정·덮어쓰기 금지. Raw는 P520 gitignored 경로, tracked compact evidence/checksums, git diff --check, 관련 테스트, staged review, authorized commit/push, origin/main HEAD 확인.

## 5. 시작 및 종료 지시

사용자가 Phase 2 실험을 승인하면 P520에서 repo 최신 HEAD 확인 후 Codex 또는 AGY를 실행하여 AGENTS.md와 이 문서를 읽고 M0부터 진행한다. 운영이 사용 중이거나 preflight가 실패하면 임의 중단/재시도하지 말고 BLOCKED 기록. Phase 2 내 필요한 진단만 수행하며 추가 승인 범위를 지킨다. 종료 시 owned containers 정리, boot/clock/cap/ECC/journal, 기존 production/rollback 및 tunnel 상태 보존 확인. `docs/STAGE13_PHASE2_REPORT.md`와 progress에 결과를 반영하고 Phase 3 자동 진입 금지.
