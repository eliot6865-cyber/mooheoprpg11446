# 무료 배포 준비 및 운영 조건

상태: 범용 컨테이너 준비 완료 / 별도 프로세스 검증기 CLI 및 컨테이너 주기 실행 감독자 연결 / 무료 영속 호스팅 대상 미선정

## 배포 원칙

- 유료 서버·호스팅·데이터베이스·API·Runner·도메인을 사용하지 않는다.
- 호스팅 제공자와 도메인은 사용자가 직접 선택한다. 이 문서는 특정 제공자나 도메인을 대신 선택하지 않는다.
- 무료 플랜이라도 영속 쓰기 디스크가 없으면 계정별 SQLite 저장 지속성을 보장할 수 없다. 임시 파일 시스템만 제공하는 무료 호스팅에는 실제 플레이 데이터를 저장하지 않는다.
- 현재 playable_beta=false다. 검증 sidecar의 자동 주기 실행과 남은 핵심 플레이 통합 검증이 완료되기 전에는 공개 베타 완료로 표시하지 않는다.

## 컨테이너

저장소 루트의 Dockerfile은 Python 3.11 기반의 비루트 실행 컨테이너를 만든다.

로컬 빌드:

```sh
docker build -t mooheop-mimic-beta .
```

로컬 실행 예시:

```sh
docker run --rm -p 8000:8000 \
  -v wuxia-rpg-data:/data \
  -e PORT=8000 \
  -e WUXIA_SAVE_DB_PATH=/data/wuxia_saves.sqlite3 \
  -e COOKIE_SECURE=false \
  mooheop-mimic-beta
```

운영에서는 COOKIE_SECURE=true를 사용한다. 위 명령은 로컬 HTTP 개발 예시일 뿐이며, 운영용 인증 비밀값을 포함하지 않는다.

## 필수 운영 환경 변수

| 변수 | 목적 |
|---|---|
| PORT | 플랫폼이 제공하는 HTTP 포트 (기본 8000) |
| WUXIA_SAVE_DB_PATH | 영속 디스크 내부 SQLite 경로. 기본 /data/wuxia_saves.sqlite3 |
| KAKAO_REST_API_KEY | Kakao Developers REST API 키 |
| KAKAO_CLIENT_SECRET | Kakao Client Secret |
| KAKAO_REDIRECT_URI | 사용자가 선택한 실제 배포 주소에 맞춘 OAuth 콜백 URI |
| APP_SESSION_SECRET | 32바이트 이상 무작위 세션 서명 비밀값 |
| COOKIE_SECURE | 운영 true, 로컬 HTTP 개발만 false |
| WUXIA_RULE_VERSION | 활성 정본 규칙 버전 (기본 1.1) |
| WUXIA_WORLD_VERSION | 활성 월드 데이터 버전 (기본 2.0) |
| WUXIA_RULES_HASH | 선택적 정본 규칙 해시 pin. 앱이 7개 원본 설정집과 승인 추가 명세에서 자동 계산한 값과 일치해야 함 |
| WUXIA_VALIDATOR_VERSION | 허용할 별도 프로세스 검증기 버전. 기본 local-sidecar-1 |

실제 비밀값은 호스팅 환경 변수/Secret 저장소에만 입력하고 Git, PR, README, 채팅에 기록하지 않는다.

## 런타임 제약

- Uvicorn worker는 반드시 1개로 실행한다. 현재 계정 레지스트리와 GameSession은 프로세스 메모리 기반이며 다중 worker 간 공유되지 않는다.
- /data는 영속 쓰기 디스크에 마운트한다. 컨테이너 재생성 후에도 SQLite 파일이 남아 있어야 한다.
- GET /health는 프로세스 상태만 확인한다.
- GET /api/v1/runtime/readiness는 실제 기능 경계를 보고한다. playable_beta=true를 수동으로 설정하지 않는다.
- 정본 규칙 해시는 7개 보존 원본 설정집과 승인 추가 명세를 경로 순으로 SHA-256 계산한다. 확인 명령은 `python -m app.services.canonical_rules_hash`다. WUXIA_RULES_HASH를 별도 지정하면 계산값과 일치해야 한다.
- 별도 프로세스 sidecar는 최신 미검증 저장본을 다시 읽고 GameState 스키마·내부 정합성·정본 해시·버전을 확인한 뒤 새 검증 통과 저장본을 append한다. 이 sidecar는 제3자 원격 서비스가 아니며, 동일 SQLite 영속 볼륨에 접근하는 별도 프로세스다.
- 전체 계정의 최신 미검증 저장본을 검사하는 명령: `python -m app.services.save_validator --database /data/wuxia_saves.sqlite3 --all-latest`.
- 재시작 시 최신 저장본이 sidecar 검증을 통과하고 활성 규칙 버전·월드 버전·계산된 규칙 해시·WUXIA_VALIDATOR_VERSION과 일치할 때만 자동 활성화한다. 최신 저장본이 미검증이면 과거 저장본으로 조용히 후퇴하지 않는다.
- 영속 디스크가 없는 무료 플랜은 데이터 지속성을 보장하지 못하므로 실제 플레이 계정에 사용하지 않는다.

