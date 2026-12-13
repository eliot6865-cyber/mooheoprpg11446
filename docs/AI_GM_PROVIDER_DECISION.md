# 별도 AI GM 제공자 선정 및 연동 설계

상태: 제공자 선정 완료 / 코드 구현 및 검증 진행 중 / 실제 배포 대기

## 선정 결과

- 추론 플랫폼: Cloudflare Workers AI
- 1차 모델: \`@cf/zai-org/glm-4.7-flash\`
- 실행 위치: Cloudflare Workers Free
- 게임 클라이언트: 기존 GitHub Pages
- 게임 상태의 권한자: 기존 브라우저 로컬 엔진과 GM 행동 검증
- 저장: 기존 브라우저 IndexedDB만 사용
- 외부 DB/KV/R2/Durable Objects/API 비밀키 저장소: 사용하지 않음

## 선정 근거

GLM-4.7-Flash는 131,072 토큰 문맥, 100개 이상 언어의 다국어 대화, 지시 수행, 다중 턴 도구 호출을 지원한다. 무협 게임의 자연어 행동 해석과 NPC 대화 역할에 필요한 기능을 갖춘다.

Workers AI 무료 할당량은 하루 10,000 뉴런이다. Workers Free 플랜에서 할당량을 초과하면 요청이 실패하며, 유료 Workers 플랜으로 전환하지 않으면 초과 사용료가 청구되지 않는다. GLM-4.7-Flash의 단가는 입력 100만 토큰당 5,500 뉴런, 출력 100만 토큰당 36,400 뉴런이다. 실제 하루 사용 가능 대화 수는 문맥과 응답 길이에 따라 달라진다.

Cloudflare는 Workers AI의 일반 추론 요청에 대해 처리에 필요한 기간 외 입력·출력을 보관하지 않으며, 고객 콘텐츠를 AI 모델 학습에 사용하지 않는다고 명시한다. 다만 모델별 라이선스와 서비스 약관은 별도로 준수한다.

## 다른 후보를 제외한 이유

- Gemini Developer API 무료 계층: 무료 서비스 입력·출력이 Google 제품 개선에 사용될 수 있고, 품질 개선을 위해 사람 검토자가 처리할 수 있다. 정본 세계관·플레이어 기록을 보내는 게임의 기본 제공자로는 부적합하다.
- GroqCloud Free: 무료 모델과 빠른 추론은 장점이나, Groq Services Agreement에 Cloud Services와 AI Model Services가 소비자용이 아니라고 명시되어 있어 사용자 대상 게임의 기반으로 선정하지 않았다.

## 런타임 흐름

1. 플레이어가 게임 화면에 자유 서술을 입력하거나 NPC에게 직접 말한다.
2. 브라우저는 \`read_player_view\`의 공개·플레이어 인지 정보를 필요한 범위로 축약한다.
3. 축약된 공개 상태, 현재 정본 버전·해시·세계 시각, 기존 행동 스키마, 최근 대화만 Workers AI에 전달한다.
4. AI는 대화/확인 질문/지원 불가 안내 또는 기존 엔진 행동 하나를 제안한다.
5. 일반 대화는 서술만 표시한다. 게임 시간·AP·관계·호감도·아이템·퀘스트를 변경하지 않는다.
6. 행동 제안은 브라우저가 기존 payload 스키마와 현재 정본·세계 시각으로 검증한 뒤 기존 로컬 엔진에 전달한다.
7. 엔진이 실제 실행·저장을 마치면, AI에는 엔진의 원시 GameState나 원시 action result를 보내지 않는다. 실행된 기존 action 이름, 전후 세계 시각, 갱신된 플레이어 공개 상태만 보내 결과 서술을 요청한다.
8. AI가 실패하거나 무료 한도를 소진하면 게임 엔진과 수동 ChatGPT GM 경로는 계속 독립적으로 사용할 수 있다.

## 보안 및 한도

- 브라우저 코드와 GitHub 저장소에 Cloudflare API 토큰/비밀키를 넣지 않는다. Worker의 \`env.AI\` 바인딩을 사용한다.
- 전체 GameState, NPC의 비공개 내면 관계·일정, 미발견 기연, 비공개 사건·세력 정보는 전송하지 않는다.
- Worker는 요청 원본, 크기, 입력 길이, 대화 길이, 행동 payload, 결과 형식을 검사한다.
- Worker는 대화 기록을 저장하지 않는다. KV/R2/Durable Objects 및 로그 저장 기능을 연결하지 않는다.
- CORS는 현재 GitHub Pages 원본으로 제한하고, IP별 단기 요청 제한을 적용한다. CORS는 인증 수단이 아니며, 일일 무료 추론 할당량을 최종 상한으로 취급한다.
- Cloudflare 계정은 반드시 Workers Free 플랜에 유지한다. 유료 플랜이나 유료 초과 사용을 활성화하지 않는다.
- 기존 26개 엔진 행동 이외의 새 게임 메커니즘은 추가하지 않는다. NPC 대화는 우선 서술 계층이며, 관계 수치 변화나 심리전 성공 판정은 기존 엔진 규칙·서비스 없이 AI가 만들지 않는다.

## 구현 파일

- \`cloudflare/gm-ai-worker/src/index.js\`
- \`cloudflare/gm-ai-worker/wrangler.jsonc\`
- \`cloudflare/gm-ai-worker/README.md\`
- \`app/static/gm-ai-config.js\`
- \`app/static/gm-ai-client.js\`
- \`tests/gm_ai_worker.test.mjs\`

## 미완료

- GitHub Actions에서 Worker 단위 테스트와 전체 회귀 테스트 통과 확인
- 사용자가 Cloudflare Free 계정을 통해 Worker를 배포하고 \`workers.dev\` 주소를 제공한 뒤 프런트엔드 설정
- 실제 GLM 응답으로 한국어 자유 서술·NPC 대화·행동 제안·엔진 결과 서술 품질 평가
- iPhone Safari 실기기 확인
- 무료 할당량 내에서의 실제 토큰/뉴런 사용량 확인

## 공식 참고

- Workers AI 모델: https://developers.cloudflare.com/workers-ai/models/glm-4.7-flash/
- Workers AI 가격 및 무료 할당량: https://developers.cloudflare.com/workers-ai/platform/pricing/
- Workers AI 데이터 사용: https://developers.cloudflare.com/workers-ai/platform/data-usage/
- Workers Free 한도: https://developers.cloudflare.com/workers/platform/limits/
- Gemini API 가격 및 무료 계층: https://ai.google.dev/gemini-api/docs/pricing
- Gemini API 약관: https://ai.google.dev/gemini-api/terms
- Groq 서비스 약관: https://console.groq.com/docs/legal/services-agreement


## 무료 한도 초과 시 자동 수동 전환 (2026-12-13)

- Cloudflare Workers AI의 계정 일일 무료 할당량을 소진하면 Worker가 전용 오류 코드 `AI_DAILY_QUOTA_EXCEEDED`를 반환한다. Cloudflare 오류 코드 3036만 이 상태로 분류한다.
- 게임 UI는 이 코드가 확인되면 자동 AI 요청을 멈추고 기존 `수동 GM 연동` 영역을 연다. 방금 플레이어가 입력한 선언과 최근 대화, 최신 플레이어 공개 상태, 기존 행동 계약을 포함한 GM 컨텍스트를 생성한다.
- 플레이어는 해당 컨텍스트를 ChatGPT에 복사하고, ChatGPT의 서술/명령을 기존 수동 GM 명령 입력란에 붙여 넣는다. 행동은 기존 로컬 엔진에서 다시 검증하고 플레이어가 실행을 승인한다.
- 일시적인 용량 부족(Cloudflare 오류 3040)은 일일 한도 초과로 오인하지 않는다. 그 경우 잠시 후 재시도하거나 수동 연동을 직접 이용하도록 안내한다.
- 수동 전환은 게임 상태를 변경하지 않으며, Cloudflare 무료 한도를 우회하거나 유료 사용을 발생시키지 않는다. ChatGPT 이용 자체는 플레이어의 ChatGPT 계정/사용 제한을 따른다.
- 자동 전환이 발생해도 전체 GameState나 NPC 비공개 정보는 내보내지 않는다. 컨텍스트의 world tick이 바뀐 뒤 명령이 돌아오면 기존 엔진이 오래된 명령으로 거부한다.
