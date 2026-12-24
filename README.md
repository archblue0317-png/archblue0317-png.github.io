# 스토리 스튜디오 (my-story-web)

실시간 스트리밍 오픈라우터 스토리/롤플레이 스튜디오 — 정적 GitHub Pages 사이트.

- **주소:** https://archblue0317-png.github.io/
- **저장소:** https://github.com/archblue0317-png/archblue0317-png.github.io

## 특징

- **순수 HTML/CSS/Vanilla JS** · 외부 CDN·프레임워크 없음 → GitHub Pages 그대로 동작
- **아이폰 사파리 홈 화면 추가(PWA)** 대응: `env(safe-area-inset-*)`, `apple-mobile-web-app-*` 메타태그(`status-bar-style=default`), `manifest.json`, 아이콘 (`viewport-fit=cover`는 홈 화면 독립 실행 시 상단 흐림을 유발해 사용하지 않음)
- **실시간 스트리밍**: 브라우저에서 `https://openrouter.ai/api/v1/chat/completions`로 직접 `stream: true` SSE 호출 (10초 제한 없음) · 생성 중 `⏹ 정지` 버튼
- **브라우저 로컬 저장**: API 키·시나리오·대화·기억 전부 IndexedDB(`my_story_web`)에만 저장. 서버·GitHub에 올라가지 않음.
- **소설형 다크/라이트 모드**: 기본 다크(깊은 차콜). 대사 `"..."`는 또렷한 밝은 정자체, `*행동·심리*`는 은은한 기울임 회색(노란 이탤릭 금지).
- **초슬림 1행 헤더 + 원터치 모델 전환기**: 플래시 3.8 · 딥시크 V4 프로 · 딥시크 V4 플래시 · 하이드로젠 4 · 프로 3.1 · 클로드 소넷 5 · 플래시 3 · 플래시 2.5 라이트 + 직접 입력
- **말풍선 기능**: `✏️ 편집`(인라인 수정) · `🔄 다시 생성` + `< 1 / 2 >` 버전 스위처 · `🌿 분기` · `🎨 장면 그리기` · `🗑️ 삭제`
- **🎨 장면 그리기 (v1.4.0)**: 각 AI 답변 아래 `⋯` 액션 바의 `🎨 장면 그리기`(이미 그린 장면이 있으면 `🎨 다시 그리기`)를 누르면 `#illustModal`이 열립니다. 이미지 모델 3종 중 선택 — ① `GPT-5.4 Image 2`(`openai/gpt-5.4-image-2`, 기본값) ② `제미나이 Nano Banana 3`(`google/gemini-nano-banana-3`) ③ `제미나이 3.1 Flash Lite Image`(`google/gemini-3.1-flash-lite-image`). 장면 프롬프트는 해당 답변 본문 + 직전 사용자 행동 + 본문에 등장한 인물의 외모·특징(`state.memory.entities`의 `traits`·`facts`) + 플레이어 페르소나를 자동 조합해 편집 가능한 텍스트 영역에 미리 채우고, `판타지 일러스트` / `수채화` / `시네마틱` / `애니풍` 화풍 프리셋 칩으로 덧붙이거나 뺄 수 있습니다. `✨ 움직이는 액자`를 켜면 호그와트 초상화처럼 CSS 기반의 은은한 패닝·줌(`illustPan`)과 반짝이는 부유 입자 오버레이(`illustSparkle`)가 적용됩니다. OpenRouter에는 `POST /api/v1/chat/completions`로 `{ model, messages:[{role:'user',content:prompt}], modalities:['image','text'], usage:{include:true} }`를 보내고(`google/*` 모델에는 `safety_settings` BLOCK_NONE 4종 포함), `choices[0].message.images[]`(`image_url.url` 또는 `url`)를 우선 읽고 `message.content` 배열의 `image_url` / `inline_data`로 폴백합니다. 받은 Data URL은 브라우저 `<canvas>`로 최대 변 1024px·WebP 0.88(불가하면 JPEG 0.88)로 압축해 IndexedDB의 별도 `illustrations` store(`scenarioId` 인덱스, DB_VERSION 2)에 장면 그림을 저장합니다. 생성 비용(`usage.cost`)은 그림 기록과 답변 영수증 줄(`🎨 $…`)에 표시됩니다. 그림은 답변 카드 안에 바로 렌더링되고 탭하면 라이트박스에서 크게 보기 · `✨ 움직이는 액자` 토글 · `📥 저장` · `🗑 삭제`가 가능합니다. JSON 백업 내보내기/불러오기에는 해당 시나리오의 `illustrations`가 함께 포함·복원됩니다(메시지 id 재연결)
- **🖼️ 앨범 · 스토리 회고 아카이브 (v1.4.0)**: 상단 바의 모노크롬 SVG 아카이브 아이콘(`#btnArchive`) 또는 `☰` 설정의 `🖼️ 아카이브 · 전자책`에서 `#archiveModal`을 엽니다. `🖼️ 장면 앨범` 탭은 현재 이야기의 모든 장면 그림을 최신순/시간순 그리드로 보여 주며(턴 `T.N` · 모델 · 장면 발췌 · 비용), 그림을 누르면 라이트박스 크게 보기, `↩ 장면으로` 버튼은 해당 대화 메시지로 바로 스크롤 점프, `📥` 저장, `🗑` 삭제를 제공합니다. `🕰️ 스토리 회고` 탭은 연대기(`chronicles`) · 구간 요약(`summaries`) · 주요 사건(`events`) · 그 시점의 장면 그림을 시간순 타임라인으로 엮어 한눈에 이야기를 되돌아볼 수 있습니다. 390px 모바일에서 상단 바 아이콘 5개가 모여도 모델 선택칸이 좁아지지 않도록 `@media (max-width: 420px)`에서 아이콘 폭·간격을 줄였습니다
- **📖 전자책(eBook) 보기 · 저장 (v1.4.0)**: 아카이브 헤더의 `📖 전자책으로 읽기`(또는 `☰` 설정의 `📖 전자책으로 읽기`)로 `#ebookModal`을 엽니다. 전체 대화를 채팅 말풍선이 아닌 한 편의 소설책 레이아웃으로 렌더링하며, 사용자 행동(`*...*`)·대사와 AI 서술을 자연스러운 소설 문단으로 이어 배치하고 해당 턴에 그린 장면 그림을 본문 삽화(`figure.ebook-illust`)로 중간에 넣습니다. 15턴 단위(`EBOOK_TURNS_PER_CHAPTER`)로 `제1장`·`제2장`… 목차와 챕터 헤더를 만들고, 장 이동 드롭다운·목차 클릭으로 챕터를 오가며, 본문 글자 크기 `작게/보통/크게`와 종이색 `🌙 다크 / 📜 세피아 / ☀️ 라이트` 테마를 고를 수 있습니다. `📥 전자책 HTML 저장`은 삽화까지 데이터 URL로 품은 독립형 단일 `.html` 소설책 파일을, `📄 텍스트 저장 (.txt)`은 깔끔한 소설 본문 텍스트 파일을 내려받습니다. **`📚 EPUB 저장 (.epub)`**은 아이폰 '도서(Books)' 앱·전자책 뷰어에서 바로 열리는 유효한 **EPUB 3.0** 파일을 외부 라이브러리 없이 순수 JS로 만들어 내려받습니다: ZIP 규격 STORE 방식(CRC-32 계산, UTF-8 파일명)으로 첫 엔트리 `mimetype`(`application/epub+zip`, 무압축)을 배치하고 `META-INF/container.xml` · `OEBPS/content.opf`(EPUB 3.0 메타·manifest·spine) · `OEBPS/nav.xhtml` · 호환용 `OEBPS/toc.ncx` · `OEBPS/style.css` · 장별 `OEBPS/chap-001.xhtml`… 그리고 장면 일러스트를 data URL에서 디코딩한 `OEBPS/images/img-{id}.{ext}`(WebP/PNG/JPEG)로 manifest·본문 `<img>`에 연결합니다. 본문의 `& < >` 특수문자·줄바꿈(`<br/>`)·`*지문*`(`<em class="action">`)·`**강조**`(`<strong>`)는 유효한 XHTML로 변환·이스케이프됩니다
- **상세 영수증 · 턴수 (v1.3.0)**: 답변마다 하단 얇은 영수증 줄에 `T.턴 · 모델 · 입력 N · 출력 N · $0.000000 (약 N원)` 표시(원화는 1 USD = 1,350원 근사). 모바일에서 길어지면 줄바꿈, 활성 버전 기준
- **글자 크기 설정 (v1.3.0)**: ☰ 설정 → `🔤 표시 · 글자 크기`에서 작게 / 보통 / 크게(본문·내 말풍선 ±2px, 보통 = 기존 크기). `html[data-font]` + `--story-size`로 적용, 설정에 저장
- **헤더 이야기 목록 버튼 아이콘 (v1.3.0)**: `📖` 이모지 대신 `currentColor` 모노크롬 인라인 SVG 펼친 책 아웃라인(19×19, stroke 1.8) — `☰`·기억 뇌 아이콘과 같은 그림체
- **입력창**: 1겹 플랫 디자인(이중 포커스 테두리 없음), `*행동*` 빠른 입력, 온디맨드 `💡 추천` 대답 3개
- **모델 파라미터**: Temperature 1.0 · Max Tokens 2200 · Reasoning(자동: Gemini 3/3.8/4 → `minimal`, 그 외 `none`, `exclude: true` 기본) · 응답 분량 가이드(기본 5~7문단 이내, 토글)
- **공통 서사 대원칙**(편집 가능): `[시간축 분리]` · `[인물 독립성]` · `[관계 빌드업]` · `[문체 규칙]` · `[설정 반영]`
- **장편 기억 엔진(6탭 기억 시트)**: 월드 상태 · 인물·관계 · 사건·타임라인 · 떡밥(미회수/회수) · 요약·연대기 · 유저 노트
  - 키워드 기반 자동 기억 소환
  - 8턴마다 자동 요약(4턴씩 쪼개 처리) + 수동 `🧹 기억 정리`
  - 요약이 10개를 넘으면 오래된 5개를 연대기로 압축
