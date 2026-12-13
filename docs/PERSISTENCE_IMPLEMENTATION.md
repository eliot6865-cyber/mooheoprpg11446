# 저장소 구현 상태

## 구현 범위

`app/services/persistence.py`의 `SQLiteSaveStore`는 Python 표준 라이브러리 SQLite를 사용해 전체 `SaveRecord` 스냅샷을 계정 namespace별로 저장한다.

- `(account_id, save_id)` 복합 기본키로 계정 간 ID 공간을 분리한다.
- 저장은 `BEGIN IMMEDIATE` 트랜잭션으로 수행한다.
- 매 작업마다 연결을 열고 닫는 파일 기반 저장소이므로 `:memory:` 같은 임시 DB 경로는 명시적으로 거부한다.
- 동일 계정의 기존 save_id 덮어쓰기를 거부한다(append-only).
- parent_save_id와 rollback_save_id는 같은 account_id 안의 기존 저장본을 참조해야 한다. 자기 자신을 부모 또는 롤백 대상으로 참조할 수 없다.
- load는 전체 SaveRecord를 복원해 반환하고, list_saves는 해당 계정의 저장본만 반환한다.
- 물품 수치 무게는 Decimal로 저장/복원되어 JSON 왕복 중에도 수치 타입이 유지된다.
- save_id는 호출자가 제공한다. 자동 발급하지 않는다.
- 검증 상태는 승인된 B방식 값으로 제한하며, 검증 통과/거부 상태에는 규칙 해시·검증기 버전·실행 ID·검증 시각이 필요하다. 롤백 완료에는 rollback_save_id가 필요하다.

## 아직 연결되지 않은 기능과 안전 경계

- account_id는 인증된 계정 식별자를 호출자가 전달해야 한다. 이 저장소 자체는 로그인·인증·권한 검증을 수행하지 않는다.
- 외부 검증기를 실행하지 않으며 validation_result를 승격하거나 조작하지 않는다.
- load는 저장 스냅샷을 반환할 뿐 현재 게임 상태로 활성화하지 않는다.
- 검증 통과가 확인되지 않은 저장본을 복원 대상으로 활성화하는 기능은 구현하지 않았다.
- 실제 롤백은 검증된 전체 저장본을 활성화하는 절차와 원자적 런타임 상태 교체가 연결되어야 하므로 보류한다.
- 파일 경로, 백업 정책, 외부 검증기 연결, 계정 인증 방식은 제품 배포 설계에서 확정해야 한다.

## 테스트

`tests/test_persistence.py`는 전체 SaveRecord 왕복, 계정별 분리, append-only, 부모/롤백 참조 무결성, 타 계정 조회 차단을 다룬다. 테스트 코드는 추가했으나 최신 전체 테스트 실행은 미확인이다.


## 검증 저장본 복원 게이트 (2026-12-11)

- `restore_verified_game_state`는 계정별 SQLite 저장본 중 외부 검증 결과가 `검증 통과`인 저장본만 반환한다.
- 규칙 버전, 세계관 버전, 규칙 해시를 현재 활성 값과 비교하고 선택적으로 검증기 버전도 비교한다.
- 검증 대기/미검증/미연결/거부 저장본이나 버전·해시가 다른 저장본은 복원하지 않는다.
- 함수는 깊은 복사한 GameState를 반환할 뿐 실행 중인 세션을 교체하지 않는다. 실제 런타임 상태 교체는 상위 세션 관리자에서 원자적으로 수행해야 한다.
- 외부 검증기를 실제 실행하거나 검증 상태를 승격시키는 기능은 아니다.


## 세션 저장 연동 (2026-12-12)

- `GameSession.save_snapshot`은 세션 lock 안에서 현재 GameState의 깊은 검증 스냅샷과 저장 요청의 상태가 정확히 일치하는지 확인한 뒤 SQLite append-only 저장소에 기록한다.
- 다른 시점의 상태를 현재 세션의 저장본으로 저장하는 것을 차단한다. 저장 메타데이터와 외부 검증 결과는 호출자가 제공하며, 세션/저장소가 외부 검증을 가장하거나 검증 상태를 승격하지 않는다.
- 2026-12-12 CI: 384 passed, 0 failed, warning 1.


