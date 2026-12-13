# 무협 RPG 베타

승인된 7개 원본 설정집을 기준으로 재구축하는 무협 RPG 베타 프로젝트다.

## 원본 기준 문서

원본은 `docs/canon/`에 보존한다. 원본 문서는 수정하지 않으며 승인된 추가사항은 별도 문서로 관리한다.

## 현재 상태

베타의 최종 실행 목표는 회원가입·로그인·게임 서버 없이 브라우저에서 실행되는 로컬 게임이다. 기존 Python 도메인·정본 규칙·서비스를 Pyodide Web Worker에서 재사용하고, 게임 상태는 플레이어 기기의 IndexedDB에 자동 저장한다. 세이브 파일은 내보내기/가져오기로 다른 기기에 이전한다.

- 기존 29개 플레이 패널이 로컬 Worker 읽기 모델/행동 경로에 연결되어 있으며, UI는 서버 API나 계정 인증 endpoint를 호출하지 않는다.
- 세계 시계는 플레이어의 명시적 게임 행동으로만 진행한다. 유휴 상태 또는 게임 종료 중에는 NPC·세계 시간이 진행하지 않는다.
- 세이브 파일은 형식·체크섬·정본 규칙 버전/해시·내부 상태를 검증한 뒤 적용한다. 잘못된 파일은 현재 세션을 덮어쓰지 않는다.
- 정적 배포 산출물은 `dist/`에 생성하며, 정적 호스트는 게임 파일 전달만 담당한다. 플레이 상태를 서버에 저장하지 않는다.
- 최신 CI run `49077301483`: **1,214 passed / 0 failed**. Pyodide, 실제 Chromium Worker/IndexedDB, 29개 UI, 오프라인 시간 정지, 세이브 파일 이전, 프로젝트 하위 경로 정적 실행, 375/390/430px 모바일 viewport, Docker build/health 검증을 통과했다.
- 실제 iPhone Safari 기기 테스트와 사용자가 선택한 공개 주소에서의 배포 검증은 남아 있으므로 현재 `playable_beta=false`다. Chromium 에뮬레이션을 실제 iPhone 테스트로 간주하지 않는다.

## 로컬 브라우저 실행 및 정적 빌드

Python 엔진과 정본 manifest를 패키징한 뒤 정적 사이트를 생성한다.

```bash
python3 scripts/build_browser_engine.py
python3 scripts/build_static_site.py
python3 -m http.server 8000 --directory dist
```

브라우저에서 `http://127.0.0.1:8000/`을 연다. Worker/WASM 실행이 필요하므로 `file://`로 직접 열지 않는다.

- 정적 산출물: `dist/index.html`, `dist/static/`
- 동일 기기 저장: 브라우저 IndexedDB 자동 저장
- 백업/기기 이전: 게임 저장 패널에서 세이브 파일 내보내기/가져오기
- 게임 종료 중 세계 시간: 정지
- 공식 배포 후보: 공개 저장소용 GitHub Pages 무료 정적 호스팅. 빌드와 프로젝트 하위 경로 동작은 CI에서 검증했지만 실제 Pages 설정/공개 배포는 하지 않았다. 공개 배포 및 주소 선택은 사용자 결정 사항이다.

상세 기준:
- 통합 10단계 실행 계획: [로컬 전환 실행 계획](docs/LOCAL_MIGRATION_EXECUTION_PLAN.md)
- 로컬 세이브 계약: [로컬 실행 및 파일 세이브 아키텍처](docs/LOCAL_SAVE_ARCHITECTURE.md)
- 무료 정적/컨테이너 배포 검토: [무료 배포 준비](docs/FREE_DEPLOYMENT_PREPARATION.md)
- 진행 증거: [진행 원장](docs/PROGRESS_LEDGER.md)

## 기존 서버 실행 경로 (보존·회귀 검증용)

기존 FastAPI/Kakao/SQLite 실행 경로는 대체 및 회귀 검증을 위해 보존한다. 최종 로컬 브라우저 베타의 필수 실행 경로가 아니다.