- **백업 & 원터치 불러오기**: 전체 JSON 내보내기/가져오기(API 키 제외) + `📚 해리포터 65턴 이어서 시작` 프리셋 버튼
- **멀티 스토리 (v1.1)**: 헤더의 책 아이콘 버튼으로 **내 이야기** 시트를 열어 이야기 전환·생성·삭제
  - 이야기마다 대화·기억(인물/사건/떡밥/요약/연대기)·세계관·페르소나·오프닝이 완전히 분리 저장(`state.activeScenarioId`, 설정 키 `activeScenarioId`)
  - `＋ 새 이야기`: 제목·부제·세계관·페르소나 이름/설명·첫 장면(오프닝, 선택)·대원칙/진행 지침(기본값 미리 채움)
  - 이야기 전환은 생성/스트리밍/기억 정리 중에는 차단, 삭제는 확인 후 그 이야기의 데이터만 제거(남은 이야기가 없으면 환영 화면)
  - 프리셋·JSON 가져오기는 항상 **새 슬롯**(auto-increment id)으로 추가되어 기존 이야기를 덮어쓰지 않음. 모델·API 키·분량 설정은 모든 이야기에 공통
  - 기존 사용자(시나리오 1 = 해리포터)는 설정 키가 없어도 자동으로 시나리오 1에서 시작