## 최신 세션 저장 검증

- `GameSession.save_snapshot`은 현재 세션의 잠금된 스냅샷과 저장 요청 상태가 완전히 동일한지 검증한 뒤 `SQLiteSaveStore.save`를 호출한다.
- 저장 메타데이터/외부 검증 결과는 호출자가 제공하며, 세션 계층은 외부 검증기를 대신 실행하지 않는다.
- 최신 전체 CI: 387 passed, 0 failed, warning 1.


## Canonical unverified snapshot construction

- `create_unverified_save_record` builds a SaveRecord from a validated GameState and caller-supplied save ID, version, creation timestamp, rule/world versions, and optional parent/change summary.
- The helper derives only the canonical in-game timestamp from the existing world-clock formatter, deep-copies the state, and sets `validation_result="미검증"`.
- It does not generate IDs, infer version values, supply a rules hash, or claim an external validator result.
- The helper is exported through `app.services` and covered by tests for timestamp consistency, detached state, and invalid input rejection.


## Latest snapshot lookup

- `SQLiteSaveStore.latest_save(account_id)` returns the last appended snapshot within that account namespace, or `None` when the account has no saves.
- The lookup is read-only and does not activate or validate the snapshot.
- Tests confirm insertion ordering, account isolation, and the empty-account result.

- The save builder revalidates the mutable GameState instance before copying it, so post-construction in-memory mutation cannot bypass the canonical model checks.
- `restore_verified_save_record` validates a detached SaveRecord directly; the store-loading wrapper delegates to this same gate.


## Authenticated account autosave integration (2026-12-12)

- The application configures a persistent file-backed SQLite database at `WUXIA_SAVE_DB_PATH`, defaulting to `data/wuxia_saves.sqlite3`.
- Authenticated `GameSession` instances receive the shared `SQLiteSaveStore` and a server-side snapshot factory. Every successful committed session transition (including first campaign creation and canonical world-time advancement) is appended before the in-memory state is replaced.
- Save IDs are UUIDv4; versions increase per account; each snapshot links to the preceding snapshot with `parent_save_id`. Every automatic snapshot is explicitly `미검증`; no application code can promote it.
- A process restart that finds a prior account snapshot refuses to create an empty session or activate the unverified state. The API returns HTTP 503 until a verified restoration path is available. This prevents silent loss/overwrite and prevents unverified state activation.
- This is durable local persistence, not a complete recovery workflow. Production deployment must provide persistent writable storage and a single application worker/process until a shared concurrency model is implemented. Ephemeral hosting disks do not provide durability.
- The external validator, verified save activation, and rollback remain open blockers.
- Regression coverage: `tests/test_account_runtime.py`, campaign API tests, and session/persistence suites.

## 인증 계정 저장본 메타데이터 조회 (2026-12-12)

- `AccountSessionRegistry.list_save_summaries`는 서명된 카카오 계정 namespace에 속한 저장본의 ID·버전·생성 시각·게임 시각·부모 링크·규칙/세계 버전·검증 메타데이터만 반환한다. 전체 GameState 스냅샷은 반환하지 않는다.
- 인증된 `GET /api/v1/player/saves`는 계정별 저장 목록을 읽기 전용으로 제공하며, 런타임 세션을 생성하거나 저장본을 복원/활성화하지 않는다. 따라서 재시작 후 미검증 저장본이 있는 경우에도 저장 UI에서 현재 검증 상태를 확인할 수 있다.
- 저장 UI는 17번 패널에 연결되며 `미검증` 등 실제 기록된 검증 상태와 복원/활성화 미연결 사유를 표시한다. 복원·롤백 버튼이나 성공 상태를 가장하지 않는다.
- 계정 간 조회 격리, 스냅샷 본문 미노출, 재시작 이후 조회, 인증 필요 및 복원 게이트 유지 테스트를 추가했다.


## 퀘스트 증거 provenance 저장·복원 검증 (2026-12-12)

