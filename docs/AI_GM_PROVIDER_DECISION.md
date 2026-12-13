# AI GM 제공자 및 자동 전환 설계

상태: 기기 내 AI 자동 대체 구현 / 회귀 테스트 및 실기기 검증 진행 중 / 실제 Cloudflare 배포 대기

## 최종 운영 구조

1. Cloudflare Workers AI 무료 할당량이 남아 있으면 기존 클라우드 GM을 사용한다.
2. 일일 무료 할당량 소진, 일시적 용량 부족, 또는 클라우드 연결 장애가 발생하면 플레이어가 별도 조작하지 않고 브라우저 기기 내 AI로 전환한다.
3. 브라우저가 WebGPU를 지원하면 WebLLM으로 Qwen3.5-0.8B 양자화 모델을 실행한다.
4. 모델은 최초 전환 시 한 번 내려받고 브라우저 Cache API에 보관해 이후 재사용한다.
5. 기기가 WebGPU를 지원하지 않거나 메모리가 부족하면 서술 제공이 실패할 수 있다. 이 경우 게임 엔진, 세이브, 29개 메뉴는 계속 사용할 수 있으며 유료 API나 수동 복사/붙여넣기로 우회하지 않는다.

## 선택 기술

- 기본 클라우드 추론: Cloudflare Workers AI
- 클라우드 모델: `@cf/zai-org/glm-4.7-flash`
- 로컬 추론 런타임: `@mlc-ai/web-llm@0.2.89`
- 로컬 모델: `Qwen3.5-0.8B-q4f16_1-MLC`
- 모델 다운로드: 약 447MB (최초 1회, Hugging Face 모델 저장소 기준)
- 예상 GPU 메모리: 약 1.6GB
- 로컬 모델 컨텍스트: 약 4K 토큰
- 실행 위치: 플레이어 브라우저의 WebGPU
- 로컬 모델 캐시: WebLLM 기본 브라우저 Cache API. 브라우저 정책에 따라 캐시가 정리될 수 있어 영구 보관을 보장하지 않는다.
- 게임 상태의 권한자: 기존 브라우저 로컬 엔진과 GM 행동 검증
- 저장: 기존 브라우저 IndexedDB만 사용

로컬 모델은 대형 클라우드 모델보다 서술·추론 품질이 낮을 수 있다. 0.8B 모델은 모든 무협 서사와 복잡한 행동 해석을 동일 품질로 처리한다고 보장하지 않는다. 이 모델은 클라우드 무료 할당량 소진 후 게임 서술을 계속할 수 있도록 하는 경량 대체 경로다.

## 자동 전환 조건

- Cloudflare 전용 일일 할당량 오류 코드 `AI_DAILY_QUOTA_EXCEEDED`
- Cloudflare 일시적 용량 부족 `AI_CAPACITY_BUSY`
- 클라우드 5xx 오류
- 네트워크 연결 실패

잘못된 입력, 허용되지 않은 Origin, 스키마 오류 등 4xx 요청 검증 오류는 자동 전환으로 감추지 않고 원인을 표시한다. 계정/프로젝트를 돌려 한도를 우회하거나 유료 사용량을 발생시키지 않는다.

## 문맥 압축

- GM 응답은 플레이어가 실제로 확인한 사건·대화·관계 변화만 담은 `continuity_summary`를 반환한다.
- 요약은 최대 800자이며 다음 요청에 전달한다.
- 원문 대화는 최근 4개 메시지, 각 700자 이하로 제한한다.
- 현재 행동과 무관한 공개 상태 항목은 기존 축약 규칙에 따라 제외한다.
- 요약은 내러티브 연속성을 위한 참고 정보일 뿐, 실제 게임 상태를 대신하지 않는다. 시간·자원·인벤토리·관계·퀘스트·NPC 위치는 항상 기존 엔진의 최신 플레이어 공개 상태에서 읽는다.

## 보안 및 권한 경계

- 전체 GameState, NPC 비공개 내면·일정, 미발견 기연, 비공개 사건·세력 정보는 어떤 AI 제공자에도 전송하지 않는다.
- 로컬 모델도 동일한 플레이어 공개 상태와 동일한 시스템 규칙을 사용한다.
- AI는 게임 상태를 직접 변경하지 않는다.
- AI 행동 제안은 기존 allowlist, payload 스키마, 정본 버전/해시, world tick을 확인한 뒤 기존 로컬 엔진에서만 검증·실행한다.
- 플레이어의 실행 승인 없이는 제안 행동을 적용하지 않는다.
- 일반 NPC 대화는 AP나 세계 시간을 소모하지 않는다.
- 브라우저에 Cloudflare 비밀키를 저장하지 않는다. Worker는 `env.AI` 바인딩을 사용한다.
- 로컬 추론은 모델 다운로드 후 프롬프트와 응답을 외부 추론 서버로 보내지 않는다.

## 구현 파일

- `cloudflare/gm-ai-worker/src/index.js`
- `app/static/gm-ai-config.js`
- `app/static/gm-ai-client.js`
- `app/static/gm-ai-local.js`
- `app/static/app.js`
- `tests/gm_ai_worker.test.mjs`

## 미완료 검증

- GitHub Actions에서 Worker 단위 테스트와 전체 회귀 테스트 통과 확인
- WebGPU 지원 여부와 실제 모델 다운로드/캐시 확인
- WebGPU 어댑터 사전 확인 및 초기화 실패 처리 테스트
- iPhone Safari 및 데스크톱 브라우저에서 로컬 모델 생성 속도·메모리·발열 검증
- 한국어 무협 NPC 대화, 자유 행동 해석, 엔진 결과 서술의 품질 평가
- 사용자가 Cloudflare Free 계정으로 Worker를 배포한 뒤 엔드포인트 설정
- 무료 운영비 0원 유지 확인

## 공식 참고

- WebLLM 시작하기: https://webllm.mlc.ai/docs/user/get_started.html
- WebLLM 내장 모델 및 요구 메모리: https://webllm.mlc.ai/models/
- Qwen3.5-0.8B 양자화 모델: https://huggingface.co/mlc-ai/Qwen3.5-0.8B-q4f16_1-MLC
- Cloudflare Workers AI 모델: https://developers.cloudflare.com/workers-ai/models/glm-4.7-flash/
- Cloudflare Workers AI 가격 및 무료 할당량: https://developers.cloudflare.com/workers-ai/platform/pricing/
- Cloudflare Workers AI 데이터 사용: https://developers.cloudflare.com/workers-ai/platform/data-usage/