- **최신 버전 새로고침 (v1.2.0)**: ☰ 설정 맨 아래 `🔄 최신 버전 새로고침` 버튼 + `버전 v1.2.0` 표시
  - CacheStorage·서비스 워커 캐시를 정리하고 `?_r=<타임스탬프>` 쿼리로 새 `index.html`을 서버에서 강제로 받아옴(아이폰 홈 화면 PWA도 아이콘을 다시 추가할 필요 없음)
  - IndexedDB(`my_story_web`)의 대화·기억·API 키는 건드리지 않음. 로드 후 `history.replaceState`로 `_r` 쿼리를 정리
  - 생성/스트리밍/기억 정리 중에는 토스트로 안내하고 차단
- **헤더 기억 버튼 아이콘 (v1.2.1)**: 3D 이모지 `🧠` 대신 `currentColor` 모노크롬 인라인 SVG 뇌 아웃라인(19×19, stroke 1.8) — `☰`·`☾`/`☀`와 같은 플랫 단색 그림체(다크/라이트 자동 대응), `#memDot` 배지 유지
- **인물 facts 확대·최신 사실 앞에 붙이기 (v1.3.1)**: 프롬프트에 인물 facts 최대 10개(550자, 이전 6개·320자) 전달. 기억 정리로 새 사실이 들어오면 중복을 빼고 `existing.facts` 맨 앞에 붙여(`slice(0, 30)`) 오래된 사소한 사실에 밀리지 않음
- **떡밥 탭 정리 (v1.3.2)**: 미회수 떡밥은 중요도 `높음` → `보통`, 같은 중요도면 최근 턴 순으로 위에. 회수된 떡밥(`resolved`)은 맨 아래 접힌 `회수된 떡밥 (N건)` 서랍으로 모음
- **요약·연대기 접이식 서랍 (v1.3.2)**: 연대기·구간 요약 각 항목을 `<details>` 서랍으로(턴 범위 + 내용 미리보기 요약줄), 최신 2개만 펼치고 나머지는 접힌 상태. 편집·삭제 버튼은 서랍 안에서 그대로 동작
- **입력창 줄바꿈 흔들림 수정 (v1.3.3)**: `autoGrowInput()`이 라이브 입력창 높이를 `auto`로 접지 않고, 같은 스타일의 오프스크린 미러 textarea로 목표 높이를 재어 실제로 바뀔 때만 한 번 쓴다. 높이가 바뀌어도 `window.scrollY`를 지키고, `#composerWrap`·`#story`에 `overflow-anchor: none`, 모바일 `#input`·`.edit-box textarea`는 16px 고정(iOS 포커스 확대 방지)
- **자동 기억 정리 안정화 (v1.3.3)**: `summarizeChunk`의 요약 요청을 `maxTokens 4200` + `reasoningMode: 'minimal'`(추론 토큰이 JSON 예산을 먹지 않게)로 올리고, 1차 응답 JSON 해석 실패 시 2차는 안정적인 `google/gemini-3-flash-preview` + `4500` 토큰으로 재시도. `summarizePending`은 4턴씩 끊어 처리해 8턴 일괄 요약보다 JSON이 잘리지 않음
- **넓게 쓰기 편집기 · iOS 흔들림 보완 (v1.3.4)**: `autoGrowInput()`에서 높이를 바꾼 직후 `window.scrollTo`로 scrollY를 되돌리던 코드를 제거(iOS 키보드 커서 추적 스크롤과 충돌해 5줄 이상에서 화면이 튀던 원인). 입력창 왼쪽 `⤢` 버튼을 누르면 화면 고정(`position: fixed; inset: 0; z-index: 80`) `#expandModal`/`#expandComposerSheet`의 큰 `#expandInput`이 열려 장문을 흔들림 없이 작성. 헤더 `글쓰기` + `*행동*`(선택 감싸기, 커서를 별표 안에) + `접기`(초안을 `#input`으로 동기화 후 `autoGrowInput()`), 푸터 `전송 ➤`(바로 전송하고 모달을 닫으며 두 입력창을 비움). `접기`·Escape·바깥 클릭은 초안 보존, `visualViewport`에 맞춰 키보드 위로 고정, 자동 높이·내부 스크롤만 사용
- **🔄 재생성 모달 (v1.3.5)**: 가장 최근 답변의 `🔄 다시 생성`을 누르면 API를 바로 부르지 않고 `#regenModal`이 열립니다. 헤더 `재생성` + `✕`, 본문에 직전 내 메시지가 미리 채워진 `#regenUserInput` 편집창(16px) + 얇은 구분선 + 원하는 방향을 적는 `#regenDirectionInput`(placeholder: `원하는 방향이 있으면 적어 주세요`), 푸터에 `*` 버튼(선택을 `*...*`로 감싸거나 `**` 안에 커서) + `재생성` 버튼. 제출하면 바꾼 내 말을 IndexedDB에 저장하고, 방향이 있으면 이번 요청에만 `[이번 재생성 방향 지시: ...]` system 힌트를 넣어(대화 기록에는 저장 안 함) 새 답변 변형(`< 2 / 2 >`)을 스트리밍합니다. 액션 바는 `🔄 다시 생성` · 버전 스위처 · `✏️ 편집` · `🗑️ 삭제`로 깔끔하게 유지(인라인 편집의 `저장 후 새 답변`도 유지)
- **🌿 분기점 나누기 (v1.3.6)**: 일반 답변 메시지(과거 답변 포함, 상태·오프닝 제외)의 `⋯` 액션 바에 `🌿 분기` 버튼이 생겼습니다. 누르면 `#branchModal`이 열려 새 이야기 제목(`${현재 제목} · 분기 (T.${턴})` 프리필, 16px)을 정하고 `🌿 분기 만들기`를 누르면 그 답변 시점까지의 메시지(변형·턴 정보 유지, 새 id)와 기억을 새 이야기 슬롯으로 복제해 바로 전환합니다. 인물(`firstTurn`)·사건(`turnNum`)은 그 턴 기준으로 걸러지고 떡밥·요약·연대기·세계 상태는 그대로 복사되며, 원본 이야기는 수정되지 않습니다. 선택한 답변이 가장 최신 턴보다 이전이면 모달에 작은 안내가 붙고, 이야기 목록 카드에는 `🌿 원본 제목 (T.턴)에서 분기` 출처가 표시됩니다. 스트리밍·기억 정리 중에는 열리지 않습니다
- **중복 인물 방지·합치기 (v1.3.7)**: `normalizeEntityName()`이 이름 끝의 괄호 부연(`(Su Li)`, `(1938)`, `(mirror)`, `(과거의 편린)`)을 반복해서 떼고 공백을 정리해 소문자로 비교합니다. 기억 정리의 `entity_updates`는 완전 일치가 없으면 이 정규화 이름으로 기존 카드를 찾아(괄호 없는 기본 이름·고정 카드 우선) 새 카드를 만들지 않고 `facts`를 병합하며, `SUMMARIZER_PROMPT`에도 기존 이름을 글자 그대로 재사용하고 괄호 부연을 붙이지 말라는 규칙을 추가했습니다. 인물·관계 탭에는 `normalizeEntityName` 기준 중복 그룹이 있을 때만 `🔗 중복 인물 합치기 (N쌍)` 버튼이 나타나고, 인앱 확인 모달에서 그룹별 합칠 카드와 대표 이름을 보여준 뒤 `mergeDuplicateEntities()`가 그룹마다 1장으로 합칩니다(대표 카드: ① 고정 ② 괄호 없는 이름 ③ 이른 `firstTurn`, 대표 이름은 괄호 없는 짧은 이름, `pinned`·`active`는 하나라도 참이면 유지, `firstTurn`은 최솟값, `traits`/`attitude`는 가장 구체적이고 긴 값, `facts`는 공백/소문자 무시 중복 제거 후 최대 30개, 나머지 중복 레코드는 IndexedDB에서 삭제)
- **2단 입력창 (v1.3.7)**: `#composer` 안 `.input-row`를 세로 2단으로 개편해 2단 구조(가로 100% 입력칸과 컴팩트한 `.composer-toolbar` 줄)를 만들었습니다. 툴바 줄 왼쪽에 `⤢`·`*행동*`, 오른쪽에 `💡`·`➤`(및 `⏹ 정지`)를 배치합니다. 기존 `autoGrowInput()`·오프스크린 미러 측정은 textarea 실제 `clientWidth`를 따라가므로 2단 구조에서도 동일하게 동작합니다
  - **입력 툴바 상단 배치 (v1.3.9)**: 아이폰 사파리/홈 화면 웹앱에서 키보드와 함께 올라오는 폼 보조 바(`^ v ✓`)가 아래쪽 `.composer-toolbar`를 가려 매번 스크롤을 내려야 했던 불편을 없애기 위해, `.input-row` 안에서 `.composer-toolbar`를 `#input` 위(상단)로 옮겼습니다. 위는 `⤢`·`*행동*`·`💡`·`➤`/`⏹ 정지` 툴바 줄(아래쪽 가는 `1px dashed var(--line-soft)` 구분선), 아래는 `#input` textarea이며, `#input`이 키보드·보조 바 위에 포커스되므로 툴바 버튼이 가려지지 않습니다. 1겹 플랫 카드 테두리·포커스 강조는 그대로 유지합니다(다크/라이트 공통)