## 배포 전 체크리스트

- [ ] 무료 플랜에 영속 디스크가 포함되는지, 재시작/재배포 후 유지되는지 확인
- [ ] 단일 worker와 SQLite 파일 경로 설정
- [ ] 카카오 Redirect URI를 실제 사용자가 선택한 도메인과 일치시킴
- [ ] 모든 인증 비밀값을 호스팅 Secret에 등록
- [ ] 컨테이너 감독자의 시작 시/주기별 sidecar 실행 로그와 append-only 검증 결과를 확인
- [ ] 검증된 저장본 자동 복원과 롤백을 실제 배포 환경에서 검증
- [ ] 실제 Kakao 로그인, 새 계정 생성, 재시작 후 이어하기를 테스트
- [ ] /api/v1/runtime/readiness의 모든 blocker가 해소되기 전에는 베타 공개 완료로 표시하지 않음

## 현재 미완료

- 무료 영속 디스크를 제공하는 호스팅 대상은 아직 선택하지 않았다.
- 실제 도메인과 카카오 Redirect URI는 사용자가 선택해야 한다.
- 별도 프로세스 검증 sidecar의 시작 시·주기별 실행 감독자는 컨테이너에 연결됐다. 실제 호스팅 환경의 운영 권한/볼륨 공유, 재시작 이후 실제 실행 결과 확인은 아직 필요하다.
- 실제 호스팅 환경에서의 재시작·백업·복원·롤백 테스트는 아직 수행하지 않았다.


### Sidecar 실행 예시

영속 볼륨을 앱 컨테이너와 공유한 상태에서 별도 프로세스로 실행한다.

```sh
docker run --rm \\
  -v wuxia-rpg-data:/data \\
  -e WUXIA_VALIDATOR_VERSION=local-sidecar-1 \\
  mooheop-mimic-beta \\
  python -m app.services.save_validator --database /data/wuxia_saves.sqlite3 --all-latest
```

이 검증기는 Pydantic/GameState 구조 및 내부 참조·시간 정합성, 정본 문서 해시, 저장본 버전·부모 이력을 검증한다. 게임 밸런스나 서사적 사실을 독립적으로 증명하는 만능 검증기는 아니다. SQLite 볼륨에 쓰기 권한을 가진 신뢰된 운영 프로세스로만 실행한다.


## 컨테이너 내부 sidecar 주기 실행 감독자 (2026-12-13)

- 컨테이너 진입점을 python -m app.services.runtime로 변경했다. 감독자는 앱 실행 전 검증 CLI를 한 번 실행하고, 이후 기본 300초마다 별도 Python 프로세스로 --all-latest 검증을 수행한다.
- WUXIA_SAVE_VALIDATOR_INTERVAL_SECONDS는 60~86,400초로 제한한다. 기본값은 300초다.
- API는 단일 Uvicorn worker로 유지한다. sidecar 실행 실패는 저장본 검증 게이트를 우회하지 않으며, 오류를 기록하고 다음 주기에 재시도한다.
- WUXIA_SAVE_VALIDATOR_SCHEDULER_ENABLED=true는 이 감독자를 사용하는 컨테이너에서만 설정한다. readiness는 주기 실행 연결 여부만 반영하고, 미검증 저장본 게이트 및 실제 무료 영속 디스크 blocker는 유지한다.
- 테스트: 실행 간격 검증, 공유 DB 경로, 시작 전·주기별 별도 프로세스 호출, sidecar 실패 후 API 지속 실행, readiness의 실제 blocker 유지.
- 컨테이너 빌드 및 health smoke test는 다음 CI 실행에서 재검증한다.


## 2026-12-13 무료 영속 호스팅 후보 재검토

사용자 조건은 개발·배포·운영 비용 총 0원이며, 결제 수단 등록이나 무료 한도 초과로 청구될 위험도 만들지 않는 것이다. 따라서 단순히 서비스 가격표에 Free가 표시된다는 이유로 후보를 승인하지 않는다.

