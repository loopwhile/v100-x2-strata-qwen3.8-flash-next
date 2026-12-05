# Stage 13 Phase 0 소스 감사 (S13-A0)

2026-12-05 KST. 두 양자화의 공통 개발 인터페이스와 재사용 경로를 조사했다. Phase 0에서 커널이나 운영 레시피 변경은 적용하지 않았다. 실행 결과는 [Phase 0 결과](../artifacts/stage13-results-20261205/summary.md)에 기록한다.

## 소스와 출처

| 저장소 | 확인한 커밋 | 근거와 사용 범위 |
|---|---|---|
| V100 프로젝트 | `2ca1d8e67e064ab1bb4e7bb57d856fa4d30df94a` (계획의 참조), `885473d7b174587a1dd3c4d511d776dd77ccbdde` (Phase 0 시작 HEAD) | 운영 S12-C1T, Stage 12 d1/d2/d3 패치 및 과거 측정 영수증 |
| 자체 P100 x2 | `d14190f5103ed6cd2ab8140946a2e9d18f2856a4` | K16/K19/K20/K21의 코드와 실험 기록. 감사한 저장소 트리에서 저장소 차원의 라이선스 파일을 찾지 못해, 패치별 원 출처의 재사용 조건 확인 전에는 기술·검증 방법만 참조 |
| P100 Special Kernels | `4b921cac67a7cc0e883516bde07c5db7e1838c70` | `smart-iq3s/strata-0.2.11-p100.patch`와 모델별 overlay. 라이선스 파일 미확인, 코드 복제·포팅은 **BLOCKED** |
| Strata-V100 | `12d710983b0452bc9f5347dff30940582b31821a`, Stage 12 기준점 `49c6cc6fd11291c128a7a62287b50e79d59e247b` | 두 기준점 루트 MIT 라이선스 SHA-256 동일. Qwen 관련 Volta 변경을 파일별로 비교 |
| Strata upstream | `d46f5f268f8ed797e83a5c63a69bffbd7a581cf6` (0.1.67), `781d7d55abe30e99eb9394a8601f68536cf99f6c` (0.1.73) | 양쪽 루트 MIT. 태그 `v0.2.25`를 peel한 커밋이 0.1.73 빌드 핀과 일치 |

