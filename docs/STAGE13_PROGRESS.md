# Stage 13 진행 기록

| Phase | 상태 | 증거 |
|---|---|---|
| 0 | 완료 | `5dc47d841194`, [소스 감사](STAGE13_SOURCE_AUDIT.md), [Phase 0 결과](../artifacts/stage13-results-20261205/summary.md) |
| 1 | 완료 | 두 모델의 P0, U1 이관 및 U2 소스 확인. 공통 개발 기반 0.1.73 + U1 D1/D2/D3. [Phase 1 결과](STAGE13_PHASE1_REPORT.md) |
| 2–7 | 계획 | [Stage 13 계획](STAGE13_PLAN.md) |

P520 운영은 S12-C1T, 두 독립 128K IQ3_XXS 에이전트 구성이다.

- P520 Phase 1 원시 경로는 `~/stage13-phase1-20261205/`다. ThinkPad는
  `results/raw/stage13-phase1-20261205/p520/`에 원시 증거 399개를 검증해 보존했다.
- .73 이관은 S12 d1의 Phase 1 rebased patch와 기존 d2/d3를 사용한다.
  Phase 1에 사용한 binary SHA-256과 patch SHA-256은 [결과 보고서](STAGE13_PHASE1_REPORT.md)에 있다.
- 실행 중인 실험은 없다. Phase 2는 별도 승인 후 착수한다.
