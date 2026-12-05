# Stage 13 — Volta Native Kernel Optimization (IQ3_XXS + IQ3_S)

**Dual Tesla V100 SXM2 16GB · Qwen3.8-Flash-Next GSQ-RCO · Dual Independent 256K Vision-enabled Agents**

- 작성일: 2026-12-05 KST
- 상태: **Phase 0·1 완료 (2026-12-05 KST)**. 공통 개발 기반은 **0.1.73 + U1 D1/D2/D3**로 선정했다. [Phase 0 결과](../artifacts/stage13-results-20261205/summary.md), [Phase 1 보고서](STAGE13_PHASE1_REPORT.md), [진행 기록](STAGE13_PROGRESS.md). Phase 2 이후 호스트 실행과 운영 승격은 별도 승인.
- 2026-12-05 작업 환경 개편: P520 단독 개발, 공통 [G-series benchmark](BENCHMARK_PROTOCOL.md)를 Phase 2 이후 적용. Phase 0/1 실측 및 선정 엔진 불변.
- 2026-12-05 요구사항 개정: 연구/최종 서빙은 각각 262144 context, INT8, 이미지 입력 필수. G1–G4 입력·출력·횟수 및 G4 목표 유지. 기존 운영 S12-C1T 128K는 별도 승격 전 불변.
- 운영 기준선: S12-C1T (IQ3_XXS), 변경 없음.
- 2026-12-06 사용자 목표 개정: 두 quant 각각 dual-agent G4 TG≥50 tok/s per agent. PP/TTFT/256K/Vision 및 벤치마크 계약은 불변.
- 개발 목표: IQ3_XXS와 IQ3_S **두 모델 각각** Prefill 1500+ / Decode 50+ tok/s per GPU. 목표는 실측 예측이나 보장값이 아니다.
- 핵심: 공통 SM70 커널을 한 번 개발하고, 모델별 메모리/dispatch/recipe만 분리한다. Microbenchmark-first; 전체 길이 검증은 최종 선정 구성에 집중한다.

## 1. 목적과 성공 기준

기존 Stage 2–12에서 확보한 Volta/CPU 최적화를 보존하고, 실제 병목을 해결하는 SM70 native CUDA kernel, 전문가 연산, 메모리 배치 및 스케줄링을 개발한다. 외부 P100 연구와 자체 P100 K16/K19/K20/K21 성공·실패 사례를 활용한다. RTX 5060 Ti급 prefill 및 RTX 3080 Ti 이상 decode는 참고 개발 목표이며, GPU별 모델/컨텍스트/CPU/전력/가속 방식이 달라 직접 성능 등가를 주장하지 않는다.

| 트랙 | 모델 | A/B 각각 1차 목표 PP/TG | 2차 목표 | 최종 목표 | 추가/도전 목표 |
|---|---|---:|---:|---:|---:|
| XXS | IQ3_XXS | 1200/40 | 1350/45 | **1500/50** | 1800/65, 2000/70 |
| S | IQ3_S | 1200/40 | 1350/45 | **1500/50** | 1800/65, 2000/70 |

단위 tok/s. 1차/2차 TG 40/45는 중간 탐색 목표이며 최종 TG 50 이상만 필수다. 추가/도전 목표는 선택적이며 최종 합격 조건이 아니다. 두 GPU를 합쳐 하나의 모델을 실행하는 성적이 아니라, 동일 quant의 두 독립 에이전트가 동시에 실행되는 각 모델별 캠페인에서 A/B 각각 목표를 달성해야 한다. 변경하지 않은 G4 입력에서 TTFT 목표는 각각 85초 이하(1차 107초, 2차 95초, 추가 71초, 도전 64초). 최종 평가에서 두 모델 모두 최대 성능을 확보하고 품질·속도·안정성·자원 비용을 비교한다. 목표 미달이라도 실측 개선은 부분 성과로 보존하며 목표를 임의로 낮추지 않는다.

IQ3_S는 현재 훨씬 낮은 기준선과 큰 전문가/host cache 비용 때문에 더 어려운 트랙이다. RAM 증설이나 context 축소로 목표를 우회하지 않는다. 용량/안전상 불가능한 구성은 BLOCKED로 기록하고 가능한 공통 개발은 계속한다. 혼합 A=XXS/B=S, 4개 모델 동시 로딩, layer split/TP 연구는 범위 밖이다. 두 모델 캠페인은 순차적으로 실행한다.

## 2. 동결 기준선 (기존 실측 재사용)

| Quant | Recipe / 엔진 | 입력 예산 | Prefill A/B | Decode A/B | TTFT A/B(s) | 측정 |
|---|---|---|---:|---:|---:|---|
| IQ3_XXS | S12-C1T / 0.1.67 | 32K | 954.7/960.9 | 41.8/47.6 | 30.15/29.96 | warm 1회 |
| IQ3_XXS | S12-C1T / 0.1.67 | 64K | 1028.2/1039.3 | 47.5/46.6 | 59.90/59.27 | warm 1회 |
| IQ3_XXS | S12-C1T / 0.1.67 | 128K | 1039.4/1046.8 | 41.3/45.2 | 122.40/121.54 | 3회 중앙값 |
| IQ3_S | S11-D4 / 0.1.59 | 128K | 893.8/898.0 | 23.3/23.4 | 142.30/141.69 | 3회 중앙값 |
| IQ3_S | S6-0 / fork 0.1.45.3 + MTP | 128K | 908.2/923.1 | 22.3/21.2 | 140.09/137.84 | 역사적 3회 중앙값 |