- Render 무료 웹 서비스는 Docker 배포와 월 750 instance-hours를 제공하지만 persistent disk는 지원하지 않는다. 무료 Postgres도 30일 후 만료되므로 계정별 SQLite 영속 저장 조건을 충족하지 않는다. 공식 근거: https://render.com/docs/free 및 https://render.com/hosting/docker
- SnapDeploy 무료 컨테이너는 512 MB/0.25 vCPU, 월 100 컨테이너 시간, 유휴 시 sleep을 제공하지만 영속 디스크가 없고 재시작/재배포 후 파일 시스템이 초기화된다. 데이터베이스 애드온도 유료다. 공식 근거: https://snapdeploy.dev/docs/free-tier
- Northflank Sandbox는 월 $20 상당 리소스 한도와 always-on 서비스를 표기하지만, 공식 billing 문서는 리소스 생성 전에 결제 수단 등록을 요구하고 Sandbox를 production application에 사용하지 말라고 명시한다. 영속 디스크는 별도 과금 표에 있어 실제 저장 비용이 0원인지 사전 확인이 필요하다. 공식 근거: https://northflank.com/pricing 및 https://northflank.com/docs/v1/application/billing/pricing-on-northflank
- 따라서 이 검토에서 사용자 조건을 모두 충족한다고 검증된 무료 영속 호스팅 후보는 확인되지 않았다. 유료 옵션·결제 수단 등록·무료 한도 초과 가능성을 가진 후보를 임의 선택하지 않는다. Oracle Cloud 등 카드/계정 검증과 지역별 용량 제한이 있는 무료 VM도 사용자의 0원 조건이 안전하게 보장되는지 확인 전에는 선택하지 않는다.
- 다음 단계는 무료 영속 디스크가 실제로 0원이며 청구 전환 위험이 없는 공식 조건을 확인하는 것이다. 그렇지 않으면 호스팅은 베타 공개 차단 항목으로 남긴다. 도메인은 계속 사용자 선택 사항이다.

## 2026-12-13 로컬 브라우저 게임의 무료 정적 호스팅 검토

기본 플레이 구조가 기기 로컬 실행 및 IndexedDB 저장/세이브 파일 이전 방식으로 전환되므로, 서버·SQLite 영속 디스크를 운영하는 대신 게임 정적 파일만 전달하는 호스팅을 별도로 검토한다.

- 현재 저장소는 공개 저장소다. GitHub 공식 문서상 GitHub Pages는 GitHub Free의 공개 저장소에서 사용할 수 있고, 프로젝트 사이트는 `https://<owner>.github.io/<repositoryname>` 형태의 하위 경로에 게시된다. 게시된 사이트는 공개 접근 가능하다.
- 표준 GitHub Actions runner도 공개 저장소에서는 무료로 제공된다고 공식 문서에 안내되어 있다. 다만 사이트 게시 자체는 저장소 Pages 설정과 게시 workflow가 필요하다.
- 근거: https://docs.github.com/en/pages/getting-started-with-github-pages/creating-a-github-pages-site, https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages
- 정적 배포 산출물은 `python3 scripts/build_browser_engine.py` 후 `python3 scripts/build_static_site.py`로 `dist/index.html` 및 `dist/static/`에 생성한다. 원본 게임 소스와 기존 FastAPI 실행 경로는 변경하지 않는다.
- 빌드 스크립트는 브라우저 HTML·Worker·엔진 manifest의 자산 주소를 상대 경로로 바꿔 GitHub Pages 프로젝트 하위 경로에서도 동작하도록 한다. CI 브라우저 검증은 산출물을 루트와 `/mooheop-mimic-beta/` 하위 경로에서 각각 실행한다.
- 로컬 게임 저장은 브라우저 IndexedDB에 남고 세이브 파일 내보내기/가져오기로 기기 간 이전한다. 정적 호스트에 플레이 상태를 업로드하거나 서버 저장소를 두지 않는다.
- 정적 빌드/하위 경로 브라우저 검증은 배포 적합성 확인이며, 실제 Pages 설정·공개 배포·사용자 도메인 선택을 수행했다는 뜻은 아니다. 사이트가 공개되므로 사용자가 공개 배포를 선택하기 전에는 게시하지 않는다.
- 실제 iPhone Safari 기기 검증은 자동 Chromium 에뮬레이션으로 대체하지 않는다. 실제 기기 테스트는 배포 URL 또는 사용자가 직접 실행하는 정적 산출물이 준비된 뒤 별도 확인한다.
