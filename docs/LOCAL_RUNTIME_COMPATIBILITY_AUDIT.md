# 브라우저 Python 런타임 호환성 감사

기준일: 2026-12-13
기준 커밋: `f3f8e716ac83ceb8afce1aa358df47e74b6ddd64`
범위: 기존 Python 게임 엔진을 브라우저에서 재사용할 수 있는지에 대한 정적 의존성 조사. 실제 브라우저 실행 검증 전까지 채택 확정은 아니다.

## 확인된 사실

- 프로젝트는 Python 3.11+, Pydantic 2를 사용한다. FastAPI/Uvicorn은 서버 진입점의 의존성이다.
- `app/domain/models.py`는 약 140 KB의 Pydantic 도메인 모델이며, `app/domain/life_models.py`와 `app/domain/npc_models.py`도 Pydantic 모델을 사용한다.
- 게임 규칙/서비스 코드에는 `decimal`, `heapq`, `hashlib`, `secrets`, `uuid` 및 프로젝트 내부 모듈이 사용된다.
- `app/main.py`는 FastAPI, HTTP Request/Response, StaticFiles, 환경변수, Kakao 인증, 계정 세션을 조립하는 서버 전용 진입점이다. 브라우저 게임 엔진에서 import하지 않는 것이 맞다.
- `app/services/account_runtime.py`는 `threading.RLock`, `TemporaryDirectory`, 서버 SQLite 파일, 인증 계정 ID를 결합한다. 로컬 브라우저 런타임에서 재사용하지 않고 대체할 경계다.
- `app/services/session.py`는 핵심 GameSession 상태 전이와 세계 시계/읽기 모델을 포함하지만, `threading.RLock`을 만들고 서버 SQLite persistence 모듈을 import한다. 핵심 재사용 후보이나 브라우저 단일 스레드 실행 경계와 저장 어댑터를 분리해야 한다.
- `app/services/persistence.py`는 Python `sqlite3` 및 서버 파일 경로를 사용한다. 브라우저의 영속 저장소로 그대로 사용할 수 있다고 가정하지 않는다.
- `app/static/index.html`과 `app/static/app.js`는 기존 29개 UI 패널을 포함하지만 헤더에 API 연결 및 Kakao 로그인/로그아웃 상태를 노출한다.

## Pyodide 관련 공식 호환성 근거

공식 Pyodide 패키지 목록에는 `pydantic` 및 `pydantic_core`가 포함되어 있다. 따라서 Pydantic 도메인 모델을 유지하는 경로를 기술적으로 시험할 수 있다.

공식 호환성 문서는 대부분의 Python 표준 라이브러리를 지원하지만 `threading`과 `multiprocessing`은 브라우저 WebAssembly 환경에서 기능하지 않는다고 명시한다. 현재 세션 계층의 `RLock`은 직접적인 호환성 차단 요소다. 단일 Worker의 직렬 실행을 전제로 잠금 제거/대체를 별도 검증해야 하며, 서버 런타임의 동시성 보호를 약화시키면 안 된다.

Pyodide 314.0.0 변경 기록은 `sqlite3`가 기본 배포에 다시 포함되었다고 설명한다. 하지만 브라우저 내 Python 가상 파일시스템의 SQLite 파일이 페이지 재시작 후 영속적이라고 가정할 수 없다. 사용자 기기 저장은 브라우저 영속 저장소와의 명시적 연동 및 재시작 테스트가 필요하다.

공식 근거:
- https://pyodide.org/en/stable/usage/packages-in-pyodide.html
- https://pyodide.org/en/stable/usage/wasm-constraints.html
- https://pyodide.org/en/stable/project/changelog.html

## 기술 판단

현재 자료만으로는 Python 엔진을 전면 JavaScript로 재작성할 이유가 없다. Pydantic과 주요 Python 계산 의존성이 Pyodide 패키지 목록에 있으므로, 기존 Python 도메인/규칙/서비스를 재사용하는 Pyodide 기술 검증을 먼저 수행하는 것이 코드 보존 위험이 가장 낮은 후보이다.