S11-D4 wall median 276.70s; S12-C1T wall median 165.99s. S11-D4 batch-1 cold prefill 462.1/463.0, warm batch-2/3 약 894–911 tok/s. 기존 S12 32K/64K 실제 입력 약 28663/61431, 128K 약 126967. IQ3_S의 동일 S12 레시피 32K/64K 기준선은 미확인으로 표시한다. 서로 다른 engine, patches, route/defaults, clock(특히 S6), page-cache, draft/output 조건의 역사적 비교는 인과적 커널 개선율이 아니다.

| Quant | 역사적 A/B 중앙값의 평균 PP/TG | 1500/50에 필요한 평균 처리량 증가 | 느린 Agent A 기준 필요 증가 |
|---|---:|---:|---:|
| XXS (S12-C1T) | 1043.1/43.25 | +43.8%/+15.6% | +44.3%/+21.1% |
| S (S11-D4) | 895.9/23.35 | +67.4%/+114.1% | +67.8%/+114.6% |

XXS A는 24.21→20.00 ms/token, S A는 42.92→20.00 ms/token 단축이 필요하다. 커널별 속도 배율의 단순 합산 금지.

### 2.1 현재 운영 이미지와 자산

- Release: s12-c1t-20261125T230758; image strata-v100:stage12-0.1.67-c1.
- Source 0.1.67: d46f5f268f8ed797e83a5c63a69bffbd7a581cf6.
- Image SHA256: 33b61b0432e81c44a6d212ca38be46b4191a989a65c4a0141e2cbc9b116f10ec.
- Engine SHA256: c01770d00bd49985f008e39d722b996f0ad476545c8bd50bb96ad8a66ed52dda.
- 기존 [stage12-d1.patch](../docker/patches/stage12-d1.patch) (PathC7), [stage12-d2.patch](../docker/patches/stage12-d2.patch) (MmapBounceRing), [stage12-d3.patch](../docker/patches/stage12-d3.patch) (HC_V100) 및 운영 원본 불변.
- XXS: /srv/models/strata-iq3xxs; S: /srv/models/strata-iq3s (Stage 11의 복원 경로, 현존 여부는 현장 확인). 모델별 기존 GGUF, native pack, tokenizer, expert profile 및 draft 호환성을 해시로 검증한다. 없으면 기존 보존 자산의 검증된 복원 경로를 조사하고 별도 승인 없이 다운로드/삭제하지 않는다.
- Stock DFlash2 selector pack qwen3.8-flash-next-dflash2.q4_0-selq4.pack, SHA256 4a42b98220ea7880664002c8edda1563aecbae754b762a2e2f31b2b91ee93ecd. 기존 canonical mount /srv/models/strata-data/dflash2 보호.

### 2.2 메모리 병목의 근거

S12-C1T peak VRAM 15611 MiB (명목 여유 773 MiB); expert hit 약 86–89%. S11-D4 IQ3_S: 4607 cache slots (8.78 GiB), hit A 75.1–77.0% / B 78.8–79.4%; shard 1 51.05 GiB 중 warm OS page-cache 47.52–47.83 GiB, warm OS reads 2.4–3.9 GB/request, cold 63.1/69.9 GB reads, swap-in 0. GGUF 총 파일 크기는 Stage 11 기록상 S 약 77.9 GiB, XXS 약 70.6 GiB이며 파일 크기를 그대로 물리 RAM 요구량으로 간주하지 않는다. 두 독립 프로세스의 공유 file-backed pages와 private/pinned allocation을 구분한다.

12월 1일 XXS 2-GPU layer split(32K 1394.8/81.8, 64K 1587.1/82.9, 128K 1698.5/85.5 PP/TG; hit 99.0/98.9/98.7%)은 참고 자료로만 사용한다. GPU/CPU 자원도 달라 캐시 효과만의 증거가 아니다. 신규 split 테스트는 하지 않는다.

기존 Stage 11/12 공식 결과를 다시 실행하지 않는다. 신규 후보와의 공정 비교를 위한 짧은 ON/OFF 대조군 및 필요한 진단만 별도 Stage 13 ID로 기록한다.

## 3. 소스 감사 및 참고 자산

2026-12-05 확인 ref (실행 시작 시 exact SHA, license, content hash 재확인 후 고정):

