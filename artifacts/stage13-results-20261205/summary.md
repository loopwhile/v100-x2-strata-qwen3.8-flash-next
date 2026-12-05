# Stage 13 Phase 0 결과 (2026-12-05 KST)

**Phase 0 완료.** 실행 ID `s13-a1-20261205`. [S13-A0 소스 감사](../../docs/STAGE13_SOURCE_AUDIT.md)에 5개 저장소의 정확한 소스, 경로, 재사용 판정 및 S12 오버라이드 이관 차이를 기록했다. 단일 GPU의 합성 fixture로 공통 빌드를 검증했다.

## 검증 범위

- P520의 기존 운영 이미지를 **고정된 컴파일 도구 환경**으로 재사용했다. Docker의 쓰기 경로는 새 컨테이너와 전용 `~/stage13-phase0-20261205/` 작업 디렉터리로 한정했다. 컴파일은 GPU와 모델 mount 없이, parity는 physical GPU0만 노출하고 모델·포트 mount 없이 실행했다.
- 소스는 고정 upstream Qwen `0.1.73` / `781d7d55abe30e99eb9394a8601f68536cf99f6c` stock이다. `0.1.67` 운영 패치의 동등성은 후속 검증 사안이다. Phase 0에서 개발 엔진을 최종 선정하지 않았다.
- 두 모델의 GGUF shard, native pack, tokenizer 및 DFlash2 selector pack/vocab의 참조 SHA-256 **24/24** 일치. 보조 DFlash2 base pack은 현장 해시를 기록했다. 신규 해시는 과거 기대값과 대조한 결과에 포함하지 않았다. 별도 expert profile 파일은 검색 범위에서 발견되지 않았다. [자산 영수증](assets-verified.tsv), [expert 레이아웃](expert-layout.csv).
- GCC 13.3.0, CUDA 12.9.86, CMake 4.4.3, Ninja 1.13.2. `-DSTRATA_ENABLE_CUDA=ON -DSTRATA_EXPERIMENTAL_SM60=ON -DCMAKE_CUDA_ARCHITECTURES=70 -DSTRATA_BUILD_TESTS=ON`, 기본 Flash-Next geometry, verify build limit 8 rows.
- 빌드 엔진 SHA-256 `8bf0d1d0e21ffa11ebdc5d38c7459b5bc87f78b93f4320130ccc5cc1879c4cc4`. CUDA 런타임 링크는 `libcudart.so.12`, `libcublas.so.12`, `libcublasLt.so.12`. 58개 cubin 전체가 `sm_70`이다. SASS에서 QSA와 Volta expert 커널의 `HMMA.884`, expert와 DFlash2의 `IDP.4A`를 확인했다. Ninja dry run은 재빌드 대상 0개였다. [빌드 검증](build-verification.txt).
- 원래 SSH 세션이 끊겨 컴파일 stdout은 Ninja 176/192에서 잘렸다. 이후 Ninja의 192개 완료 기록, 최종 링크 산출물과 바이너리 SHA-256을 독립적으로 확인했다. 앞서 시작한 단일 스레드 자산 해시는 종료하고, 전용 경로에 결과를 실시간 저장하는 방식으로 재검증했다.

## 증분 빌드 재현

`/stage13`에 Stage 13 전용 작업 디렉터리를 mount한다. 그 안의 `source/`는 정확한 ref의 독립 Git checkout이고 `build/`는 해당 ref 전용 CMake/Ninja 디렉터리다. 동일 ref와 toolchain으로 다시 부르면 Ninja가 변경된 항목을 증분 빌드한다. 다른 엔진은 별도 Stage 13 작업 디렉터리를 사용한다. 아래 명령은 P520에 있는 준비된 경로에서 실행한다.

```bash
stage13_dir="$HOME/stage13-phase0-20261205"
stage13_toolchain=sha256:33b61b0432e81c44a6d212ca38be46b4191a989a65c4a0141e2cbc9b116f10ec
docker run --rm --pull=never --runtime=runc --network=none \
  --user "$(id -u):$(id -g)" --env HOME=/tmp \
  --mount "type=bind,src=$stage13_dir,dst=/stage13" \
  --entrypoint /bin/bash "$stage13_toolchain" /stage13/tools/build.sh 0.1.73 8
```

[빌드 스크립트](../../scripts/142-stage13-build.sh)와 [parity 스크립트](../../scripts/143-stage13-parity.sh)는 각각 `tools/build.sh`, `tools/parity.sh`로 보존했다. 컴파일과 동일한 container 옵션에서 `parity.sh cpu` 및 `parity.sh spills`를 실행한다. GPU parity는 최신 host preflight와 계측 후 GPU0만 매핑하여 한 fixture씩 실행한다. QSA의 첫 크기는 `4096 128 1`, 후속 상한은 `8192 512 2`다. 기존 `qsa_prompt_attn_parity`를 인자 없이 호출하면 훨씬 큰 기본 fixture가 실행된다.

## 수치 및 안전 검증

| 검사 | 결과 |
|---|---|
| CPU CTest 및 ISA guard | 5/5 PASS, skip 0. IQ AVX2, Q2 bitplane, quant, geometry, CPU ISA guard |
| CUDA register / spill | `libstrata_pf_own.a` SM70 커널 167개, stack/local memory 사용 0, 허용 외 spill 0. 이 라이브러리에서 관측한 최대 register count 46 |
| GPU parity | **16/16 실행 PASS**. Expert 포맷 합집합 11/11, router/combine, GR write+norm, DFlash2 Q4_0 GEMM, 소형·8K QSA |
| DFlash2 Q4_0 fixture | CPU 기준 40/40, 최대 절대 오차 `2.29e-06` |
| QSA | INT8·FP16 KV 검증 두 크기 모두 `FAILURES: 0`. SM70에서 미지원인 Q4_0 KV Tensor Core는 총 4개 subcase가 **SKIP**. INT8 KV 결과 로그의 `IMMA` 표기는 비교 모드 이름이며, Volta에서 실행 가능한 tensor-core 구현은 FP16 MMA다. |
| GPU0 계측 | 196개 샘플, GPU 메모리 사용 최대 1,009 MiB, 40 °C, 센서 전력 최대 107.81 W, SM 최대 1,245 MHz. 둘째 GPU는 0 MiB. 검사 구간 내 커널 Xid/OOM과 uncorrected ECC 증가 없음 |

GPU 결과는 upstream의 합성 수치 fixture 기준이다. 레이어별 실제 커널 선택, DFlash2 pack 통합 동작, 전체 모델 scratch·VRAM 및 성능은 실제 추론 검증에서 판정할 항목이다. [GPU 검사 내역](parity-status.tsv).

최종 P520은 검증 시작과 같은 boot ID였고 운영 A/B 컨테이너 모두 정상 종료 상태였다. 운영 이미지 ID와 DFlash2 bind mount를 확인했다. 양 GPU는 0 MiB / 135 MHz, 설정 150 W / 135–1245 MHz 상태였다. ThinkPad `strata-tunnel.service`는 실행 중이며 18080/18081 loopback 리스너도 확인했다. 해시 검증으로 호스트 파일 캐시가 따뜻해졌으므로 추후 런에서 cold 조건을 별도 계측한다. [P520 최종 상태](final-host.txt).

P520 원본 영수증 30개를 ThinkPad의 `results/raw/stage13-phase0-20261205/receipts/`에 백업하여 SHA-256을 모두 대조했다. [백업 체크섬](p520-receipts.sha256).