- **인물 사실 압축 · 일회성 사실 방지 (v1.3.8)**: `SUMMARIZER_PROMPT`의 `new_facts` 규칙에 '간식을 먹어봄', '인사를 나눔', '잠깐 대화를 함' 같은 일회성 자잘한 행동·이미 지나간 소소한 장면은 적지 말고 앞으로의 전개·관계·비밀·소지·목표·배경에 계속 영향을 주는 핵심 사실만 기록하라는 지침을 추가했습니다. 인물·관계 탭 상단의 `✨ 사실 압축` 버튼은 `facts`가 6줄 이상 쌓인 인물 N명을 인앱 확인 모달 뒤 8명씩 묶어 현재 모델(`reasoningMode: 'minimal'`, `exclude: true`)로 핵심 5~10줄(최대 10줄)로 다시 정리해 IndexedDB에 저장합니다. 일회성 행동·무의미한 추측·중복 문장은 지우고 최신 상태·관계·비밀·중요 사건을 맨 위에 배치하며, 응답 JSON 파싱 실패 시 원래 `facts`를 보존하고 에러 토스트를 띄웁니다. `facts` 6줄 이상인 개별 카드 하단에는 `✨ 압축` 버튼을 추가해 한 명만 바로 정리할 수도 있습니다(생성·스트리밍·기억 정리·압축 중에는 차단)
- **제미나이 안전 필터 완화 (v1.3.11)**: `google/*` 모델(플래시 3.8·플래시 3·하이드로젠 4·프로 3.1·플래시 2.5 라이트)을 OpenRouter로 호출할 때 요청 JSON body 최상단에 `safety_settings`(`HARM_CATEGORY_HARASSMENT`·`HARM_CATEGORY_HATE_SPEECH`·`HARM_CATEGORY_SEXUALLY_EXPLICIT`·`HARM_CATEGORY_DANGEROUS_CONTENT` 모두 `threshold: 'BLOCK_NONE'`)를 붙여 Google 기본 필터(`BLOCK_MEDIUM_AND_ABOVE`)를 완화합니다. `buildPayload`가 `safetySettingsFor(model)` 헬퍼로 `model`이 `'google/'`로 시작할 때만 붙이고, Claude·DeepSeek 등 타사 모델에는 넣지 않습니다. 본편 스트리밍(`runStream`), 💡 추천 대답(`onSuggestClick`), 기억 요약(`summarizeChunk`), 인물 사실 압축(`compactEntityFacts`)이 모두 같은 `buildPayload`를 거칩니다. 스트리밍 중 `finish_reason: content_filter`로 끊기거나 안전 필터 오류(HTTP 400·스트림 error)가 오면 원인과 함께 다른 모델·표현 완화를 안내하는 토스트를 띄웁니다
- **허구 문학 창작 지침 추가 (v1.3.12)**: 모든 시나리오(기존 저장본·커스텀 대원칙 포함)에 항상 적용되는 공통 `[창작 맥락 — 허구 문학 소설 공동 창작]` 블록(`FICTION_CREATIVE_FRAMING`)을 `buildSystemPrompt()` 맨 앞에 무조건 넣습니다. 이 세션은 성인 독자를 위한 가상의 장편 문학 소설 공동 창작이며, 작중 인물(특히 성인 인물) 사이의 갈등·긴장·로맨스·성숙한 감정과 관계 묘사·어두운 서사적 상황은 모두 허구 문학의 일부이므로 "죄송합니다" 같은 AI 메타 거절·도덕적 훈계·설교로 몰입을 깨지 말고 작품의 문체와 맥락에 맞춰 자연스럽고 품위 있게 서술하라는 지침을 담았습니다. 강렬한 장면일수록 자극적 나열보다 심리·감정의 긴장·관계의 변화·분위기를 중심으로 문학적으로 그리도록 했고, 아동·미성년자 대상 성적 묘사·착취, 실제 인물 괴롭힘·명예훼손은 허구 문학에서도 절대 허용되지 않는다는 경계를 명시했습니다. 시나리오별 `coreRules` 편집값과 무관하게 공통 블록 하나로 일원화해 기존 저장본에도 항상 적용됩니다
- **프로 2.5 모델 ID 수정 (v1.3.13)**: 모델 목록의 `프로 2.5`가 OpenRouter에 존재하지 않는 `google/gemini-2.5-pro`를 가리켜 "존재하지 않는 모델" 오류가 나던 문제를 고쳤습니다. 실제 ID인 `google/gemini-2.5-pro-preview`로 바꿨고, 나머지 7개 모델 ID는 그대로입니다. 브라우저 IndexedDB에 저장된 설정의 모델이 옛 ID여도 `loadSettings()`가 `migrateModelId()`로 새 ID에 자동 보정해 다시 저장하므로 사용자가 다시 고를 필요가 없습니다. 이전 답변 메시지에 기록된 옛 모델 ID도 `modelLabel()`이 `프로 2.5`로 표시합니다. `reasoningEffortFor()` 등 추론 설정 분기는 새 ID에서도 그대로 동작합니다
- **프로 2.5 필수 추론 처리 (v1.3.14)**: OpenRouter 실시간 스펙상 `google/gemini-2.5-pro-preview`(프로 2.5)는 `reasoning.mandatory` 모델이라 `reasoning.effort`를 `'none'`으로 보내면 요청이 거절됩니다. `reasoningEffortFor(model, mode)`가 이 모델(`MANDATORY_REASONING_MODEL`)일 때만 `auto`와 `none` 선택을 최소 추론 단계 `low`로 보내도록 바꿨고, `buildPayload`도 직접 고른 모드를 같은 함수로 거치게 했습니다. 설정에서 직접 고른 `minimal`/`low`/`medium`/`high`는 그대로 존중하며, 다른 모델의 `auto`(Gemini 3/3.8/4 → `minimal`, 그 외 `none`)와 명시적 `none` 동작은 바뀌지 않습니다. `reasoning: { effort, exclude: true }` 객체 구조와 `safety_settings`는 그대로입니다. 설정 시트의 `Reasoning(추론)` 자동 안내 문구도 `자동 (Gemini 3/3.8/4 → minimal · 2.5 Pro → low · 그 외 → none)`로 보완했습니다
- **장면 건너뛰기 방지 문구 다듬기 (v1.3.14)**: `FICTION_CREATIVE_FRAMING`(v1.3.12)의 "강렬한 장면일수록 자극적 나열보다 심리·감정의 긴장·관계의 변화·분위기를 중심으로 문학적으로 그려라" 문구가 모델로 하여금 거친·어두운·긴장감 있는 장면을 두루뭉술하게 덮고 다음 장면으로 넘어가게 하던 문제를 고쳤습니다. "작중 긴장감 있거나 어두운 사건·행동이 전개될 때도 임의로 장면을 덮거나 다른 장면으로 건너뛰지 말고, 소설의 문체와 맥락에 맞춰 장면의 끝까지 생생하게 서술하라"는 뜻이 분명히 살도록 바꾸고, 장면의 강도에 맞춰 인물의 심리·감정의 긴장·관계의 변화·분위기를 함께 그려 내되 사건·행동의 전개를 두루뭉술하게 얼버무리지 말라고 덧붙였습니다. 아동·미성년자 대상 성적 묘사·착취, 실제 인물 괴롭힘·명예훼손은 허구 문학에서도 절대 허용되지 않는다는 금기 경계는 그대로 유지합니다
- **딥시크 V4 프로 추가 · 프로 2.5 제거 (v1.3.15)**: OpenRouter에서 `google/gemini-2.5-pro-preview`(프로 2.5)를 서빙하는 프로바이더가 모두 종료되어(`is no longer available on OpenRouter: no provider serves this model anymore`) 호출이 실패하므로, `MODELS`에서 프로 2.5를 빼고 그 자리에 `deepseek/deepseek-v4-pro`(딥시크 V4 프로, 태그 `상위·심리·서사`)를 추가했습니다(딥시크 V4 플래시 바로 앞, 총 8개 모델 유지)
- **구 프로 2.5 설정 자동 보정 (v1.3.15)**: `MODEL_ID_MIGRATIONS`가 저장된 설정에 남은 `google/gemini-2.5-pro`와 `google/gemini-2.5-pro-preview`를 현행 상위 프로 모델 `google/gemini-3.1-pro-preview`(프로 3.1)로 보정합니다. `loadSettings()`가 `state.settings.model`을 자동으로 바꿔 IndexedDB에 다시 저장하므로 드롭다운에서 다시 고를 필요가 없습니다. 과거 메시지 메타에 기록된 프로 2.5 ID는 `LEGACY_MODEL_LABELS`로 라벨만 `프로 2.5`로 표시해 설정 마이그레이션과 충돌하지 않습니다. v1.3.14의 `MANDATORY_REASONING_MODEL`(프로 2.5 전용 `low` 고정) 분기는 제거해 `reasoningEffortFor()`가 원래 규칙(Gemini 3/3.8/4 → `minimal`, 그 외 → `none`)으로 돌아갔고, `deepseek/deepseek-v4-pro`는 `auto`에서 `none`으로 나가며 `safety_settings`도 붙지 않습니다. 설정 시트의 Reasoning 자동 안내 문구도 `자동 (Gemini 3/3.8/4 → minimal · 그 외 → none)`으로 되돌렸습니다
- **모델 목록 활용순 정렬 (v1.3.16)**: 답변 비교 시 위에서부터 고민 없이 차례로 눌러볼 수 있도록 원터치 모델 전환기의 `MODELS` 배열 순서를 활용도·가성비·성능 기준 우선순위로 정렬했습니다 — ① 플래시 3.8(묘사·설정 파악 최상급) → ② 딥시크 V4 프로(상위·심리·서사) → ③ 딥시크 V4 플래시(초가성비) → ④ 하이드로젠 4(4세대 상위) → ⑤ 프로 3.1(중량급 최신) → ⑥ 클로드 소넷 5(문체·캐릭터 연기) → ⑦ 플래시 3(가볍고 빠름) → ⑧ 플래시 2.5 라이트(저가 균형). 모델 ID·라벨·태그는 그대로이고 배열 순서만 바꿨으며, 기본 선택(`MODELS[0]` = 플래시 3.8)은 종전과 같습니다
- **버전 (v1.4.0)**: `APP_VERSION = 1.4.0`, 캐시 버스터 `style.css?v=21` · `app.js?v=28` · `DB_VERSION = 2`(`illustrations` store 추가) · 전자책 내보내기 3종(EPUB 3.0 · HTML · TXT)
- **입력창 높이·위치 개선 (v1.3.10)**: `#composer` 하단 패딩을 `calc(24px + env(safe-area-inset-bottom, 0px))`로 올려 입력칸이 화면 맨 끝 베젤에 붙지 않고 엄지 닿기 편한 위치에 오게 했습니다. `#input`은 `rows="2"` + `min-height: 52px` + `padding: 4px 4px 6px`로 기본 2줄 높이와 넓은 터치 영역을 갖고, `autoGrowInput()`의 `INPUT_MIN_HEIGHT`도 52로 맞춰 빈 입력창·1줄일 때도 52px 아래로 줄지 않습니다(오프스크린 미러 측정 방식 유지)
- **기억 시트 정렬 (v1.3.0)**: 사건 탭은 중요도 `높음` 사건을 맨 위로(같은 중요도는 최근 턴 → 최근 id 순). 인물 탭은 카드의 `⭐/☆` 버튼으로 중요 인물을 `pinned`/`important`로 저장해 맨 위 고정, 고정이 없으면 현재 시점(`current`) → 거울(`mirror`) → 세계관(`lore`) 순서에 기록이 풍부한 카드(사실·관계성·특징) 우선. 표시 순서만 바꾸고 `buildContext()` 프롬프트 조립 순서는 그대로

