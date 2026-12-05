# Stage 13 Phase 1 — 병목 프로파일과 개발 엔진 비교

2026-12-05 KST. Phase 0 완료 커밋 `5dc47d841194bb3460594ddf2fa0233804a59533`에서 시작했다. [Phase 0 소스 감사](STAGE13_SOURCE_AUDIT.md), [실행 계획](STAGE13_PLAN.md).

## 실험 조건

- 후보 A는 S12-C1T의 `0.1.67` 엔진, 후보 B는 `781d7d55abe30`의 `0.1.73`에 D1, D2, D3를 이관한 엔진이다. B는 같은 이미지의 새 실험 컨테이너에 별도 바이너리를 읽기 전용으로 마운트했다. 두 후보에 같은 Python API 서버·toolchain·expert profile·DFlash2 selector pack을 사용해 엔진 차이를 좁혔다. 엔진 B의 새 terminal/serve 배포 검증은 별개다.
- GPU0/A와 GPU1/B를 독립 사용하고 IQ3_XXS와 IQ3_S를 순차 평가했다. 입력은 C2에서 파생한 두 다른 8192 토큰 요청, 출력 상한 384, `--max-context 131072 --kv int8 --kv-resident 32768 --prefill auto:8192 --prompt-cache 0`을 사용했다. Prefix reuse와 draft fallback은 모두 0이어야 한다. 활성 DFlash2 draft를 각 주 요청에서 확인했다.
- 시간은 각 계측의 범위에 따라 표기했다. Compute-stream 단계 타이밍은 해당 stream에 드러난 대기까지 포함한다. CPU expert, GPU-reach wait, H2D 및 GPU 커널 시간은 각각의 clock domain과 overlap을 갖는다. API TTFT를 GPU 단계 시간의 합으로 계산하지 않았다.
- Nsight를 붙인 첫 P0-XXS의 요청과 내장 카운터는 보존했다. 내장 Nsight가 `.qdstrm`을 생성했으나 동일 버전 standalone importer도 이벤트 TimestampType 오류를 보고했다. 이후 CUPTI 수집을 별개의 진단으로 사용했다. GPU 타임라인 진단의 속도는 동시 short 비교에서 제외했다. [NVIDIA CUPTI 12.9 Activity API](https://docs.nvidia.com/cupti/12.9.1/api/group__CUPTI__ACTIVITY__API.html).
- Phase 0 전체 모델 해시, stock 빌드와 parity는 재사용했다. U1은 Phase 0의 별도 CMake/Ninja 캐시를 새 디렉터리에 복사해 영향 범위만 증분 컴파일했다. 공식 128K 반복과 32K/64K 벤치마크를 실행하지 않았다.

## U2 — Fork의 신규 SM70 경로

| 대상 | 소스 확인 | 이 단계 판정 |
|---|---|---|
| Packed-sign DP4A | 포크 `DotG<16/18/21/22, SG=1>`의 `dot_grid_signed_pair`는 1..127 양수 LUT 바이트에서 negation carry가 다음 바이트로 넘어가지 않는 성질을 쓴다. 4회의 DP4A(두 양수 LUT dot과 두 correction dot) 대신 2회의 DP4A와 packed integer sign 연산으로 바꾼다. IQ2_XXS·IQ3_XXS·IQ3_S·IQ2_S가 대상이다. IQ2_XS와 IQ4_XS는 해당 포크 helper의 대상 밖이다. | **PORTABLE 후보**, S13-D1. Stage 13 `DotG` 경로를 실제로 타는 verify width와 그룹의 비중을 우선 확인한다. ISA·정수 출력 대조와 GPU별 지연을 재고 기존 경로를 fallback으로 둔다. |
| WMMA fragment 감소 | 포크 `gemm_iq_f16_grouped`의 마지막 64-row 토큰 tile에서 warp별 16-row fragment를 0/1/2개 사용한다. 쓰이지 않는 fragment의 A/B load와 MMA를 줄일 수 있다. 참여 thread와 block barrier는 그대로 유지한다. 양 모델의 `2560 → 640` 및 `640 → 2560`에서 이 경로에 진입하는 format/shape가 적용 범위다. | **조건부**, S13-P1. `PF_WMMA` 경로의 레이아웃과 `i8h_volta` default dispatch를 분리해 실제 활성화 비중부터 확인한다. 64의 배수인 그룹에는 해당 tail 절감이 없다. |

Packed-sign 산술은 .73에 포함된 네 LUT의 32-bit grid word와 16개 sign nibble 조합 **14,768개**를 호스트에서 byte-wise negation 기준으로 대조했다. 전부 일치했고 LUT byte의 범위는 1–62였다. 이 검사는 Volta 명령 지연을 측정하지 않는다. 두 fork 변경은 비교 엔진에 적용하지 않았다.

## 이관 검증

| Patch/Feature | 0.1.67 | 0.1.73 | Actual Dispatch | Parity | Result |
|---|---|---|---|---|---|
| D1 PathC7 | Stage 12 d1 | `stage13-u1-d1.patch`, CMake 옵션과 이동한 helper 삽입 위치를 맞춤 | AVX512BW 환경·소스 guard, IQ2_S shape microbenchmark | `native_arithmetic_parity`, `q2_bitplane_parity`, `isa_guard_check` 3/3. 변경된 두 CPU 객체에서 VNNI/VBMI/VPOPCNTDQ 명령 없음 | 영향 범위 PASS |
| D2 MmapBounceRing | Stage 12 d2 | 같은 patch SHA | 실제 요청에서 mmap pinned bounce ring과 Cold mode 5의 로그 확인 | GPU0 파일 expert 테스트 `--rotation-gpu`, exact-byte 재배치 통과 | 영향 범위 PASS |
| D3 HC_V100 | Stage 12 d3 | 같은 patch SHA | GPU0 `sm_70 fused hyper-connection read on` 로그 | GR write+norm bit-identical. 동일 합성 입력의 HC ON/OFF T=1/6 수치 대조 통과 | 영향 범위 PASS |

CPU microbenchmark에서 `IQ2_S/IQ4_NL`의 Gate/Up은 PathC7 mask 0→22에서 T1 **398→263 µs**, T2 **502→279 µs**, T4 **703→389 µs**, T8 **1090→767 µs**였다. Shape `2560×640`, expert 8개, 1 CPU thread, 5회 중앙값이다. IQ2_S 마스크를 적용하지 않은 IQ3_XXS와 IQ3_S는 이 측정에서 같은 폭으로 개선되지 않았다.

D3 HC microbenchmark는 같은 B 바이너리의 HC off/on에서 T1 **58.87→28.22 µs/read**, T6 **100.73→50.92 µs/read**다. 48 cold weight sets, 96 reads/graph, 3 warmup, 5회 × 10 graph replay고 최솟값을 사용한 fixture다. 105,024 floats씩 비교해 상대 RMS `7.13e-9` / `8.22e-9`, 최대 절대 차이 `3.58e-7` / `8.94e-7`를 확인했다. 합성 측정값을 전체 Decode 개선량으로 합산하지 않았다.

### S12-C1T 환경변수 14개

두 후보의 주 요청에서 실제 엔진 프로세스 환경과 argv를 확인했다. 표는 설정값의 전달, 소비 위치와 관측된 실행 경로의 범위를 구분한다. 전체 비교에는 14개를 함께 사용했으므로 개별 스위치의 종단 처리량 효과는 추정하지 않는다.

| Feature | 0.1.67 | 0.1.73 | Actual Dispatch | Parity | Result |
|---|---|---|---|---|---|
| `OOMD_ROOM=0` | `terminal/serve/oomd_pacer.py::make_room` | 같은 조건, 비교 서버는 .67 공통 | 시작 직전 파일 캐시 회수 차단, `fincore`로 실제 캐시 관측 | 서비스 옵션 | 유지 |
| `AVX512BW_IQ=22` | d1 `cpu/expert_layout.cpp` | U1-d1 같은 mask | W-2135에서 `AVX-2 + AVX-512BW` 보고, IQ2_S Gate/Up CPU microbenchmark | CPU ISA 및 bitwise 검사 | 유지 |
| `IQ_MT_MIN=1` | d1 `expert_layout.cpp`, `native_expert.cpp` | 같은 multi-token 조건 | 창 단위 expert row 연산, 적용 format에서 width 1도 허용 | 동일 입력의 width 불변성 | 유지 |
| `IQ_GATHER=1` | d1 `expert_layout.cpp`, `iq_avx512.cpp` | 같은 gather 분기 | BW 조건을 만족한 IQ2_S row가 512-bit gather 사용 | CPU 산술 검사 | 유지 |
| `IQ256_GATHER=1` | d1 `expert_layout.cpp`, `iq_avx2.cpp` | 같은 gather 분기 | 256-bit IQ path에서 gather 설정 적용. 512-bit 선택 시 해당 호출에는 비적용 | ISA 및 width 검사 | 유지 |
| `Q2_BITPLANE=1` | d1 `expert_layout.cpp`, `q2_avx2.cpp` | 같은 bitplane 분기 | 지원되는 Q2_0 AVX2 Down 경로, 정밀 fallback 유지 | `q2_bitplane_parity` | 유지 |
| `MMAP_ADAPT_ASYNC=1` | d2 `program/generate.cpp` | 같은 bounce ring 패치 | `mmap: pinned bounce ring copy-in`, 요청별 swap counters | file-source rotation exact-byte | 유지 |
| `COLD_OVERLAP=5` | d2 `core/expert_source.cpp` | stock의 4 clamp를 d2로 5까지 복원 | GGUF mmap 바로 읽기와 모드 5 source timing, 실제 기다림·스토리지 I/O는 캐시 상태에 따라 변화 | 파일 레이아웃·source 검사 | 유지 |
| `HC_V100=1` | d3 `kernels/cuda/fused_gr.cu` | 동일 SM70 경로 | `sm_70 fused hyper-connection read on`, T=1/6 graph와 short | HC ON/OFF 수치 및 GR write+norm | 유지 |
| `SELECT_SIMT=1` | `kernels/cuda/qsa_select.cu` | 같은 FP32 tiled selector 조건 | Prefill select 계측, context·shape 조건에 따른 fallback 유지 | Phase 0 참조 및 short | 유지, 동일 경로가 이미 존재 |
| `ATTN_DAILY=1` | `kernels/cuda/qsa_decode_attn.cu::daily_attn` | 같은 pre-SM75 지원 | Decode QSA batch, head geometry와 KV mode에 따라 분기 | 기존 QSA oracle 및 short | 유지, 개별 ON/OFF 미측정 |
| `GR_UP75=1` | `kernels/cuda/fused_gr.cu` | 같은 env reader와 그에 따른 eligibility | HC fused 경로가 조건에 맞는 경우 해당 경로 우선, GR fallback 소비 경로 유지 | GR write 및 HC 검증 | 유지, 개별 ON/OFF 미측정 |
| `FUSE_WAIT=2` | `core/verify.cpp` plan wait 결합 | 같은 분기 | trace에서 `wait_copy_i32` 확인. CPU-row 복사까지 결합하는 mode 1과 구별 | 실제 verify·commit 진행 | 유지 |
| `ROUTE_TAIL_SKIP=7` | `core/expert_source.cpp` | 동일 skip rank | 두 양자화의 tail skip counters, 동일 route의 A/B 비교. IQ3_S는 route 0 품질 참조를 추가 | smoke와 실제 draft counters | 유지, Phase 7 품질 필요 |

U1 D3 fused HC 인스턴스는 126–128 registers/thread, `LOCAL=0`으로 .67 운영 이미지의 관측과 같았다. T6의 `STACK=8 B/thread`, shared memory 최댓값 40,256 B/block도 .67과 일치했다.

## 엔진 비교

한 번씩 수행한 dual 8192-input / 384-output 주 요청의 숫자다. 두 에이전트 모두 입력 토큰, 출력 길이, cache=0, 실제 DFlash2, overlap, post-health를 확인했다. GPU 메모리는 컨테이너 수명 중 샘플 최댓값이고, RAM은 주 요청 종료 시점의 에이전트별 PSS다. Ready→post의 프로세스 스토리지 읽기 증분도 표기한다. [8개 요청 상세 TSV](../artifacts/stage13-phase1-20261205/short-comparison.tsv).

| Model | Engine | Prefill (A/B tok/s) | Decode (A/B tok/s) | TTFT (A/B s) | Expert Hit (A/B) | VRAM (MiB A/B) | RAM (PSS MiB A/B) | Result |
|---|---|---:|---:|---:|---:|---:|---:|---|
| IQ3_XXS | A .67 | 262.9 / 262.9 | 30.2 / 29.1 | 31.29 / 31.29 | 83.8% / 82.8% | 15473 / 15473 | 17454 / 17743 | 주 요청·품질 smoke PASS |
| IQ3_XXS | B .73 | 567.0 / 567.2 | 38.6 / 39.8 | 14.54 / 14.54 | 84.0% / 82.9% | 15473 / 15473 | 27416 / 21696 | 주 요청·품질 smoke PASS |
| IQ3_S | A .67 | 160.3 / 160.4 | 10.7 / 10.8 | 51.35 / 51.35 | 75.7% / 75.5% | 15479 / 15479 | 15899 / 16674 | 주 요청 PASS, 초기 품질 문항 A 실패 |
| IQ3_S | B .73 | 225.2 / 225.2 | 24.7 / 24.3 | 36.52 / 36.52 | 75.6% / 75.5% | 15479 / 15479 | 20068 / 20158 | 주 요청 PASS, 초기 품질 문항 A 실패 |

- IQ3_XXS 프로세스 스토리지 읽기 A→B는 Agent A **12.50→0.69 GiB**, Agent B **13.31→5.62 GiB**. IQ3_S는 **27.28→14.09 GiB**, **26.05→14.64 GiB**였다. 후보 순서는 항상 A 다음 B이고 실제 file-cache 조건이 달랐다. 표의 처리량 차이를 엔진의 인과적 개선율로 사용하지 않는다.
- IQ3_S expert cache는 **4552 slots**, IQ3_XXS는 **5587 slots**였다. IQ3_S hit **75.5–75.7%**, CPU expert **68.75–186.13 ms/window**로 XXS의 **82.8–84.0%**, **31.70–56.53 ms/window**보다 비용이 컸다. GPU-reach wait는 두 모델에서 대략 **16–18 ms/window**, Draft는 **2.63–3.27 ms/window**, adaptive join은 표기 정밀도에서 **0.00 ms/window**, KV VRAM hit는 **99%대**였다. 어떤 시간 항목도 CPU와 GPU 사이에서 단순 합산하지 않았다.
- 처음 IQ3_S 품질 문항은 A와 B 모두 JSON의 형식은 맞췄지만 로그의 실제 코드 대신 `A/B/C`를 반환했다. 두 주 요청의 원본과 후속 스모크를 별개로 보존했다. Phase 1 품질 범위는 이 작은 fixture이며 장문 의미 품질은 Phase 7 범위에 남는다.
- 명확히 수정한 문항에서 IQ3_S A route 0, A route 7, B route 7이 동일한 JSON 값으로 통과했다. route 7의 IQ3_S dual에서 실제 skip은 요청당 21,871–22,244 entries였다. Greedy 생성의 원문은 두 모델 모두 Agent B에서 후보 간 일치했고 Agent A에서는 차이가 있었다. 동일 route도 장문 의미 품질이나 완전한 bitwise 동등성을 보장하지 않는다. [route 품질 영수증](../artifacts/stage13-phase1-20261205/iq3s-route-quality.json).

## P0 병목 우선순위

아래는 후보 A의 단일 GPU0 CUPTI 진단이다. 유효 활동 레코드는 XXS **430,544개**, S **447,117개**로 drop과 iterator 오류 모두 0이었다. API 요청 경계로 startup과 후속 품질 토큰을 제외했다. Trace의 grid/block·register와 상세 kernel 이름은 원본 TSV에 있으며, 아래 shape는 모델 weight geometry 또는 실제 kernel template를 표기했다. Graph 노드가 많이 집계되므로 호출 총합에 CPU launch 수의 의미를 부여하지 않는다.

| Model | Kernel/Path | Quant | Shape | Calls | Latency (누적 ms) | Critical Path | Priority |
|---|---|---|---|---:|---:|---|---|
| XXS / S | Prefill PCIe H2D | 전 expert 포맷 | 단일 GPU0, 8192 입력 | 23,307 / 23,717 | 3,459 / 4,039 (union) | 40.69 / 48.54 GB 이동, compute와 1,598 / 1,426 ms 중첩 | 1 |
| XXS / S | GPU flag wait (Decode) | 혼합 | verify 최대 8-row, 48 layers | 16,512 / 15,744 | 20,221 / 6,840 | host/plan 등의 GPU doorbell 대기. CPU expert와 중첩 가능 | 1 |
| XXS / S | Prefill `i8h` Gate/Up | IQ2_S | 2560×640 | 190 / 459 | 230.7 / 480.1 | S에서 큰 비중의 활성 Tensor Core path | 2 |
| XXS / S | Prefill `i8h` Down | IQ4_NL | 640×2560 | 352 / 767 | 187.1 / 403.9 | S에서 Q2_0보다 많이 호출 | 2 |
| XXS / S | Prefill `i8h` Down | Q2_0 | 640×2560 | 639 / 202 | 290.8 / 88.8 | XXS에서 먼저 볼 공통 포맷 | 2 |
| XXS / S | Prefill 변환 커널 (`dequant*`) | Q6_K, Q5_K, Q4_K 등 | 실제 GPU 타일별 | 상세 TSV | 109.4 / 121.6 | 단계 타이머의 dequant bin에는 host/I/O 대기가 남는다 | 2 |
| XXS / S | Decode native Gate/Up | IQ3_S | 2560×640, verify width별 | 2,236 / 1,640 | 138.0 / 101.1 | GPU expert 병목의 비교 대상 | 3 |
| XXS / S | Decode native Gate/Up | IQ3_XXS | 2560×640, verify width별 | 1,032 / 2,788 | 58.5 / 153.2 | S에서 더 많이 호출 | 3 |
| XXS / S | Decode native Gate/Up | IQ2_S | 2560×640, verify width별 | 1,720 / 3,280 | 83.5 / 154.6 | CPU PathC7과 GPU DP4A 후보의 공통 포맷 | 3 |
| XXS / S | Decode native Down | IQ4_NL | 640×2560, verify width별 | 3,096 / 6,396 | 87.3 / 173.7 | S의 주요 Down 포맷 | 3 |
| XXS / S | Decode native Down | Q2_0 | 640×2560, verify width별 | 5,160 / 1,476 | 105.4 / 27.9 | XXS의 주요 Down 포맷 | 3 |
| XXS / S | Prefill QSA Attention / Select | INT8 KV / SIMT FP32 | Flash-Next head 256 | 12 / 12 및 384 / 384 | 536.6 / 537.3 및 17.9 / 18.0 | QSA 비용은 H2D·I/O보다 작음 | 4 |
| XXS / S | Prefill GDN recurrence / GR write | FP32 recurrence / fused write-norm | Flash-Next | 36 / 36 및 94 / 94 | 296.1 / 296.5 및 170.2 / 168.4 | 기존 fusion 여유와 제한 검토 | 4 |
| XXS / S | Decode DFlash2 Q4_0 GEMM | Q4_0 | 기존 selector pack 및 draft shapes | 6,356 / 6,068 | 181.3 / 177.7 | 전체 draft ms/window도 CPU expert보다 작음 | 5 |

[전체 활동 호출·누적 지연 TSV](../artifacts/stage13-phase1-20261205/gpu-activities.tsv), [구간 union·overlap TSV](../artifacts/stage13-phase1-20261205/gpu-window-summary.tsv).

- 시간 계측에서 queue·디스크·CPU를 먼저 본 이유는 실제 prefill TTFT **50.52 / 20.19 s** 중 GPU kernel union 약 **5.27 / 5.22 s**였기 때문이다. 두 진단의 OS 읽기는 각각 **55.32 / 8.61 GB**로 캐시 상태가 달랐다. GPU dequant만의 비용은 위 109.4 / 121.6 ms인데, dual prefill의 A 타이머 bin **20,498 ms (XXS A-side)** 에는 대기가 포함된다. 이 bin으로 변환 커널에 성능 목표를 배분하지 않는다.
- Decode H2D union은 **1.21 / 5.31 s**, 명시적 flag-wait 및 wait-copy를 제외한 커널과의 overlap은 **0.13 / 1.65 s**였다. 기다리는 커널도 포함한 overlap은 더 크므로 compute가 모두 가려졌다고 해석하지 않는다. Stage 13 이후에는 cache-slot 배치와 실제 I/O를 줄인 뒤 같은 요청에서 다시 계측한다.
- U2 Packed-sign 변경이 겨냥하는 Gate/Up kernel family는 decode에서 실제 활동했다. 네 적용 포맷의 `native_gu_fused_kernel` 누적은 XXS 약 **350 ms**, IQ3_S 약 **409 ms**다. 연산 전부를 없애더라도 이 진단의 decode wall을 줄일 수 있는 상한은 각 약 1.3%, 3.3%로, 실제 packed-sign 절감은 이보다 작고 overlap에도 좌우된다. `i8h`와 cuBLAS/FP16 fallback이 prefill에서 실제 관측됐다. 포크의 `gemm_iq_f16_grouped` 최종 fragment 경로는 이 구성의 trace에 없으므로 WMMA fragment 이식은 조건부로 둔다.

## 개발 엔진 선정과 후속 순서

**공통 개발 기반은 B, 0.1.73 + U1 D1/D2/D3로 확정한다.** 엔진 SHA-256은 `730d37f3fffa3ff4fc1f2ab71a7308777514d8ec125e7ec0db4baef68a7c2114`이다. 새 빌드의 PathC7, mmap bounce ring, Cold mode 5, HC_V100을 실제로 확인했고, CPU/GPU 영향 범위 검사 및 두 모델의 동일 포맷·토큰 예산·128K 할당 dual short를 통과했다. 같은 VRAM과 expert slot 수에서 두 모델 모두 B의 실측 short 처리량이 높았다. 디스크 조건 차이가 있으므로 B 선정 근거는 **이관 검증과 두 양자화에서의 실행 가능성**을 포함하며 Stage 12 대비 속도 승격을 주장하지 않는다. 개발 바이너리와 재현 패치 SHA를 보존했다. [이관 patch SHA-256](../artifacts/stage13-phase1-20261205/patches.sha256).

| Priority | Stage 13 ID | Target | Evidence | Expected Benefit | Dependencies |
|---:|---|---|---|---|---|
| 1 | M1/M2/M3 | IQ3_S expert slot/placement, file-backed cache, pinned/scratch 분리 | 4552 slots, 75.5–75.7% expert hit, 최대 27.28 GiB read 증분 | I/O·CPU miss·GPU 대기 완화 가능. 실제 개선량 미측정 | 128K/INT8 보존, 순차 quant, 모델별 placement |
| 2 | D6/D7 | CPU Expert의 format별 hot path와 wait 경계, group/window 효율 | IQ3_S CPU expert 68.75–186.13 ms/window, adapt join 0.00 | CPU miss 경로와 GPU idle 시간 축소 가능 | PathC7 bitwise/ISA guard, 기존 async 보존 |
| 3 | P1/P2/P3 | 기존 FP16/i8h 비용, 실제 Q6_K/Q5_K/Q4_K 변환 및 IQ2_S Gate/Up, IQ4_NL·Q2_0 Down | CUPTI quant별 calls/time, H2D 40–49 GB | 불필요한 메모리 이동과 launch 축소 가능 | M1 scratch/VRAM gate, format별 fallback |
| 4 | D1/D2/D3 | Packed-sign DP4A, 실제 집중 Down 포맷, verify | 두 모델에서 Gate/Up 350/409 ms 누적, Down 포맷별 분포 반대 | 국소 GPU 지연 절감 가능. 전역 CPU 병목보다 상한이 작음 | 실제 kernel 활성 확인, 고정 route oracle |
| 5 | P5/P6/D4 | QSA·GDN/HC·DFlash2 회귀 감시와 선택 최적화 | KV VRAM hit 99%대, draft 2.63–3.27 ms/window, HC 이관 parity | 다른 병목 제거 후 필요 경로를 선정 | 실제 장문 또는 동일 shape 합성 진단 필요성으로 판단 |

## 종료 검증과 보존

P520 부팅 ID, 150 W 설정, 135–1245 MHz 정책, 두 GPU 0 MiB·135 MHz, uncorrected ECC 0, 운영 S12-C1T 및 S11X-D2/S10-D4 rollback 컨테이너, DFlash2 read-only bind를 종료 시 확인했다. ThinkPad 터널은 active이며 18080/18081 loopback 리스너가 유지됐다. Phase 0에서 해시 검증한 파일은 크기를 재대조하고 selector pack 해시를 확인했다. 첫 IQ3_S CUPTI 시도는 `libcupti` 내부 segfault로 실패했다. 레코드 반복자의 초기 포인터를 수정한 후 두 진단을 별도 ID로 다시 계측했으며 drop/iterator 오류가 없었다. 그 밖에 검증한 구간에서 Xid, 커널 OOM, uncorrected ECC 증가 기록은 없었다. [최종 호스트 상태](../artifacts/stage13-phase1-20261205/final-host.txt), [커널 이벤트 영수증](../artifacts/stage13-phase1-20261205/kernel-events.txt).

원시 증거 **399개**를 P520 `~/stage13-phase1-20261205/`에서 ThinkPad `results/raw/stage13-phase1-20261205/p520/`로 복사했고 SHA-256을 모두 대조했다. 첫 Nsight raw와 변환 실패, 준비 단계 실패, route 판정, 두 완전한 CUPTI 로그를 함께 보존했다. [백업 체크섬](../artifacts/stage13-phase1-20261205/p520-evidence.sha256).