Python 3.11 이상:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
uvicorn app.main:app --reload
```

- 서비스 확인: `GET /`
- 프로세스 상태 확인: `GET /health`

## 테스트

```bash
pytest
```

## 개발 원칙

- 승인된 규칙만 구현한다.
- 원본에 없는 게임 규칙·수치·기능을 임의로 추가하지 않는다.
- 실제 외부 검증기 미연결 상태를 명확히 표시한다.
- 무료 도구만 사용하며 유료 서비스는 사전 승인 없이 사용하지 않는다.
- PR #1은 Draft 상태로 유지하며 사용자 승인 없이 병합하지 않는다.

진행 현황: [docs/REBUILD_STATUS.md](docs/REBUILD_STATUS.md)

구현 추적: [docs/IMPLEMENTATION_MAP.md](docs/IMPLEMENTATION_MAP.md)


## 기존 서버 기반 계정 저장 경로 (보존·회귀 검증용)

- Docker 컨테이너는 python -m app.services.runtime 감독자를 사용한다. 시작 전 및 기본 300초마다 별도 Python sidecar 프로세스가 같은 영속 SQLite 볼륨의 최신 미검증 저장본을 검사한다. 실행 실패 시 저장본을 활성화하지 않고 다음 주기에 재시도한다.

- Kakao 인증 계정별 게임 세션은 SQLite 파일(`WUXIA_SAVE_DB_PATH`, 기본값 `data/wuxia_saves.sqlite3`)에 자동 저장한다.
- 캐릭터 생성과 세계 시계 진행은 저장 성공 후에만 세션 상태를 반영한다.
- 외부 검증기가 연결되기 전까지 새 저장본은 미검증이며 재시작 후 활성화하지 않는다. 검증 통과 저장본은 WUXIA_RULES_HASH와 버전이 일치할 때만 활성화한다.
- 운영 환경은 영속 쓰기 디스크와 단일 worker를 사용해야 한다. 무료 호스팅의 임시 디스크는 저장 지속성을 보장하지 않는다.


NPC 혼인 의사 판단은 월드 시계에서 각 당사자가 독립적으로 결정하며, 양측의 동의가 모두 있을 때만 혼인 목표가 생성된다. 호감도만으로 동의를 추정하지 않는다.

기존 서버 기반 범용 컨테이너/SQLite 운영 조건은 [무료 배포 준비](docs/FREE_DEPLOYMENT_PREPARATION.md)에 보존한다. 로컬 브라우저 베타는 서버 측 플레이 저장소를 사용하지 않는다.


최신 CI run 48992755342: **993 passed / 0 failed**. 브라우저 JavaScript 문법 검사, Docker 이미지 빌드, 컨테이너 /health smoke test 통과. 최신 관리 진행률은 docs/PROGRESS_LEDGER.md의 **83.3%**를 참고한다.


2026-12-13 최신 CI run 48993450791: **995 passed / 0 failed**. NPC 서신 도착 provenance, 플레이어 서신 이력의 개인정보 범위, 27번 패널 연결을 검증했다. Browser JavaScript syntax, Docker build, container /health smoke test 통과. 최신 관리 진행률은 docs/PROGRESS_LEDGER.md의 **83.5%**다.


2026-12-13 최신 CI run 48993701473: **997 passed / 0 failed**. 공개 인물·은원·세력 도감의 개인정보/기밀 필터링, JavaScript syntax, Docker build, container /health smoke test 통과. 관리 진행률은 docs/PROGRESS_LEDGER.md의 **83.7%**다.


2026-12-13 최신 CI run 48993960883: **998 passed / 0 failed**. NPC 퀘스트 이동 완료와 검증 저장본 attestation/새 런타임 자동 복원을 하나의 종단 시나리오로 통합 검증했다. Docker build 및 container /health smoke test 통과. 관리 진행률은 docs/PROGRESS_LEDGER.md의 **83.9%**다.


2026-12-13 최신 CI run 48994570228: **1000 passed / 0 failed**. 플레이어 범위 전투 준비 패널의 상대 정보 비공개 검증까지 통과했다. Browser JavaScript syntax, Docker build, container /health smoke test 통과. 관리 진행률은 docs/PROGRESS_LEDGER.md의 **84.0%**다.


2026-12-13 최신 CI run 48994838200: **1001 passed / 0 failed**. 세계 현황 패널의 공개 정보 집계와 비공개 정보 제외, JS syntax, Docker build, container /health smoke test 통과. 최신 관리 진행률 docs/PROGRESS_LEDGER.md: **84.1%**.

## 2026-12-13 1대2 다수 전투 구현 검증

- GitHub Actions run 48998235350 / commit 242b59537b4f46440b7a6fa95d04da4e92353af9: **1022 passed / 0 failed**; browser JavaScript syntax, Docker image build, container startup and /health smoke test all passed.
- 1대2 개별 전투는 통합 검증 완료. 1대3+ 집단 행동과 기타 베타 차단 항목은 여전히 미완료.

## 2026-12-13 다수 전투 통합 검증

- GitHub Actions run 48999175030 / commit acc574d1e3a23581300e1bf5f7651be737e572df: **1027 passed / 0 failed**; browser JavaScript syntax, Docker image build, container startup and /health smoke test passed.
- 1대2 개별 처리와 1대3+ 전술 집단 분류/initiative block/읽기 모델은 구현·검증 중. 집단 행동 원장 교차 검증, 부상/상태 수명주기, 기타 베타 차단 항목은 미완료.

## 2026-12-13 전술 집단 행동 블록 검증

- GitHub Actions run 48999651751 / commit ab135fe37a9c9a7323a417568846d184125fc545: **1029 passed / 0 failed**; browser JavaScript syntax, Docker image build, container startup and /health smoke test passed.
- 집단은 단일 합산 피해가 아니라 구성원별 행동을 유지하는 연속 전술 블록으로 처리한다.


## 2026-12-13 최신 상태 정정

- 최신 관리 진행률: docs/PROGRESS_LEDGER.md 기준 **86.0%**.
- 다수 전투(1대2 개별 처리, 1대3 이상 핵심 적 개별/일반 적 집단, 구성원별 개별 공격, 방어 응답 대기, 상세 로그/집단 요약)와 실제 전투 원장 기반 퀘스트 기여도 자동 산정이 구현·검증됐다.
- GitHub Actions run 49001185240 / commit b045701435e0503d3dce69cc9d7aaecae8ac95c0: **1,030 passed / 0 failed**; Browser JavaScript syntax, Docker build, container startup, /health smoke test 통과.
- readiness API 및 진행/전투 문서를 최신 구현 상태에 맞춰 정정했다.
- 남은 차단: 부상·상태 이상 전체 수명주기, 막기·흘리기·반격의 실제 초식 연결, NPC 범용 목표 매핑, 잔여 UI/도감/이미지/인벤토리 상호작용, 외부 운영 환경에서의 검증·영속 저장·백업/복원.
- 무료 호스팅 후보 재검토 결과, 영속 디스크가 없거나 결제 수단/유료 저장/production 제한이 있는 후보뿐이라 사용자 0원 조건을 안전하게 충족하는 호스팅은 아직 확인되지 않았다. 상세 근거는 docs/FREE_DEPLOYMENT_PREPARATION.md 참조.
- playable_beta=false. PR #1 Draft + Open 유지, 사용자 승인 없이 병합/공개 배포하지 않는다.


2026-12-13 부상 판정 1차 연결 CI run 49005565320: **1,058 passed / 0 failed**. 플레이어/NPC 간 실제 전투 피해에 서버 권위 부상 D100, 부위 D100, 반복 부위 악화 및 심각 부위 전투 불능 판정을 연결했다. 브라우저 JavaScript syntax, Docker build, container startup, /health smoke test 통과. 세부 규칙은 docs/INJURY_IMPLEMENTATION.md, 진행률은 docs/PROGRESS_LEDGER.md 기준 **86.1%**다. 부위별 능력치 효과, 출혈·내상·장기 손상, 시진별 악화, 치료 수단/API/UI, NPC-NPC 전체 피해 경로는 미완료이며 playable_beta=false를 유지한다.


2026-12-13 부상 능력치 효과 1차 연결 CI run 49005977334: **1,062 passed / 0 failed**. 활성 부상의 AGI/SENSE/DUR 페널티를 명중·회피·방어 계산에 연결했으며, 회복 부상은 자동 제외한다. 팔 부상 STR 페널티는 현행 피해 공식에 STR 의존성이 없어 기록만 유지한다. 최신 관리 진행률 docs/PROGRESS_LEDGER.md: **86.2%**. 부상·상태 전체 수명주기 및 치료 종단 연결은 여전히 미완료, playable_beta=false.


2026-12-13 구조화 상태 이상 전투 효과 CI run 49006582211: **1,066 passed / 0 failed**. 상태 이상이 명시한 능력치 페널티, 행동별 AP 추가 비용, 공격/능동 방어 MP 비용 증가를 실제 전투 계산에 연결했다. 최신 관리 진행률 docs/PROGRESS_LEDGER.md: **86.3%**. 부상 치료 도구/API/UI, 부위별 STR 피해 반영, NPC-NPC 전체 피해 경로 등은 여전히 미완료, playable_beta=false.


## 2026-12-13 최신 개발 상태

- 진행 원장: docs/PROGRESS_LEDGER.md 기준 **90.8%** (단계별 100/95/95/91/99/99/96/76/90/67).
- 최신 기능 검증: GitHub Actions run 49065836406 / commit 9e6af27588f30e8449c598d5783a0683f5689f62: **1,198 passed / 0 failed**. Browser JavaScript syntax, Docker build, container startup, /health smoke test 통과.
- NPC 집단의 마지막 행동 가능 생존자 후퇴, 퀘스트 참여자별 기한 만료, NPC의 실전 무공/초식 숙련 및 실전 통찰 XP를 연결했다.
- NPC 성격 기반 장기 목표/자율 수련, 남은 도감·UI·이미지·인벤토리 상호작용, 무료 영속 호스팅 확정 및 실제 외부 운영 검증은 미완료다.
- 비용 0원 원칙, 사용자 도메인 선택 원칙을 유지한다. PR #1은 Draft + Open이며 병합/공개 배포하지 않는다. playable_beta=false.


### 2026-12-13 NPC 자율 수련 추가

- NPC 실전 행동으로 무공·초식 숙련과 실전 통찰 XP를 획득한다. 전투 종료 후에는 명시된 재능/무공 성장 자료를 근거로 한 번의 자율 수련 목표·일정을 생성하고, 기존 플레이어 수련의 재능별 XP 및 D100 품질 구간을 재사용한다.
- 최신 CI run 49066231625 / commit c53807db13031db80710c0c058194f577318678d: **1,199 passed / 0 failed**. Browser JavaScript syntax, Docker build, container startup, /health smoke test 통과.
- 진행 원장 docs/PROGRESS_LEDGER.md: **90.9%** (단계별 100/95/95/92/99/99/96/76/90/67). NPC 성격 기반 장기 목표와 수련 외 장기 목표는 미완료다.


### 2026-12-13 인벤토리 증여 UI 연결

- 인벤토리 패널에서 주인공이 직접 소유·보유하고 같은 장소에 있는 물품 전체 수량을 같은 장소 NPC에게 증여할 수 있다. 서버는 인증 세션, 소유/보유, 동일 위치, 세계 시계를 검증한다.
- 최신 CI run 49066701548 / commit 33b16c5423859b536a33e220654fc7b52b665670: **1,202 passed / 0 failed**. Browser JavaScript syntax, Docker build, container startup, /health smoke test 통과.
- 진행 원장 docs/PROGRESS_LEDGER.md: **91.0%** (단계별 100/95/95/92/99/99/96/77/90/67). 장비 장착/해제, 지도·이미지, 추가 도감/상호작용, 무료 영속 호스팅 확정 및 실제 외부 운영 검증은 미완료다.


## 2026-12-13 로컬 실행·파일 세이브 전환 결정

- 사용자 승인에 따라 베타 플레이 구조를 계정·서버 저장 중심에서 기기 로컬 실행 및 수동 세이브 파일 내보내기/가져오기 방식으로 전환한다.
- 세계 시간은 활성 플레이 세션 중에만 흐르며, 종료·중단 중 오프라인 시간은 반영하지 않는다.
- 무료 정적 호스팅은 게임 파일 전달만 담당하며 플레이 세이브의 권위 저장소가 되지 않는다.
- 기존 정본 규칙과 게임 기능은 유지한다. Python 서버 권위 로직의 브라우저 실행 계층 이전이 필요하므로 현재 구현 완료를 의미하지 않는다.
- 설계 및 완료 기준: [로컬 실행 및 파일 세이브 아키텍처](docs/LOCAL_SAVE_ARCHITECTURE.md).
- 현재 코드에는 Kakao 인증, FastAPI 서버 권위 API, 계정별 SQLite 저장이 남아 있다. 단계적 이전과 회귀 테스트가 끝나기 전까지 로컬 전용 베타로 표시하지 않는다.

- 브라우저 엔진 정적 파일 생성: `python3 scripts/build_browser_engine.py` (기존 Python 엔진 소스 및 정본 해시 manifest 생성)
- 로컬 Pyodide Worker/IndexedDB/세이브 파일 기반층이 구현·CI 검증 중이다. 기존 29개 UI와 전체 행동은 아직 로컬 엔진에 연결되지 않았으며, 현재 서버 경로를 삭제하거나 베타 완성으로 간주하지 않는다.