- `EventRecord.quest_id` 및 `EventRecord.actor_id`는 기존 전체 GameState 스냅샷과 함께 직렬화된다.
- 검증 통과 메타데이터가 있는 SQLite 저장본에서 퀘스트 사건 provenance를 저장한 뒤 `restore_verified_game_state`를 거쳐 복원해도 두 필드와 전체 상태가 동일함을 회귀 테스트로 확인했다.
- CI run `48987307046`: 962 passed, 0 failed.

## 2026-12-12 검증 저장본 활성화 및 롤백 연결

- `AccountSessionRegistry.get_or_create`는 최신 저장본이 `검증 통과` 또는 `롤백 완료`이고, 서버의 활성 규칙 버전·월드 버전·규칙 해시·선택적 검증기 버전과 일치할 때만 자동 복원한다. 최신 저장본이 미검증이거나 규칙 해시가 설정되지 않았으면 과거 저장본으로 조용히 후퇴하지 않고 활성화를 차단한다.
- 명시적 저장본 활성화는 인증된 계정의 정확한 `save_id`를 읽어 `restore_verified_save_record` 검증을 통과한 상태만 세션에 적용한다.
- 롤백은 대상 저장본의 검증을 다시 확인하고, 대상의 검증 메타데이터와 동일한 상태를 담은 새 `롤백 완료` SaveRecord를 추가한다. 새 기록은 직전 최신 저장본을 parent로, 선택한 검증 저장본을 `rollback_save_id`로 참조한다.
- 롤백 기록을 SQLite에 append한 다음에만 메모리 세션을 교체한다. 저장 실패 시 기존 세션 상태는 유지된다. 롤백 기록은 이후 재시작 시에도 검증된 복원 대상으로 사용할 수 있다.
- 인증 API: `POST /api/v1/player/saves/{save_id}/restore`, `POST /api/v1/player/saves/{save_id}/rollback`. 클라이언트는 계정 ID, 규칙 해시, 검증기 버전, 검증 결과를 지정할 수 없다.
- 저장 UI는 `검증 통과` 또는 `롤백 완료` 상태의 저장본에만 활성화/롤백 동작을 표시하고, 롤백 전 확인을 요구한다.
- 서버 설정: `WUXIA_RULE_VERSION`(기본 `1.1`), `WUXIA_WORLD_VERSION`(기본 `2.0`), `WUXIA_RULES_HASH`(필수), `WUXIA_VALIDATOR_VERSION`(선택). `WUXIA_RULES_HASH`가 없으면 검증 저장본 활성화 및 롤백을 차단한다.
- 외부 검증기의 실제 실행·서명/결과 제출 연결은 아직 미완료다. 현재 구현은 외부 검증기가 append-only 저장소에 기록한 검증 결과를 안전하게 활성화·롤백하는 런타임 경로다. 외부 검증기를 연결하기 전까지 미검증 저장본은 계속 비활성 상태다.
- CI run `48989704329` / commit `b485e46cdf6a6683aaa8429710d7fb5c6ea75a67`: **972 passed / 0 failed**, 브라우저 JavaScript 문법 검사 통과.


## 정본 해시 및 외부 검증기 버전 고정 (2026-12-12)

- `app.services.canonical_rules_hash.compute_canonical_rules_hash`는 7개 원본 설정집과 승인 추가 명세를 파일 경로·내용 순서로 SHA-256 해시한다. `python -m app.services.canonical_rules_hash`로 값을 확인할 수 있다.
- 운영 앱은 시작 시 해시를 자동 계산한다. 선택적으로 지정한 `WUXIA_RULES_HASH`가 계산값과 다르면 시작을 거부한다.
- `WUXIA_VALIDATOR_VERSION`은 verified save activation/rollback을 허용하기 위해 필수다. 해시와 검증기 버전이 모두 일치해야 한다.
- 외부 검증기 자체 및 attestation 제출은 미연결 상태다. 검증기 버전을 환경 변수로 지정하는 것만으로 검증 결과가 만들어지지는 않는다.


## 별도 프로세스 저장 검증 sidecar (2026-12-12)