다만 Pyodide 채택을 확정하지 않는다. 아래의 실제 검증을 통과해야 한다.
1. 프로젝트 도메인 모델 전체 또는 대표 복합 GameState가 브라우저 Pyodide에서 import/검증된다.
2. 정본 달력, Decimal 계산, 주사위, 초기 캠페인 생성, 대표 전투 전이가 CPython 테스트와 동일한 결과를 낸다.
3. `threading.RLock` 의존성을 브라우저 전용 직렬 실행 모델로 대체해도 서버 테스트와 서버 동시성 안전성이 유지된다.
4. FastAPI, Kakao, 계정 런타임, 서버 파일 경로가 브라우저 엔진 import 그래프에서 제외된다.
5. 브라우저 저장소 어댑터가 페이지 재시작 및 파일 내보내기/가져오기 후에도 동일한 GameState를 복원한다.
6. Chrome/Safari 계열 모바일 브라우저에서 메모리·초기 로딩·실행 시간이 베타 플레이에 적합하다.

## 다음 기술 검증 작업

- 순수 도메인/규칙/서비스 import 경로와 서버 전용 import 경로를 분리한다.
- 기존 GameSession의 상태 전이 계약은 보존하고, 잠금과 저장 어댑터를 주입 가능하게 분리하는 최소 변경안을 시험한다.
- Pyodide Worker에서 Pydantic, 정본 모델, 핵심 판정의 최소 종단 시나리오를 실행한다.
- 성공/실패와 무관하게 원래 CPython 전체 테스트를 계속 기준선으로 유지한다.

이 문서는 실행 전략의 기술 조사이며, 새로운 게임 기능·규칙을 추가하거나 Pyodide를 최종 제품 기술로 승인하는 문서가 아니다.


## 기술 검증 결과 (2026-12-13)

자동화된 Node/Emscripten smoke test에서 기존 `app/**/*.py` 소스 전체를 Pyodide 가상 파일시스템에 적재한 뒤 Pydantic 기반 `GameState`와 `GameSession`을 import했다. 정본 세계 시계를 1시진 진행해 tick 0→1이 정상 실행되는 것을 확인했다. 환경은 Pyodide 314.0.8 / Python 3.14.2 / `sys.platform=emscripten` / Pydantic 2.12.5다.

GitHub Actions run `49068556694`, commit `b2049d8fa3e354013ef179709e9addede762ef25`: **1,206 passed / 0 failed**, Pyodide smoke, 기존 브라우저 JS 문법, Docker build 및 컨테이너 `/health` 검증 통과.

이 결과로 기존 Python 도메인 모델과 GameSession/세계 시계의 WASM 실행 가능성은 확인했다. 다만 Node의 Emscripten smoke는 실제 브라우저 Worker/IndexedDB 검증을 대체하지 않는다. Pyodide를 최종 런타임으로 확정하기 전 브라우저 Worker, 브라우저 저장 어댑터, 세이브 파일 교환, iOS Safari/Chrome 계열 성능 및 종단 동등성 테스트를 통과해야 한다.


## 2026-12-13 Worker 및 로컬 세이브 검증 결과

Node/Emscripten 기반 Pyodide smoke test가 기존 Python 엔진의 첫 캠페인 생성 초안, 정본 초기 세계 구성, 플레이어 읽기 모델, 이후 세계 시계 진행을 실행한다. 같은 런타임에서 로컬 SaveRecord 생성 및 현재 규칙 메타데이터를 이용한 복원도 통과했다.

브라우저 정적 자산 패키저는 기존 Python 소스 56개를 복사하고, 정본 7개 문서와 승인 부록의 내용을 파일 경로·NUL 구분자와 함께 SHA-256 해시로 manifest에 기록한다. Worker는 manifest의 버전/해시를 로컬 세이브 검증에 사용한다.

세이브 파일 v1은 SHA-256 체크섬을 확인한 뒤 Pydantic SaveRecord/GameState 검증을 수행한다. 로컬 파일은 미검증 상태로 유지하며, 외부 검증 서명이나 온라인 치트 방지를 보장하지 않는다. IndexedDB 어댑터의 저장 후 닫기·재열기 테스트도 통과했다.

CI run `49069628443`, commit `ba4d1882703b174786f7b8dcd7b06384762c6578`: **1,212 passed / 0 failed**. 이는 Node의 Emscripten smoke와 IndexedDB test-double 검증이다. 실제 브라우저 전용 Worker에서의 네트워크/정적 자산 적재, IndexedDB 실제 브라우저 구현, 모바일 Safari 및 전체 UI 연결은 별도 검증이 필요하다.
