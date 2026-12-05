# Stage 13 진행 기록

| Phase | 상태 | 증거 |
|---|---|---|
| 0 | 완료 | `5dc47d841194`, [소스 감사](STAGE13_SOURCE_AUDIT.md), [Phase 0 결과](../artifacts/stage13-results-20261205/summary.md) |
| 1 | 완료 | 두 모델의 P0, U1 이관 및 U2 소스 확인. 공통 개발 기반 0.1.73 + U1 D1/D2/D3. [Phase 1 결과](STAGE13_PHASE1_REPORT.md) |
| 2 | 세부 계획 등록, 실행 승인 대기 | [Phase 2 세부 계획](STAGE13_PHASE2_PLAN.md): M0 → M1/M2/M3 → MV → M4 |
| 3–7 | 계획 | [Stage 13 계획](STAGE13_PLAN.md) |

P520 운영은 S12-C1T, 두 독립 128K IQ3_XXS 에이전트 구성이다.

- P520 Phase 1 원시 경로는 `~/stage13-phase1-20261205/`다. ThinkPad는
  `results/raw/stage13-phase1-20261205/p520/`에 원시 증거 399개를 검증해 보존했다.
- .73 이관은 S12 d1의 Phase 1 rebased patch와 기존 d2/d3를 사용한다.
  Phase 1에 사용한 binary SHA-256과 patch SHA-256은 [결과 보고서](STAGE13_PHASE1_REPORT.md)에 있다.
- 실행 중인 실험은 없다. Phase 2는 별도 승인 후 착수한다.

## 2026-12-05 개발 환경 및 공통 측정 계약 개편

- P520 단독 checkout에서 직접 개발한다. ThinkPad는 SSH/API 클라이언트만 유지한다.
- 사용자 제공 이전 로그: `.work` 34,539 regular files 복사 후 checksum dry-run 차이 없음; `results` 누락 10,293개 이전. 충돌 5개는 `results/thinkpad-conflicts-20261205/`에 별도 보존하고 checksum 비교 차이 없음. 기존 P520 원본과 Phase 0/1 lab 디렉터리는 변경하지 않았다. Phase 1의 이전 ThinkPad 백업은 이제 P520의 동일 repo-relative 경로에도 보존되어 있다. 두 로컬 경로는 별도의 off-host 백업이 아니다.
- P520 CLI 설치 및 Codex ChatGPT 로그인, Git identity, remote HEAD와 push dry-run 확인됨. ThinkPad p520-resume 제거 확인됨. AGY 인증·실제 새 세션과 ThinkPad 폴더 제거는 사용자 현장 확인 항목이다.
- 신규 G-series: Micro, Parity, G1 1회, G2/G3/G4 각 3회. [공통 계약](BENCHMARK_PROTOCOL.md). Phase 0/1 결과는 변경하지 않는다. 본 문서 변경은 GPU 실험이나 Phase 2 실행 승인이 아니다.

## 2026-12-05 Phase 2 세부 계획 등록

- [Phase 2 계획](STAGE13_PHASE2_PLAN.md): G-series 실환경 연동 및 안전 계측부터 시작하여 VRAM scratch, expert cost-aware placement, KV/host/page cache/staging을 검증하고 모델별 memory recipe를 통합한다.
- 문서만 등록했다. 실험, 빌드, 운영 변경, 공식 G-series 장문 추론은 아직 실행하지 않았다. Phase 2 호스트 착수는 별도 승인 필요.

## 2026-12-05 요구사항 개정 — 256K ×2 + Vision

- IQ3_XXS와 IQ3_S 각각 독립 dual 262144 context, INT8, 이미지 인식 필수. CPU vision 우선. 기존 128K S12-C1T 및 Phase 0/1 결과 불변.
- G-series v2 기본 harness (`0dc38f03cf0c`)는 262144/--vision/API images=true를 강제하며 G1–G4 토큰/반복 동일. v1 보존. MV 및 V1–V6/L1–L4 기능 검증 추가, G5 없음.
- 신규 offline tests 작성, P520 실행/실제 tokenizer calibration/dual-ready/Vision/실측은 아직 미검증. 호스트 실행 및 운영 승격 별도 승인.

## 2026-12-06 Decode 목표 개정

- 사용자 지정: IQ3_XXS/IQ3_S 각각 독립 dual-agent G4의 A/B별 유효 중앙값 TG≥50 tok/s (기존 60). PP≥1500, TTFT≤85s, 256K×2, Vision, INT8/DFlash2 및 G-series v2 입력/출력/반복 불변.
- 상위/Phase 2 계획의 목표와 역사적 기준 대비 필요 개선율을 갱신. 중간 TG 탐색 목표 40/45, 기존 도전 목표는 선택적. 완료된 Phase 0/1 및 운영/실측/하네스 변경 없음.