| 저장소 | 기준 | 역할 |
|---|---|---|
| [V100 project](https://github.com/loopwhile/v100-x2-strata-qwen3.8-flash-next) | 2ca1d8e67e064ab1bb4e7bb57d856fa4d30df94a | 운영 및 과거 최적화 |
| [자체 P100 x2](https://github.com/loopwhile/nvidia-tesla-p100-x2-llm) | d14190f5103ed6cd2ab8140946a2e9d18f2856a4 | K16/K19/K20/K21 |
| [P100 Special Kernels](https://github.com/zzzprojectpage/P100-Strata-Special-Kernels) | 4b921cac67a7cc0e883516bde07c5db7e1838c70 | Pascal native 최적화 원리 |
| [Strata-V100](https://github.com/jmnargi/Strata-V100) | 12d710983b0452bc9f5347dff30940582b31821a | SM70 포트 |
| [Strata upstream](https://github.com/Niko1221/Strata/tree/v0.2.25) | 781d7d55abe30e99eb9394a8601f68536cf99f6c | Qwen 0.1.73 후보 |

최신 앱 v0.2.27의 Qwen 엔진은 0.1.73 (v0.2.25 배포); Qwen4 0.1.74와 혼동 금지. 최신 tag/main 전체 diff는 현장 pinned checkout에서 감사하고 변경 버전은 별도 등록. mutable main 빌드 금지.

| 자체 P100 자산 | 참조 기술 | Stage 13 |
|---|---|---|
| K16-03 | IQ dequant-MoE GEMM | P2/P3 |
| K19-10 | Native Q8 FlashAttention | P5/D3 |
| K19-12 | CUDA graph/invalid pointer guard | D7 |
| K19-13/14 | Q2_0 vectorized dequant/MMVQ | P2/D2 |
| K19-15/17 | IQ2/IQ3 LUT, activation cache, MMVQ | P2/D1/D3 |
| K20-B2-1/2 | FP16 attention / adaptive split-K | P5/P1 |
| K20-B2-3/4 | long-context flash decoding / shared-KV drafter | D3/D4 |
| K21-B/D | expert/KV/RAM 배치 | M1–M3 |
| K21-C/E | fused attention / expert GEMM 계획 | P3/P5 |

K20 실측 사례: Gemma 128K PP +29.55%, Inkling 64K TG +22.74%, Gyro 32K PP +21.26% / TG +22.73%. 타 모델/엔진 및 가속 수락률 차이로 V100에 같은 개선율을 전가하지 않는다. K21은 메모리 조사와 개발 계획 참고이며 전체 성능 검증 전인 결과는 실측 성과로 표시하지 않는다.

실패 사례도 승계: K20-B Inkling 엔진 전환 G2 PP -83.08%; K19 Qwen IQ2/IQ3 FP16 MMVQ 단문 회귀(verify shape별 dispatch 필요); K20-B2 FP16 PV parity 실패(FP32 안정 누산 보존); K20-C MoE HGEMM 미발동(실제 포맷/geometry 확인); K20-A 단문 회귀 및 품질 2/5(수치 parity와 semantic quality 분리). 외부 P100 patch의 명시적 license 미확인: 허가되지 않은 코드 복제/재배포 금지. 허용된 코드는 SHA/라이선스/출처 기록 후 선별, 불명확한 기술은 공개 최적화 원리에 기반한 독립 구현만 검토. Pascal XMAD/HFMA2 또는 Qwen4/Inkling/TQ 전용 커널, expert profile, OS tuning을 그대로 적용하지 않는다.

## 4. 하드웨어/운영 불변 계약

| 항목 | 조건 |
|---|---|
| Host | P520, Xeon W-2135 6C/12T, RAM 64GB, V100 SXM2 16GB ×2 |
| GPU/CPU | GPU0/A cpuset 0-2,6-8; GPU1/B cpuset 3-5,9-11 |
| GPU 정책 | 각각 150 W configured cap, SM clock 135–1245 MHz |
| CUDA | 기존 검증된 CUDA 12.x (Stage 12 12.9.1), sm_70 |
| 모델 | XXS 또는 S 동일 quant pair, 각각 262144 context / INT8 KV / Vision enabled |
| Prefill | 명시적으로 최대 8192 (bare auto 금지) |
| Drafter | 기존 DFlash2, fallback none, 초기 spec 8/conf 0.7 |
| Benchmark | prompt-cache 0, V100-DUAL-GATES-v2 (Phase 2 이후), 동일 모델별 파일/설정/입력 |

초기 XXS 설정 (S에도 호환 및 용량 확인 후 출발점으로 사용; 동일 설정 강제 금지):

```text
--max-context 262144 --kv int8 --kv-resident 32768 --vision
--prefill auto:8192 --draft dflash2 --spec 8 --draft-conf 0.7
--draft-fallback none --prompt-cache 0 --expert-cache auto --mmap-experts
```

```text
STRATA_OOMD_ROOM=0
STRATA_AVX512BW_IQ=22
STRATA_IQ_MT_MIN=1
STRATA_IQ_GATHER=1
STRATA_IQ256_GATHER=1
STRATA_Q2_BITPLANE=1
STRATA_MMAP_ADAPT_ASYNC=1
STRATA_COLD_OVERLAP=5
STRATA_HC_V100=1
STRATA_SELECT_SIMT=1
STRATA_ATTN_DAILY=1
STRATA_GR_UP75=1
STRATA_FUSE_WAIT=2
STRATA_ROUTE_TAIL_SKIP=7
```

위 14개 override는 XXS 운영 계약. S에는 소스/실제 dispatch/품질 검증을 통과한 항목만 적용하며 S11-D4의 유효 route/default를 먼저 확인한다. S의 tail skip=7을 검증 없이 활성화하지 않는다. 모델별 같은 route 조건의 ON/OFF 대조 및 exact route=0 참조로 신규 수치/라우팅 오차를 분리하고, 추가 expert 생략으로 성능 목표 달성 금지. XXS 운영 품질 및 S 기준 품질 각각 보존. KV resident/cache/scratch/spec/conf 변경은 독립 ID로 관리한다.

### 4.1 보호 및 안전

- GPU power/clock/host/BIOS/팬/SSH tunnel/sysctl 변경, RAM 증설, Main KV 정밀도 하향, quant 변경, context 자동 축소, SSD expert spill 또는 새 swap 의존, CUDA 13, SM75+ 명령 가드 우회, W-2135 미지원 AVX512VNNI/VBMI/VPOPCNTDQ 사용 금지.
- Stage 10 16384 chunk, Stage 12 대형 QSA parity에서 실제 PSU trip. 8192도 새 커널의 순간 전력이 안전함을 보장하지 않는다. single GPU의 작은 shape와 제한 반복부터 단계 상승; 상시 무제한 부하 금지. 기존 qsa_prompt_attn_parity 8192 512 2 안전 범위 참고, bare test 금지. 모든 새 microbench의 크기/반복/실행 동시성 명시. 새 전력 피크/열/clock 변동 기록, configured cap과 순간 센서 peak 구분.
- OOM/Xid/uncorrected ECC 증가/NaN/garble/SIGILL/PSU trip/열 이상/안전 계측 누락/메모리 가드 위반 시 해당 실행 즉시 중단 및 보존; 동일 위험 설정의 자동 retry 금지.
- 기존 p520-llm-a/b, P520 8080/8081, ThinkPad 18080/18081, OpenCode stable IDs, strata-tunnel.service, 모델 및 rollback 이미지 모두 불변. 현장 preflight 및 사용자 승인 전 active serving 중단 금지. P520의 프로젝트 checkout에서 직접 개발/실행; ThinkPad는 SSH/API 클라이언트만. 실험 전용 포트/컨테이너/이미지로 격리, historical ID 재사용 금지.
- 두 quant를 순차 실행하고 기존 후보 종료·VRAM/RAM 상태 확인 후 전환; 불필요한 double mapping/warm cache 혼입 금지. page cache 강제 drop/evict 금지, cold/warm 구분 및 실제 I/O 기록.

## 5. Phase 0 — 통합 Source Audit / Build Framework (CLOSED)

**S13-A0**: 5개 저장소의 실제 함수/dispatch/quant/shape/ISA/patch 중복을 감사한다. ALREADY-PRESENT / PORTABLE / REIMPLEMENT / MODEL-SPECIFIC / UNSUPPORTED / BLOCKED로 분류. prefill/gemm.cu, prefill.cpp, moe_fused_iq.cu, dequant, iq kernels, verify_kernels.cu, dflash2.cu, qsa_pattn.cu/qsa_prompt_attn.cu, fused_gr.cu, native_dense.cpp, cpu/iq_avx2* 등 실제 pinned 파일 경로 확인.

**S13-A1**: 공통 증분 개발 빌드 (별도 worktree/build dir; 운영 binary 변경 금지), 최종 선정 결과만 clean reproducible Docker build. CUDA flags:

```text
-DSTRATA_ENABLE_CUDA=ON
-DSTRATA_EXPERIMENTAL_SM60=ON
-DCMAKE_CUDA_ARCHITECTURES=70
```

sm_70 cubin/SASS, CPUID 및 runtime dispatch, parity/oracle, register spill, scratch/VRAM 검증. Volta는 FP16 Tensor Core와 DP4A 지원, INT8 Tensor Core 없음. 기존 Stage 12 accuracy/ISA fixes 유지. 기존 test targets를 찾아 안전한 인자와 fixture 사용, skip을 pass로 간주하지 않는다.

공통 커널은 ON/OFF 가능한 독립 패치, quant/shape에 따라 기존 fallback 유지. 동일 소스 코드/컴파일 결과를 양쪽에 재사용하고 모델별 실행 설정만 분리. 특정 quant 전용 개발은 실제 미지원/병목이 확인된 경우에만 수행한다.

## 6. Phase 1 — 병목 분석 / 개발 엔진 선택 (CLOSED)

**S13-P0-XXS / S13-P0-S**: 기존 프로파일과 raw evidence 우선. S12-P0 stock/cold prefill Gate/Up GEMM 36.4%, Dequant 26.8%, QSA Attention 6.6%, Select 4.4%, GDN 4.1%, Copy Wait 2.9%, 나머지 18.8%; 현재 warm 운영의 순수 GPU 시간으로 간주 금지. S11-D4/S6 자료도 S 현재 최적화의 기준이 아님. 짧은 실제 엔진 프로파일로 각 모델별 quant/shape 호출 수와 시간을 갱신하고, 장문 critical path에만 필요한 경우 진단용 128K 최대 1회/quant. 프로파일 결과는 공식 속도 점수 제외.

필수: dequant/GEMM/Attention/Select/GDN/H2D 및 overlap, draft/verify ms/window, accepted tokens/window, CPU expert/GPU waitCPU/adapt join, cache hit/miss, KV hit, launch/sync, page fault/read, VRAM/RAM, power/clock. 겹치는 CPU/GPU wait를 합산하지 않는다.

**S13-U1**: upstream 0.1.73에 기존 d1/d2/d3 및 14개 override의 실제 동등 경로 조사. 공통 빌드 후 각 모델 short A/B, dispatch/quality/capacity 검증. **S13-U2**: Stage 12의 fork 49c6cc6 이후 신규 SM70 경로만 선별. 이미 존재/불필요 시 SKIPPED. 0.1.67 또는 0.1.73의 공통 개발 기반을 선택하고 고정한다. 특정 모델이 신규 버전에서 회귀하면 기존 기반을 우선하고 불가피한 분기와 근거 기록; 최신 버전 강제 금지.

## 7. Phase 2 — Memory & Expert Cache (quant별 독립)

세부 실행 계약: [STAGE13_PHASE2_PLAN.md](STAGE13_PHASE2_PLAN.md). M0(256K/Vision 연동 및 메모리 계측) → M1/M2/M3 → MV(Vision) → M4(모델별 통합 및 종료). 본 세부 계획 등록은 호스트 실험 또는 운영 변경 승인이 아니다.

K21 방식: 메모리 배치를 먼저 확정하고 커널 개발로 이동. 공통 allocator/staging 개선은 한 번 구현.

| ID | 작업 | 측정/판정 |
|---|---|---|
| S13-M1 | Dense/Expert/KV/DFlash2 및 prefill/decode scratch, allocation lifetime, 중복 버퍼 조사·재사용 | 모델별 ready/peak VRAM, cache slots, actual free, scratch burst; parity |
| S13-M2 | 레이어별 전문가 배치, 교체, profile, prefetch | 모델별 routed mass/hit/miss, CPU work, transfer, slots; 독립 데이터로 profile 검증 |
| S13-M3 | KV resident, mmap/pinned staging, shared page cache/private RAM 비용 균형 | INT8/256K 유지, KV hit/CPU cost, major fault, RSS/PSS/MemAvailable/PSI/swap/I/O |

XXS hit 92% 1차/95% 도전 목표. S는 역사적 75–79%에서 실제 신규 기준선을 갱신하고 가능한 최대 hit를 확보한다(92%/95%는 탐색 목표일 뿐 합격 조건 아님). 773 MiB 여유를 전부 cache로 전환하지 않는다. S의 더 큰 shard로 인해 ready 성공만으로 실제 dual 256K 안정성을 판정하지 않는다. S6-6의 resident 24576 C2 실패 및 cache 4400 startup VRAM 실패는 동일 설정 무근거 재시도 금지. 양쪽 모델별 tensor/pack/cache footprint 확인, 독립 dual-ready/short smoke와 guard 검증. 모델별 최적 배치를 고정하되 후속 커널 scratch가 바뀌면 재확인한다. 실패 시 이전 안전 배치 또는 BLOCKED; 256K 자동 축소 금지.

## 8. Phase 3 — Volta Prefill Native Kernels (공통 개발)

IQ3_XXS의 실제 48-layer GSQ-RCO Gate/Up 분포: IQ2_XXS 9, IQ2_XS 10, IQ2_S 10, IQ3_XXS 6, IQ3_S 13. Down: IQ4_NL 18, Q2_0 30. 따라서 이름이 IQ3_XXS인 포맷만 개선하면 직접 해당하는 Gate/Up은 12.5%뿐이다. **IQ3_S 모델의 전체 tensor type/geometry/stride/format/shape/call count는 기존 pack/GGUF에서 별도 추출**하고 XXS 분포를 복제하지 않는다. 두 모델의 union of actual formats를 공통 커널 설계 입력으로 사용한다.

| ID | 구현 방향 | 검증 |
|---|---|---|
| S13-P1 | Adaptive DMA-free FP16 Tensor Core GEMM, shape별 Split-K, grouped experts, workspace-free cuBLAS, FP32 reduction, 불필요한 memset/wait 제거 | 기존 i8h_volta/WMMA보다 유리한 실제 shape만; DMA 직렬화 증거 필요 |
| S13-P2 | Multi-quant vectorized dequant, LUT/shared memory, coalescing, FP16 conversion/register pressure | Q2_0 및 양쪽 모델의 시간 비중 큰 포맷 우선 |
| S13-P3 | Tile-level fused dequant-GEMM, 중간 buffer traffic 제거 | 실제 SM70 fallback 포맷/shape; FP32 accumulator, oracle parity |
| S13-P4 | Expert staging double buffer, async H2D/compute overlap | 기존 MmapBounceRing/COLD_OVERLAP=5 중복 제거 |
| S13-P5 | Volta QSA Attention/Select, tiled QK, online softmax, shared-KV, score buffer 최소화 | 장문 KV를 합성/사전 구성한 bounded microbench; QSA geometry와 routing parity |
| S13-P6 | GDN/HC/GR fusion, shared memory/register 및 launch | 기존 HC_V100/GR_UP75 등 유지, 병목 확인 시만 |

Phase 1의 실측대로 M1/M2/M3, D6/D7, H2D/wait 개선을 우선하고, Prefill 커널 내에서는 P1/P2/P3 및 P4를 실제 critical path 및 안전/정확도에 근거해 선택한다. P5/P6는 조건부. P100의 1.3–2.1x GEMM 커널 개선 주석은 참고치이고 전체 prefill 배율 아님. S12 stock/cold profile에 Amdahl 가정 적용 시 GEMM/dequant를 각각 2x 개선하면 XXS 평균 약 1525 tok/s라는 이론값(다른 비중 불변, 중첩/전력 미모델링); 현재 모델별 P0 결과로 갱신하며 S에 같은 비율 적용 금지. 양쪽 모델의 실제 지원 shape로 parity/microbench; 유효 후보만 필요한 short dispatch 확인. 개별 패치별 128K 공식 실행 금지.

## 9. Phase 4 — Volta Decode Native Kernels (공통 개발)

| ID | 구현 방향 | 검증 |
|---|---|---|
| S13-D1 | Multi-quant Gate/Up, native DP4A, INT8 activation staging, LUT reuse, warp weights, multi-token GEMV/GEMM | 양쪽 tensor map, 실제 verify T=1..지원 max; FP16 MMVQ 회귀 shape fallback |
| S13-D2 | Q2_0/IQ4_NL 및 실제 S Down 포맷, vectorized load, activation/weight reuse | Q2_0 우선 근거는 XXS map; S는 별도 실제 호출 시간 기준 |
| S13-D3 | DFlash2 Verify, multi-token experts, quant/dequant reuse, fusion, CPU/GPU overlap, commit/sync | verify ms/window, accepted tokens/window, total ms/token, 실제 token/route 정합성 |
| S13-D4 | DFlash2 Q4_0 tiled GEMM, shared-KV flash decoding, memory prefetch | 동일 Qwen3.8 draft geometry; draft latency 비중 작으면 후순위 |
| S13-D5 | Runtime expert replacement/prefetch/placement | M2의 배치와 구분, 캐시 개선 중복 집계 금지 |
| S13-D6 | AVX512BW PathC7 비-VNNI, multi-token dot, gather/LUT, queue | W-2135 3 physical cores/agent, ISA guard 및 CPU wait 감소 |
| S13-D7 | scheduling, GPU waitCPU, reach wait, completion, launch/graph | 기존 adapt join 제거 유지; graph stale pointers/realloc/capture guards |
| S13-D8 | spec/conf 정책, 필요시 shape별 적응 | kernel 확정 후만, baseline 8/0.7, 후보 8/0.8, 6/0.8, 8/0.6 중 필요한 것만 |

Spec 8 초과는 실제 build max/verify coverage와 별도 검증 없이는 금지. Verify 생략 또는 추가 전문가 생략 금지. acceptance만 높이는 것이 아니라 전체 latency와 품질을 개선한다. P100 XMAD 대신 DP4A, FP16 Tensor Core의 정확도 및 효율을 shape별 검증한다. 양쪽에 공통으로 적용되는 커널을 한 번 개발하고 한 모델의 유효성만으로 다른 모델에 자동 활성화하지 않는다.

## 10. 공통 Microbenchmark-first 계약

1. 실제 호출 경로/입력 shape/weight/activation 및 quant map 확보.
2. 기존 커널 latency 측정 → 독립 patch/증분 빌드 → numerical parity/oracle.
3. 동일 GPU/shape에서 bounded CUDA event timing, 필요한 만큼 짧은 반복과 warmup; register/occupancy/HBM traffic/scratch/clock/power/dispatch 기록.
4. 신규 latency/critical path, 메모리 비용, parity가 유효한 후보만 short benchmark. 모델 간 공통 shape는 microbench 재사용, 서로 다른 format/shape만 추가. 실제 엔진 dispatch는 양쪽 검증.
5. CANDIDATE/NEUTRAL/REJECT/BLOCKED/SKIPPED 기록. 수치 실패나 회귀, 미발동, 중복은 전체 벤치마크 전에 제거.

커널 시간 20–50% 감소는 탐색 목표, 일률 합격선 아님. 작아도 critical path 전체에 의미 있는 개선은 보존하고 반복 비용보다 예상 효과가 작은 후보는 중단. 타이밍 noise 근처의 후보만 짧은 반복/ON-OFF 대조를 추가. 개별 후보별 G2–G4 또는 전 모델 전체 길이 반복 금지.

Phase 2 이후 short 기능 검증은 공통 G1: post-template 입력 1024, 출력 최대 256, dual 1회, 262144 context/INT8/Vision enabled, 동일 quant/DFlash2/route, prompt-cache 0. 장문 Attention/KV는 실제 길이 shape의 bounded microbench 또는 별도 승인된 최소 진단만. Phase 1의 8K 진단은 역사적 결과로 보존한다. G1은 성능 점수 아님. G2–G4는 최종 후보만.

## 11. Phase 5 — 통합 (모델별 recipe 분리)

- **S13-C1-XXS / C1-S**: P1–P6 유효 커널 통합, short/micro.
- **S13-C2-XXS / C2-S**: D1–D8 유효 커널 통합, short/micro.
- **S13-C3-XXS / C3-S**: M1–M3/MV 각 모델별 최적 배치와 Vision + C1/C2 결합. VRAM/scratch/expert slots, dispatch 충돌, RAM/CPU 경합 및 power/clock 검증. 필요시 짧은 ablation.
- C1/C2 개별 공식 장문 반복 없음. C3는 각 모델의 최종 통합 후보 G1 및 필요한 Micro/Parity로 선별. 동일 final build/recipe/workload/telemetry에서 G1 조건을 충족하면 F1의 G1으로 승계한다. G2–G4는 F1에서만 실행한다.
- 공통 패치가 한 모델에서만 이득이면 quant/shape guard로 분리. 두 개의 최종 recipe 및 하나의 공통 엔진을 우선 유지한다. 공통화가 손실을 유발하면 근거를 기록하고 성능을 우선한다.

## 12. Phase 6 — 최종 성능 검증

**S13-F1-XXS / S13-F1-S**: 각 quant별 최종 후보 1개만 [V100-DUAL-GATES-v2](BENCHMARK_PROTOCOL.md)로 검증한다. 같은 quant의 독립 dual agents, max context 262144, INT8, Vision enabled, prompt-cache 0, prefill 최대 8192, 실제 DFlash2/no fallback, fresh processes.

| Quant | G1 (1K / 최대 256) | G2 (32K / 4K) | G3 (64K / 4K) | G4 (124K / 4K) |
|---|---:|---:|---:|---:|
| XXS final | 1회 | 3회 | 3회 | 3회 |
| S final | 1회 | 3회 | 3회 | 3회 |

총 20개 유효 dual batch (각 quant G1 승계 가능). G2/G3 actual input 32768/65536; G4 nominal 126976, 실제 126968 (v1의 8-cell 여유를 포함한 고정 입력, v2에서도 증가시키지 않음). G2–G4 실제 output 4096 필수, early EOS/fit/invalid/partial은 비채점 보존, 자동 retry 금지. 원래 C2 workload와 길이/출력 계약이 다르므로 기존 실측은 역사적 참고값만 사용한다. 신규 공식 기준선 재실행을 자동으로 추가하지 않는다.

각 quant의 G2/G3/G4에서 A/B별 3회 유효 중앙값을 보고하고, 특히 G4에서 A/B 각각 PP≥1500/TG≥50/TTFT≤85s 평가. 실제 동시 decode 구간 및 합산 throughput을 계측하고 solo tail 성능과 구분한다. peak-only 성과를 목표 충족으로 취급하지 않는다.

필수 계측: PP/TG/TTFT/wall, overlap, actual input/output, acceptance/accepted per window, expert/KV hits/miss/slots, CPU/GPU wait, full-lifetime GPU temp/power avg/peak/clock, VRAM peak, RSS/PSS/shared pages/MemAvailable/major faults/OS reads/swap/PSI, ECC/Xid/OOM/NaN 및 안전 정책. Warm/Cold와 모델 전환 영향 구분.

## 13. Phase 7 — Quality & Stability / 모델 선택

**S13-F2-XXS / F2-S**: 기존 Stage 12 long-context anchor recall, coding exec, JSON schema, determinism/stop, tool calls, DFlash2 actual verify/fallback, expert routing, no garbled/NaN. 각 quant의 동등한 reference와 비교하고 신규 rounding/fusion은 고정 입력 logits, KL 및 필요한 perplexity 등 oracle 검증; tolerances를 결과 보기 전에 정의. XXS tail=7 품질 보존; S는 별도 검증된 route 품질 보존, exact route reference로 추가 회귀 분리. XXS와 S 간 품질 차이는 동일 prompt/seed/task/출력 예산에서 별도 평가(코딩/추론/long recall/tool/JSON), quant 이름만으로 S 우위 확정 금지. 품질 테스트 실패한 모델은 속도 PASS와 별개로 운영 미채택.

**S13-F3-XXS / F3-S**: 최종 후보만 dual long/multi-turn, restart/health, VRAM/RAM 누수, DFlash2, API compatibility, S12-C1T rollback 확인. 추가 필수 비채점 검증은 [Phase 2 계획](STAGE13_PHASE2_PLAN.md)의 V1–V6/L1–L4 (실제 이미지 입력/동시/혼합, 256K 경계/recall/dual stability). G5 추가 없음. 고정 8h soak 및 128K 10회 반복 삭제; 변경 위험/증거에 따라 최소 필요한 안정성 검증 선택, 장시간 부하 별도 승인. 하나의 모델 실패로 다른 모델의 유효 연구 성과 폐기 금지.

최종 보고서에 두 모델별 PP/TG/TTFT, 실제 동시 성능, 품질 점수, 메모리/안전/전성비와 유지보수 난도를 나란히 제시. 목표 미달/불가 원인 명시. 운영은 현행 XXS 그대로 유지하며 최종 사용자 승인 후에만 모델/recipe 승격. S 모델의 canonical Qwen-shaped name 및 API alias 유지 가능성을 검증하되 기존 IDs/포트 변경 금지.

## 14. 개발 매트릭스와 시간 예산

| Phase | ID | 기본 테스트 |
|---|---|---|
| 0 | A0/A1 | 소스/단위/Parity |
| 1 | P0-XXS/P0-S, U1/U2 | short profiling / 필요한 장문 진단 |
| 2 | M0/M1–M3/MV/M4 (공통 구현, XXS/S recipe) | 256K memory/vision/micro/parity/G1 |
| 3 | P1–P6 (공통) | Micro/Parity, 유효 후보 G1 |
| 4 | D1–D8 (공통) | Micro/Parity, 유효 후보 G1 |
| 5 | C1/C2/C3-XXS 및 -S | Micro/Parity/G1; 최종 후보 선별 |
| 6 | F1-XXS/F1-S | G1 1 + G2 3 + G3 3 + G4 3 per quant |
| 7 | F2/F3-XXS 및 -S | 최종 품질/안정성 |

ID는 개발 후보이지 모든 항목을 기계적으로 구현/실행하라는 명령이 아니다. 공통 patch ID에 quant/shape/variant 및 실행 ID를 별도 기록. 기존 Stage 2–12는 CLOSED; 신규 시험만 수행.

기존 50–90분은 구형 C2 및 10개 final batch 기준의 추정이므로 폐기한다. 신규 G-series 최종 검증은 quant별 10개, 두 모델 20개 dual batch (G1 승계 가능)이며 출력 4096 고정으로 종전보다 길 수 있다. 실측 전 정확한 소요시간은 미확인. 공통 Micro/Parity는 중복 실행하지 않고 G1과 필요한 진단으로 개발한다. 컴파일/로딩/품질 및 추가 검증은 별도 기록. 시간을 맞추기 위해 안전/정합성 검사를 생략하지 않는다.

## 15. 산출물 / 변경 관리

```text
docs/STAGE13_PLAN.md
docs/STAGE13_SOURCE_AUDIT.md
docs/STAGE13_KERNEL_REPORT.md
docs/STAGE13_PROGRESS.md
docs/STAGE13_FINAL_REVIEW.md
docker/patches/stage13-{m,p,d}*.patch
bench/stage13-candidates.json
bench/workloads/v100-gates-v2.json (공통 계약; v1 보존)
artifacts/stage13-results-YYYYMMDD/
  profiling/{xxs,s}/
  microbenchmarks/
  parity/
  short-benchmarks/{xxs,s}/
  quality/{xxs,s}/
  summary.md
results/raw/stage13-*/
```

patch별 source SHA/license, 함수, 실제 quant/shape, latency, parity, 실제 dispatch/SASS, register/scratch/VRAM/RAM, power/clock, 채택/폐기 이유. raw logs, config/argv/env, model/draft/engine/image hashes, fixture/prompt hashes와 telemetry를 보존, SHA256 backup 검증. 신규 스크립트 번호는 기존 마지막 번호 확인 후 할당. 공식 CSV/벤치마크 및 이전 패치는 불변; 최종 유효 Stage 13 결과만 quant별 새 ID로 추가. 운영 상태/recipe는 승격 전 변경하지 않는다. 공통 개발·측정 계약은 AGENTS.md와 BENCHMARK_PROTOCOL.md에 따른다.

## 16. 참고 자료

- [운영 계약](P520_SERVING.md), [Stage 12 최종 보고서](STAGE12_FINAL_REVIEW.md), [Stage 12 Source Audit](STAGE12_SOURCE_AUDIT.md), [Stage 11X Source Audit](STAGE11X_SOURCE_AUDIT.md), [Stage 11 IQ3_S 계획/종결](STAGE11_PLAN.md), [Stage 6 IQ3_S 보고서](STAGE6_FINAL_REPORT.md), [통합 성적표](CONSOLIDATED_BENCHMARKS.md).
- [S11-D4 결과](../artifacts/stage11-results-20261119/summary.md), [S12 12월 1일 길이별 결과](../artifacts/stage12-followup-20261201/summary.md).
- 자체 P100 [K19 manifest](https://github.com/loopwhile/nvidia-tesla-p100-x2-llm/blob/d14190f5103ed6cd2ab8140946a2e9d18f2856a4/patches/k19/manifest.json), [K19 report](https://github.com/loopwhile/nvidia-tesla-p100-x2-llm/blob/d14190f5103ed6cd2ab8140946a2e9d18f2856a4/reports/x2/K19_RESEARCH_REPORT.md), [K20 final](https://github.com/loopwhile/nvidia-tesla-p100-x2-llm/blob/d14190f5103ed6cd2ab8140946a2e9d18f2856a4/reports/x2/K20_PASCAL_NATIVE_RESEARCH_REPORT.md), [K20-B2 audit](https://github.com/loopwhile/nvidia-tesla-p100-x2-llm/blob/d14190f5103ed6cd2ab8140946a2e9d18f2856a4/reports/x2/K20_B2_PHASE1_AUDIT_REPORT.md), [K21 plan](https://github.com/loopwhile/nvidia-tesla-p100-x2-llm/blob/d14190f5103ed6cd2ab8140946a2e9d18f2856a4/docs/x2/K21_LONG_CONTEXT_PREFILL_RESEARCH.md).
- 외부 [P100 Qwen3.8 patch](https://github.com/zzzprojectpage/P100-Strata-Special-Kernels/blob/4b921cac67a7cc0e883516bde07c5db7e1838c70/smart-iq3s/strata-0.2.11-p100.patch), [Swift DFlash2 A/B](https://github.com/zzzprojectpage/P100-Strata-Special-Kernels/blob/4b921cac67a7cc0e883516bde07c5db7e1838c70/smart-iq3s/notes/Swift-1.5-DFlash2-AB.md), [Strata v0.2.27](https://github.com/Niko1221/Strata/releases/tag/v0.2.27).

**최종 원칙: 두 모델을 대상으로 공통 Volta 커널을 한 번 개발하고, 각 모델의 실제 양자화 및 메모리 병목을 따로 최적화하여 V100 한 장당 가능한 최고 성능과 품질을 검증한다. 기존 128K ×2 운영과 안전 계약은 유지하며 별도 승격 후 256K ×2 + Vision을 목표로 한다.**