관측한 `v0.2.27`의 peeled 커밋은 `117c554a849ee34b46be7055de552d32fb1aa2b1`, `main`은 `f60fcb314f0e6e58f0609fbcd1b1e83eb263e800`이다. 릴리스 `v0.2.27`은 기존 Qwen 0.1.73 패키지를 가리킨다. 소스 트리는 0.1.73 핀 이후에도 바뀌었다. 0.1.73 핀→태그 및 →main의 `engine/src/{prefill,kernels,core}` 각각 36개 파일이 바뀌었고, 이 중 `verify_kernels.cu`, `prefill.cpp`, `qsa_prompt_attn.cu` 등 공통 대상 경로에도 변화가 있었다. 빌드는 0.1.73 핀의 Qwen Flash-Next geometry를 사용했다. [릴리스 노트](https://github.com/Niko1221/Strata/releases/tag/v0.2.27), [소스 트리·패치 해시](../artifacts/stage13-results-20261205/source-provenance.txt).

## 함수와 경로

아래 경로는 0.1.73의 `engine/src/` 기준이다. 소스에서 확인한 지원 조건과 후속 후보를 구분했다.

| 대상 | 확인한 구현과 제약 | 분류 및 Stage 13 판단 |
|---|---|---|
| P1/P3 FP16 GEMM / fused experts | `prefill/gemm.cu`의 `Gemm::f16` 계열 및 FP16 scratch fallback, `prefill/prefill.cpp`의 `wmma_l`, `i8_l`, `i8_few`. Volta `i8h_volta.cuh` tile 5는 정수 activation을 사용하되 연산은 FP16 Tensor Core. `iq_kernels.cu`에는 FP16 Volta WMMA와 IQ2_S/IQ4_NL 전용 WMMA2 스위치도 있다. | **ALREADY-PRESENT**. 레이어·shape별로 어느 경로가 활성화되는지 계측한다. `moe_fused_iq.cu::native_supported`의 최신 NVIDIA int8 tensor-core 경로는 **UNSUPPORTED** on SM70. 여전히 FP16 scratch 경로를 타는 조합의 타일 융합은 **REIMPLEMENT** 후보. |
| P2/D1/D2 expert quant | `kernels/cuda/iq_kernels.cu`의 `native_expert_grouped`, `DotG`, Q8_1 activation 재사용, `ggml_cuda_dp4a`; `prefill/gemm.cu`의 `dequant_f16[_ld]` 호출, `kernels/cuda/dequant_s2.cu` 및 `quant/dequant.cpp`의 변환 경로. 양 모델 Expert shapes는 아래 표 참조. | **ALREADY-PRESENT**. 자체 P100 K16-03과 K19-13/14/15/17의 GGML `convert.cu`, `mmvq-f16.cu`, `mmvf.cu` 최적화는 Strata 자체 경로에서 남은 변환·K 차원·few-row 병목이 확인될 때 **REIMPLEMENT**. P100 XMAD 전용 경로는 **UNSUPPORTED**. |
| P4/M2/M3 파일 스테이징 | `core/expert_source.cpp`의 `FileExpertSource`와 `async_todo_`, 프롬프트 그룹 staging, Stage 12 d2의 `MmapBounceRing`과 모드 5 fast zero-copy. | 운영 d2 **ALREADY-PRESENT**, 0.1.73 이관은 **PORTABLE** 후보. 중복 링을 만들기 전 d2 실행 경로와 메모리 비용부터 비교한다. K21 compute arena와 pinned/cache 관측법은 참고 범위. 모델별 expert 배치와 프로파일은 **MODEL-SPECIFIC**. |
| P5 QSA | `kernels/cuda/qsa_pattn.cu::qsa_pattn_batch`는 sm6x를 검사. `qsa_prompt_attn.cu::qsa_prompt_attn_batch`는 Volta에서 `launch70<1>` INT8 KV, `launch70<0>` FP16 KV를 선택한다. `qsa_select.cu`에는 SIMT/FP32 tiled scorer 선택이 있다. | Volta FP16 Tensor Core 기반 INT8 KV 경로 **ALREADY-PRESENT**. Q4_0 KV TC 및 Ampere IMMA/cp.async 경로 **UNSUPPORTED** on SM70. K19-10 GGML Q8 tile과 K20-B2의 PV/FP32 oracle 경험은 실제 QSA head geometry를 기준으로 **REIMPLEMENT** 검토. |
| P6/D7 GR/HC 및 스케줄링 | `kernels/cuda/fused_gr.cu`의 GR_UP75와 Stage 12 d3의 `gr_down_v100_kernel`/fused HC, `core/verify.cpp`의 plan wait 및 그래프, `kernels/cuda/verify_kernels.cu`의 GPU-side plan/read/write. | 기존 기능 **ALREADY-PRESENT**. 0.1.73의 d3는 **PORTABLE** 후보. K19-12의 그래프 address/capture epoch 검사는 별개 구현에서 나온 방법이며, Strata의 버퍼 재할당과 그래프 수명 경계를 확인한 뒤 적용 범위를 정한다. |
| D3/D4 DFlash2 | `core/dflash2.cpp`의 pack geometry와 temporaries, `kernels/cuda/dflash2.cu`의 `gemm4_kernel`, `gemm4_rows_kernel`, `df2_q4_auto`, attention dispatch, `core/verify.cpp` 및 `kernels/cuda/verify_kernels.cu`. | 기존 Q4_0 묶음 GEMM과 verifier **ALREADY-PRESENT**. 외부 P100의 `gemm4_sm60_kernel` 및 `attn_part_sm60_kernel`은 다른 ISA와 런타임이라 별도 개선이 필요한 shape만 **REIMPLEMENT**. Inkling/K20-B2 shared draft KV는 **MODEL-SPECIFIC**. |
| D6 CPU ISA | `kernels/cpu/iq_avx2.cpp`, `iq_avx2_rows.inl`, `iq_avx512.cpp`, `native_expert.cpp`, `expert_layout.cpp`; `core/native_dense.cpp`는 dense pack 경로. W-2135 CPUID에서 AVX2/AVX512BW 확인, AVX512VNNI/VBMI/VPOPCNTDQ 없음. | Upstream gather/multi-token 및 정밀도 경로 **ALREADY-PRESENT**. 운영 d1 PathC7은 0.1.73에 없음. `cpu.cmake`와 `expert.cpp` hunk를 재조정하고 bitwise oracle로 검증하는 **PORTABLE** 후보. |

Volta fork 최신 핀의 `src/kernels/cuda/iq_kernels.cu`에서 `dot_grid_signed_pair`의 packed-sign DP4A와 마지막 WMMA group의 fragment 수 감소를 찾았다. 각각 D1과 P1의 **PORTABLE** 후보이며 upstream의 이미 있는 DP4A/grouped 경로와 실측 비교가 필요하다. `native_expert_grouped_part`는 레이어 내 분할 대상이라 이번 독립 GPU 운용에는 **MODEL-SPECIFIC** 참고다. 포크의 `src/kernels/cpu/pool.cpp` 의존 큐는 upstream에도 `STRATA_POOL_DEP` 경로가 있어 **ALREADY-PRESENT**로 분류했다. 포크의 최신 `fused_gr.cu`는 fused HC를 명시 opt-in으로 바꾼다. Stage 12 d3와 기본값이 다른 부분을 이식 전에 검증해야 한다.

K20-B2의 `src/poly/hgemm_sm60.cu`와 `kernels_inkling2.cu` 및 외부 저장소의 Inkling/Qwen4 overlay는 현재 Qwen3.8 Flash-Next의 geometry와 다르다. K21-20/21의 Gemma mask/arena는 설계 참고다. 라이선스가 확인되지 않은 두 P100 저장소에서 코드를 가져오지 않았다.

## S12-C1T 이관 판정

- `git apply --check`로 .67 stock에 d1/d2/d3 각각 적용 가능함을 확인했다. .73 stock에서는 d2/d3가 텍스트 검사를 통과했고 d1은 `engine/cmake/backends/cpu.cmake`, `engine/src/kernels/cpu/expert.cpp`에서 실패했다. 이 감사에서 .73에 각 패치의 변경은 적용하지 않았다.
- .73 stock에서 소스 소비 지점을 확인한 10개 오버라이드는 `OOMD_ROOM`(Python 서버), `IQ_MT_MIN`, `IQ_GATHER`, `IQ256_GATHER`, `Q2_BITPLANE`, `SELECT_SIMT`, `ATTN_DAILY`, `GR_UP75`, `FUSE_WAIT`, `ROUTE_TAIL_SKIP`이다. 모두 `STRATA_` 접두어를 사용하며 동등한 설정 이름 자체로 실제 dispatch나 품질이 입증되지는 않는다.
- `STRATA_AVX512BW_IQ`, `STRATA_MMAP_ADAPT_ASYNC`, `STRATA_HC_V100` 소비 지점은 .73 stock에서 찾지 못했다. `STRATA_COLD_OVERLAP`는 있지만 dispatch가 4로 clamp하므로 운영의 모드 5와 동등하지 않다. .73 stock은 격리된 컴파일·parity 기준으로 사용한다.
- S11-D4 IQ3_S 역사 영수증에서 명시 env는 `SELECT_SIMT=1`, `SM70_TABLE=1`, `PF_WMMA=1`이며, 실제 로그에 **기본 route tail skip=7과 skip 카운터**가 확인된다. IQ3_S의 신규 설정에는 같은 route의 ON/OFF 대조와 exact route=0 참조를 각각 둘 수 있다. [S11-D4 영수증](../artifacts/stage11-results-20261119/d4-20261119T025044/receipts.json).

## 실제 모델 레이아웃

두 모델의 기존 GGUF v3 헤더 두 개씩을 읽고, native pack의 48개 layer마다 gate/up/down 양자화 ID, 파일 offset, row stride 및 expert blob 크기를 대조했다. 각 layer는 512 experts, Gate/Up shape는 `[2560,640,512]`, Down은 `[640,2560,512]`이다. 수치는 layer 수다.

| 모델 | Gate/Up | Down |
|---|---|---|
| IQ3_XXS | IQ2_XXS 9, IQ2_XS 10, IQ2_S 10, IQ3_XXS 6, IQ3_S 13 | Q2_0 30, IQ4_NL 18 |
| IQ3_S | IQ2_S 20, IQ3_XXS 17, IQ3_S 10, IQ4_XS 1 | Q2_0 9, IQ4_NL 39 |

Gate/Up row stride는 각각 IQ2_XXS 660 B, IQ2_XS 740 B, IQ2_S 820 B, IQ3_XXS 980 B, IQ3_S 1,100 B, IQ4_XS 1,360 B다. Down은 Q2_0 180 B, IQ4_NL 360 B다. 관측된 조합은 XXS 10개, S 7개, 합집합 **11개**다. IQ4_XS Gate/Up은 IQ3_S에만 1개 layer가 있다. IQ4_NL Down은 IQ3_XXS 18개, IQ3_S 39개 layer에서 사용한다. IQ3_S에서 Q2_0 Down만 최적화하면 9개 layer가 직접 대상이다. 각 조합의 실제 호출 횟수와 latency는 Phase 1 계측이 필요하다. 별도 expert profile 파일은 두 활성 모델 트리 및 백업의 확인 범위에서 찾지 못했다. [레이어별 레이아웃](../artifacts/stage13-results-20261205/expert-layout.csv).

## Phase 1 후속 검증

0.1.73에서 PathC7의 두 충돌을 해결했고 Stage 12 d2/d3를 그대로 적용했다. 두 모델의 실제 dispatch 환경과 호출 계측을 확보했다. 현장 expert profile은 운영 이미지에 번들된 `/opt/strata/data/expert-profile.bin`이며, Phase 1에서 두 후보가 같은 파일을 사용했다. 0.1.73 이관본을 공통 개발 기반으로 선정했다. [Phase 1 보고서](STAGE13_PHASE1_REPORT.md).