- `app.services.save_validator`는 플레이어 요청 처리와 분리된 CLI 프로세스다. 최신 계정 저장본만 검증하고, 과거 저장본을 늦게 검증하는 경우는 거부한다.
- GameState 전체 Pydantic 재검증, 정본 7개 원본 설정집+승인 추가 명세의 SHA-256 해시, 규칙/월드 버전, parent save 참조와 버전 순서를 확인한다.
- 검증 결과는 기존 저장본을 수정하지 않고 새 SaveRecord(`검증 통과`)로 append한다. 새 기록은 검증 대상 저장본을 parent로 보유하며, `WUXIA_VALIDATOR_VERSION`과 실행 ID/검증 시각을 기록한다.
- `--all-latest`는 저장 이력이 있는 모든 계정의 최신 미검증 저장본을 순서대로 처리한다. 별도 스케줄러/cron이 이 CLI를 실행하면 앱은 다음 재시작 시 검증된 최신 저장본을 활성화할 수 있다.
- 실행 예: `python -m app.services.save_validator --database /data/wuxia_saves.sqlite3 --all-latest`.
- 이 sidecar는 별도 프로세스이지만 같은 저장소 코드/스키마를 사용한다. 구조·내부 정합성 검증이지 게임의 모든 의미/밸런스/서사 사실을 증명하는 제3자 검증은 아니다. SQLite 파일 접근은 신뢰된 운영 프로세스에만 허용한다.
- CI에는 검증 통과 이력 생성, stale 저장본 거부, 규칙 해시/버전 불일치 거부, 전체 계정 batch CLI 테스트를 포함한다.


## 롤백 경로 종단 회귀 테스트 보강 (2026-12-13)

- 검증된 과거 저장본과 이후 미검증 저장본이 공존하는 계정에서, 검증된 대상만 롤백 대상으로 허용하는지 테스트한다.
- 롤백 시 새 append-only ledger가 직전 최신 저장본을 parent로, 복원 대상을 `rollback_save_id`로 참조하고, 대상의 상태·규칙 해시·검증기 버전을 보존하는지 확인한다.
- ledger append가 완료된 뒤 세션 상태가 대상 저장본과 동일하게 바뀌는지, 원본 대상 및 이후 저장본이 수정되지 않는지 확인한다.
- 미검증 대상, 변조된 ledger 상태는 롤백 및 세션 변경 없이 거부한다.


## 2026-12-13 검증 롤백 종단 테스트 및 자동 sidecar 실행

- 검증된 과거 저장본과 최신 미검증 저장본이 공존할 때, 과거 검증본으로 롤백하는 전체 GameSession 경로를 테스트했다.
- 성공 롤백은 immutable target/latest snapshot을 변경하지 않고 새 ledger만 append하며, ledger의 parent_save_id는 직전 최신 저장본, rollback_save_id는 검증된 target을 가리킨다. 저장 이후에만 in-memory GameState를 교체한다.
- 미검증 target과 대상과 다른 상태를 담은 롤백 ledger는 원본 저장소 및 세션을 변경하지 않고 거부된다.
- 컨테이너 감독자 app.services.runtime는 시작 전 및 기본 300초마다 별도 Python validator process를 실행한다. 실패 시 오류를 기록하고 재시도하며, 미검증 저장본의 활성화 금지 규칙을 유지한다.
- CI run 48992755342 / commit 6e902f4386069b3cedd4bfc67f3d1173ab79fc0f: **993 passed / 0 failed**, JS syntax, Docker build, container /health smoke test 통과.
- sidecar는 GameState schema/내부 정합성/정본 해시/버전/parent chain 검사다. 제3자 의미 검증이나 서사적 진실성 보증으로 과장하지 않는다.


## NPC 퀘스트 이동의 저장·검증·재시작 통합 검증 (2026-12-13)

- AccountSessionRegistry에 계정별 NPC 퀘스트 이동 시나리오를 연결해, NPC 이동 시작/도착 사건과 actor-scoped 완료 판정이 자동 저장되는지 검증한다.
- 최신 미검증 스냅샷을 별도 validator 프로세스로 attestation하고, 새 AccountSessionRegistry 인스턴스가 활성 규칙 해시·검증기 버전과 일치하는 최신 검증 저장본만 복원하는지 검증한다.
- CI run 48993960883: **998 passed / 0 failed**; Docker build, container startup, /health smoke test 통과.

