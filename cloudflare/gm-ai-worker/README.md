# 풍운강호: 장강후랑 — 무료 AI GM Worker

## 선택 구성

- AI 제공자: Cloudflare Workers AI
- 모델: \`@cf/zai-org/glm-4.7-flash\`
- 실행 계층: Cloudflare Workers Free
- 프런트엔드: 기존 GitHub Pages
- 게임 상태: 기존 브라우저 로컬 엔진 + IndexedDB 그대로 유지
- 외부 DB, KV, R2, Durable Objects, 유료 API, API 비밀키 저장소를 사용하지 않는다.

Workers AI Free는 하루 10,000 뉴런을 제공한다. Free 플랜의 할당량을 모두 사용하면 요청이 실패하며, 유료 플랜으로 업그레이드하지 않는 한 초과 사용료는 발생하지 않는다. 반드시 Cloudflare 계정을 Workers Free 플랜에 유지한다.

## 배포

1. Cloudflare 계정에서 Workers Free 플랜을 사용한다. Paid 플랜이나 결제 수단 등록을 진행하지 않는다.
2. 이 폴더에서 Wrangler를 사용해 Worker를 배포한다.
3. \`wrangler.jsonc\`의 \`ai.binding\`은 Worker 내부의 \`env.AI\` 바인딩을 만든다. 브라우저에 Cloudflare 토큰이나 API 키를 넣지 않는다.
4. Worker가 배포되면 Cloudflare가 제공하는 \`workers.dev\` 주소를 확인한다.
5. 게임의 \`app/static/gm-ai-config.js\`에 Worker 주소를 넣는다. 이 주소는 비밀값이 아니며, API 키를 넣지 않는다.

예시 배포 명령(무료 플랜 유지 시):
\`\`\`sh
npx wrangler deploy --config cloudflare/gm-ai-worker/wrangler.jsonc
\`\`\`

실제 배포와 계정 연결은 사용자가 Cloudflare에 로그인한 상태에서 진행해야 한다. 저장소에는 로그인 토큰이나 계정 비밀값을 추가하지 않는다.

## API

- \`GET /health\`: 연결 상태 확인
- \`POST /api/gm/turn\`: 자연어 입력 또는 엔진 판정 후 서술 요청

요청에는 플레이어 공개 read model의 선별된 부분만 포함한다. 전체 GameState, 비공개 NPC 내부 정보, 미발견 기연, 숨겨진 사건·세력 정보는 전달하지 않는다.

## 안전 경계

- Worker는 AI의 행동 제안만 반환한다. 게임 엔진을 호출하거나 상태를 변경하지 않는다.
- 브라우저는 기존 26개 행동 스키마를 검사하고, 기존 Worker와 엔진이 최종 검증·실행한다.
- 한 번의 플레이어 선언에는 기존 엔진 행동 하나만 허용한다.
- 일반 NPC 대화는 서술만 반환하며 시간·AP·관계·호감도·아이템·퀘스트를 변경하지 않는다.
- 엔진 실행 후의 결과 서술 모드에서는 추가 행동 명령을 거부한다.
- 요청 본문 크기, 플레이어 입력 길이, 대화 기록 길이, 모델 출력 길이, IP별 단기 요청 빈도를 제한한다.
- Worker는 대화 내용을 저장하지 않으며 KV/R2/Durable Objects를 사용하지 않는다.
- CORS는 현재 GitHub Pages 원본만 허용한다. CORS는 단독 인증 수단이 아니므로 Workers Free의 일일 추론 할당량이 최종 사용 상한이다.

## 데이터 정책

Cloudflare Workers AI는 표준 추론 요청의 입력과 출력을 처리에 필요한 시간 동안만 사용하며, 모델 학습에 사용하지 않는다고 명시한다. 다만 외부 AI 서비스로 게임 문맥이 전송되므로, 프런트엔드는 player read model에서 필요한 공개·플레이어 인지 정보만 선별해 전달해야 한다.