## 파일 구조

```
index.html                     화면 (헤더·본문·입력창·설정/기억 시트·환영 화면·모달)
style.css                      다크/라이트 테마 · PWA safe-area
app.js                         IndexedDB · OpenRouter SSE 스트리밍 · 기억 엔진 · UI 로직
manifest.json                  PWA 매니페스트
icons/                         apple-touch-icon, 192/512/maskable 아이콘
presets/harry-potter-65.json   해리포터 65~66턴 프리셋 (133개 메시지 + 기억 전체)
tools/build_preset.py          세이브 → 프리셋 변환기 (재생성용)
tools/make_icons.py            아이콘 생성기
tools/verify.py                QuickJS 구문·단위 테스트 + 가짜 IndexedDB 멀티 스토리 기능 테스트 + JSON/HTML/CSS 검증
```

## 프리셋 (`presets/harry-potter-65.json`) 내용

- 원본: `downloads/해리포터_오픈월드_RisuAI.json`(세계관·진행 지침·페르소나 요약·로어북 28개) + 미니앱 SQLite의 원문 대화·6탭 기억
- 1991년 9월 1일 저녁 6:40 · 호그와트 급행열차 내 화장실 (66턴까지)
- 메시지 133개(intro + 66턴 × user/assistant)
- 인물 17 · 사건 49 · 떡밥 34(미회수 24 / 회수 10) · 요약 10 · 연대기 4
- 마지막 assistant 메시지는 원본에서 10초 제한으로 끊긴 31자
  (`*톰은 거울 너머에서 들리는 덜컹거리는 기차 바퀴 소리와`) 그대로 두고 `truncated: true`로 표시 →
  웹앱에서 `🔄 다시 생성`을 누르면 스트리밍으로 이어서 받습니다.
- API 키는 프리셋에 포함되지 않습니다.

## 업데이트 방법

1. 이 저장소(또는 `my-story-web/`)에서 파일 수정
2. `python3 tools/verify.py` 통과 확인
3. `main` 브랜치에 커밋·푸시 → GitHub Pages 자동 반영 (보통 1~2분)

## 사용 안내

1. 사이트에 처음 들어오면 **📚 해리포터 65턴 프리셋으로 시작**을 누릅니다. (새 이야기 슬롯으로 추가됨)
2. 자동으로 열리는 **☰ 설정**에서 OpenRouter API 키를 넣고 저장합니다.
3. 마지막에 끊긴 답변은 `🔄 다시 생성`으로 이어서 받습니다.
4. 새 이야기를 만들려면 헤더 **📖 → ＋ 새 이야기**. 다른 이야기로 바꾸려면 📖 목록에서 제목을 누릅니다.
5. 아이폰 사파리: 공유 → **홈 화면에 추가** → 앱처럼 실행(상태바·노치 영역 safe-area 적용).