## 컨테이너 검증 감독자 및 동적 readiness 연결 (2026-12-13)

- Dockerfile의 진입점은 `python -m app.services.runtime`이며, 감독자는 API 프로세스를 시작하기 전에 별도 Python 프로세스로 `save_validator --all-latest`를 실행하고 기본 300초 간격(허용 60~86,400초)으로 재실행한다.
- `WUXIA_SAVE_VALIDATOR_SCHEDULER_ENABLED=true`는 컨테이너 이미지 기본 환경에 설정되어 있으며, 검증기 실행 실패가 저장본 게이트를 우회하지 않는다. 오류는 기록되고 다음 주기에 재시도한다.
- `AccountSessionRegistry.pending_validation_count()`는 계정별 최신 저장본만 검사해 미검증/미연결/검증 대기 계정 수를 반환한다. `/api/v1/runtime/readiness`는 실제 대기 계정이 있을 때만 `unverified_save_restart_gate`를 보고한다. 대기 계정이 없고 감독자·검증 버전이 설정된 경우 이 보호 게이트 자체를 미완료 blocker로 오인하지 않는다.
- 회귀 테스트는 자동 저장 계정 수, 검증 완료 저장본 제외, sidecar 미설정/설정 readiness, 대기 계정 수 표시를 확인한다.
- 미완료 운영 경계: 실제 호스팅 제공자가 사용자 조건(0원·영속 디스크·단일 worker)을 충족하는지 아직 확인되지 않았다. 따라서 실제 재시작 후 자동 검증/복원, 디스크 손실 대비 백업/복구, 다중 worker/기기 간 공유 상태는 운영 환경에서 검증되지 않았다.


## NPC 정보전 비공개 상태의 SQLite 재기동 복원 검증 (2026-12-13)

- 비공개 정보 원본, 유출 전송 레코드, 비공개 전송 사건, NPC 방첩 탐지 사건, 내부 정보 중계 계획이 포함된 GameState를 SQLiteSaveStore에 저장한다.
- 저장소 인스턴스를 닫고 새 SQLiteSaveStore 인스턴스로 다시 열어 검증된 세이브 복원을 수행한다. 원본 요약/공개 범위/known_by, 전송 모드, 사건 공개 범위, 방첩 행위자, 이벤트 연결이 재기동 후에도 유지되는지 확인한다.
- 테스트: `test_private_information_warfare_state_survives_sqlite_restart_and_verified_restore`.
- 검증: GitHub Actions run `49064881239`, commit `a1bcaad1a2b84a4b2c88a234e949c5109d6b90f3`: **1,185 passed / 0 failed**; browser JavaScript syntax, Docker build, container startup 및 `/health` smoke test 통과.
- 이 검증은 SQLite 저장소 재개방/검증 복원까지이며, 외부 무료 호스팅 제공자에서의 실제 장기 운영/백업 복원은 아직 수행하지 않았다.


## 계정 런타임 재기동 시 NPC 정보전 상태 복원 (2026-12-13)

- 비공개 정보 원본, 타 세력 유출 전송, 같은 세력 방첩 탐지 사건, 내부 정보 중계 계획이 포함된 검증된 세이브를 실제 `AccountSessionRegistry`에 저장한다.
- 새 프로세스에 해당하는 새 registry 인스턴스가 활성 규칙 해시/검증기 버전을 지정하고 동일 계정의 최신 검증본을 활성화하는지 확인한다. 비공개 정보 상태와 방첩 사건이 복원되고 pending validation이 남지 않는지 검증한다.
- 테스트: `test_account_registry_restores_private_npc_information_warfare_after_process_restart`.
- 검증: GitHub Actions run `49065178272`, commit `7a4ea9cb4f67ae45a6a0b328c5d2fc7a00577905`: **1,187 passed / 0 failed**; browser JavaScript syntax, Docker build, container startup 및 `/health` smoke test 통과.
- 이는 계정 런타임의 로컬 SQLite 재기동 복원이다. 외부 호스팅의 VM 재시작/실제 백업 복원은 제공자 선택 후 검증해야 한다.
