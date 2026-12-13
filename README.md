# 무협 RPG 베타

승인된 7개 원본 설정집을 기준으로 재구축하는 무협 RPG 베타 프로젝트다. 원본 정본은 `docs/canon/`에 보존하며 수정하지 않는다.

## 현재 상태

베타 실행 구조는 로그인·게임 서버 없이 브라우저에서 동작하는 로컬 게임이다. 기존 Python 도메인·정본 규칙·서비스를 Pyodide Web Worker에서 실행하고, 플레이 상태는 기기의 IndexedDB에 자동 저장한다. 세이브 파일은 내보내기/가져오기로 백업하거나 다른 기기로 옮긴다.

- 기존 29개 플레이 패널은 로컬 플레이어 읽기 모델에 연결되어 브라우저에서 초기화·표시된다.
- 구현된 플레이 행동은 로컬 Worker dispatch를 통해 기존 도메인 서비스를 실행한다. 지원하지 않는 행동은 임의 성공 처리하지 않고 거부한다.
- 세계 시계는 플레이어의 명시적 행동으로만 진행한다. 유휴 상태, 페이지 종료 및 오프라인 중에는 진행하지 않는다.
- 세이브 가져오기는 파일 형식·체크섬·정본 버전/해시·내부 상태를 검증한 뒤 적용한다. 실패한 파일은 현재 세션을 덮어쓰지 않는다.
- 정적 배포 산출물은 `dist/`에 생성한다. 정적 호스트는 게임 파일만 전달하며 플레이 상태를 서버에 저장하지 않는다.
- 최신 검증 기준 커밋: [`e3f8899`](https://github.com/eliot6865-cyber/mooheoprpg11446/commit/e3f8899b571bfd00216cf3954fcfb58c69b31bb7). GitHub Actions Tests run [49105201966](https://github.com/eliot6865-cyber/mooheoprpg11446/actions/runs/49105201966)에서 **1,219 passed / 0 failed**. 정적 빌드, JavaScript 문법, Pyodide 엔진, Chromium Worker/IndexedDB/실제 UI, 컨테이너 빌드·시작 및 `/health` smoke test도 통과했다.
- GitHub Pages 무료 정적 사이트는 [https://eliot6865-cyber.github.io/mooheoprpg11446/](https://eliot6865-cyber.github.io/mooheoprpg11446/)에 배포되어 있다. 실제 iPhone Safari 기기 검증은 아직 완료되지 않았다.
- 모바일 viewport 검증은 Chromium 에뮬레이션이며 실제 iPhone Safari 검증이 아니다. 서로 다른 물리 기기 사이의 실제 파일 이동도 아직 확인하지 않았다.
- `playable_beta=false`를 유지한다. 실제 기기 검증과 최종 플레이 점검이 남아 있다.

## 로컬 브라우저 실행

Python 엔진과 정본 manifest를 패키징하고 정적 사이트를 생성한다.

```bash
python3 scripts/build_browser_engine.py
python3 scripts/build_static_site.py
python3 -m http.server 8000 --directory dist
```

브라우저에서 `http://127.0.0.1:8000/`을 연다. Worker/WASM 실행이 필요하므로 `file://`로 직접 열지 않는다.

- 정적 산출물: `dist/index.html`, `dist/static/`
- 동일 기기 자동 저장: 브라우저 IndexedDB
- 백업/기기 이전: 게임 저장 패널의 세이브 파일 내보내기/가져오기
- 세이브 파일은 사용자가 별도 보관해야 한다. 브라우저 데이터 삭제 시 IndexedDB 저장본은 사라질 수 있다.

## 검증

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

브라우저·Pyodide·정적 빌드·컨테이너 smoke test는 GitHub Actions의 `.github/workflows/tests.yml`에서 실행한다.

## 기존 서버 실행 경로

FastAPI/Kakao/SQLite 경로는 기존 구현의 회귀 검증을 위해 보존한다. 로컬 브라우저 베타의 필수 실행 경로는 아니다.

```bash
uvicorn app.main:app --reload
```

## 범위 및 남은 검증

- 정본 규칙과 기존 게임 기능을 유지한다. 승인되지 않은 새 규칙·시스템은 추가하지 않는다.
- 장비 장착 슬롯, 지역 좌표 기반 지도, 별도 명성/제작 데이터 모델처럼 정본 데이터 계약이 없는 표현은 추정하지 않는다.
- 실제 iPhone Safari에서 시작·플레이·새로고침·재접속·세이브 가져오기/내보내기를 확인해야 한다.
- 실제 기기 간 세이브 파일 이동을 확인해야 한다.
- 무료 공개 호스팅은 GitHub Pages를 사용한다. 유료 서비스로 전환하지 않으며, 사용자 승인 없이 호스팅이나 도메인 설정을 변경하지 않는다.
- PR #1은 Draft + Open 상태로 유지한다. 사용자 승인 없이 병합하지 않는다.

## 주요 문서

- [로컬 전환 실행 계획](docs/LOCAL_MIGRATION_EXECUTION_PLAN.md)
- [로컬 실행 및 파일 세이브 아키텍처](docs/LOCAL_SAVE_ARCHITECTURE.md)
- [구현 추적표](docs/IMPLEMENTATION_MAP.md)
- [진행 원장](docs/PROGRESS_LEDGER.md)
- [무료 배포 준비](docs/FREE_DEPLOYMENT_PREPARATION.md)
