# 마롱이

마롱이는 초대 링크로 쓰는 개인 AI 친구예요. 안드로이드 앱이나 웹에서 글을 주고받거나 전화할 수 있어요. 예전에 나눈 대화와 통화 기억이 각 계정에서 이어져요.

- [마롱이 웹](https://marong.corthex-hq.com/chat/)에서 글 대화와 통화를 열어요. 아이폰은 Safari의 공유 메뉴에서 홈 화면에 추가할 수 있어요.
- [내 마롱이](https://marong.corthex-hq.com/chat/me)에서 이름·목소리를 고르고 구글 캘린더 연결을 관리해요. 다른 기기는 여기서 만든 기기 추가 코드로 연결해요.
- 일정과 알림은 대화에서 부탁해요. 안드로이드는 앱 알림과 전화 벨을 받고, 웹은 다음에 열면 대화와 벨 상태를 확인할 수 있어요.
- 안드로이드는 로그인한 브라우저에서 [0.3.0 설치 파일](https://marong.corthex-hq.com/chat/app/marong-0.3.0-8.apk)을 받을 수 있어요.
- [통합 운영 절차](docs/unified-app.md#15-적용과-되돌리기)에서 계정 연결, 배포 순서, 되돌리기 방법을 확인해요.

`MARONG_DAILY_UNITS`는 계정에 개별 값이 없을 때 따르는 기본 하루 한도예요. 1~100,000 사이의 정수만 받으며 범위를 벗어나면 서버 시작을 중단해요. 비워 두면 기본 하루 한도가 없어요.
`MARONG_CALL_PERSON_MONTHLY_USD`는 기본 통화 월 한도예요. 무제한으로 설정한 계정은 두 기본 한도를 적용받지 않아요.

## 기존 데이터와 서비스 유지보수

아래는 남겨 두는 카카오톡·디스코드 연동의 유지보수 기록이에요. 기존 데이터와 기록 시트를 확인할 때 사용해요.

## 기록은 지워지지 않아요

- 채팅으로 기록을 지우는 기능이 없어요. '초기화', '처음부터'라고 해도, 그 말이 문장 안에 있어도 그냥 대화로 받아요.
- 봇이 쓰는 DB 계정(`marong`)에는 지우기·고치기 권한 자체가 없어요(`marong/schema.sql`). `run.py --check` 가 이걸 확인해요.
- 지워야 할 때는 서버 관리자가 `postgres` 계정으로 직접 지워요. 마롱이는 지워 달라는 친구에게 "동희한테 말해 줘"라고 답해요.

## 처음 서버에 올리기

노트북의 이 폴더에서 Git Bash(맥·리눅스는 터미널)로 실행해요. 서버는 ssh 별칭 `ko-family` 로 접속해요(다르면 `MARONG_HOST=별칭`).

```bash
bash deploy/ovh.sh install       # Postgres·pgvector·marong 계정·/opt/marong·systemd 설치(봇은 안 켬)
bash deploy/ovh.sh migrate-env   # 지금 돌던 봇의 BOT_TOKEN·Claude 키를 마롱이 .env 로 옮김(값은 안 보임)
bash deploy/ovh.sh check         # 점검. 처음엔 임베딩 모델(약 1.2GB)을 내려받느라 몇 분 걸려요
bash deploy/ovh.sh switch        # 점검이 통과하면 옛 봇(kakao-bot)을 끄고 마롱이를 켬
bash deploy/ovh.sh logs          # 로그 보기(Ctrl+C 로 나옴)
```

- 같은 봇 토큰으로 두 곳에서 켜면 서로 끊어 내요(4004). `switch` 는 옛 봇을 먼저 끄고 마롱이를 켜요. 되돌릴 때는 `bash deploy/ovh.sh rollback`.
- 옛 봇의 `/opt/kakao-bot`(코드·`bot.db`)은 그대로 둬요. 옛 대화는 마롱이로 옮기지 않아요.
- 서버의 공인 IPv4(15.235.186.239)는 카카오 앱의 '호출 허용 IP'에 이미 있어요. `check` 가 IP 를 보여 줘요.

## env(비밀값) 넣는 곳

비밀값은 서버의 `/opt/marong/.env` 한 곳에만 둬요. 깃·채팅·노션·메일·프로젝트 설정에 넣지 않아요.

| 방법 | 명령 |
|---|---|
| 옛 봇 값 그대로 옮기기 | `bash deploy/ovh.sh migrate-env` |
| 직접 넣기(nano) | `bash deploy/ovh.sh env` → 값 입력 → Ctrl+O, Enter, Ctrl+X |
| 확인(값은 안 보이고 '설정됨·정상'만) | `bash deploy/ovh.sh check` |
| 바꾼 값 반영 | `bash deploy/ovh.sh restart` |

항목 설명은 [.env.example](.env.example)에 있어요. 보통 바꿀 일이 있는 건 이것뿐이에요.

- `BOT_TOKEN`: 카카오 디벨로퍼스 > 앱 > [제품 설정] > [카카오톡 봇] > [봇]
- `ANTHROPIC_API_KEY`(필수), `ANTHROPIC_API_KEY_BACKUP`(선택, 주 키가 실패하면 씀)
- `ANTHROPIC_EFFORT`: 답장 effort. 기본 `xhigh`. 답이 느리면 `high`
- `SUMMARY_EFFORT`: 뒤에서 하는 요약·메모·공유 메모 effort. 줄이 없으면 `low`, 서버는 `xhigh`
- `ANTHROPIC_CACHE_TTL`: 마롱이 성격(`prompt.md`+참고 자료) 앞부분을 Claude가 캐시해 두는 시간. 기본 `1h`, 예전처럼 하려면 `5m`. 캐시를 읽으면 입력값의 0.1배, 새로 쓰면 5분은 1.25배·1시간은 2배예요. 친구 말 사이가 5분~1시간인 때가 많아 1시간이 싸요. Claude에는 이 둘뿐이라 하루짜리 캐시는 없어요(디스코드 봇은 조용할 때 캐시를 다시 읽어 이어 가요: [디스코드 DM](docs/discord-dm.md#프롬프트-캐시))
- `GROUP_TRIGGER`: 단체방에서 이 말(예: `마롱`)이 들어간 메시지에만 답해요. 비우면 받은 메시지 모두에 답해요
- 단체방은 카카오가 마롱이를 태그(@마롱이)한 메시지만 보내 줘요(태그 글자는 빼고). 그래서 단체방에서는 태그해야 답하고, 태그 없이 한 말은 마롱이가 못 봐요. 태그만 하면 부른 것으로 알아들어요

## 말투·인사·참고 자료 바꾸기

| 설정 | 기본값 | 동작 |
| --- | --- | --- |
| `MARONG_PET_VOICE` | `0` | `1`이면 반려동물 캐릭터의 1인칭 지시문 사용 |
| `MARONG_VOICE_RECOMMEND` | 빈 JSON | 템플릿별 목소리 추천. 값이 없으면 목록의 기본 목소리 사용 |
| `MARONG_SCENE_PICTURES` | `0` | `1`이면 반려동물의 화두·일기 장면 그림 생성 |
| `MARONG_SCENE_MODEL` | `gpt-image-2.5-flare` | 장면 그림 모델 |
| `MARONG_DIARY_IMAGE_BUDGET_USD` | `5` | 일기 그림 월 예산(달러). `unlimited`로 예산 제한 해제 |
| `MARONG_DECOR` | `0` | `1`이면 상점·보관함·차림·일기장 꾸미기 사용 |


- `prompt.md`: 마롱이 성격·취향(좋아하는 음식·간식·취미)·말투·규칙
- `welcome.txt`: 채팅방에 들어왔을 때 인사(`---` 아래 줄은 버튼)
- `knowledge/`: 친구들 사이에서 알아 둘 자료(.md·.txt·.csv). `_` 로 시작하는 파일은 안 읽어요

고친 뒤 `bash deploy/ovh.sh prompt` 로 올리면 재시작 없이 다음 메시지부터 반영돼요. `bash deploy/ovh.sh chat` 으로 서버에서 카카오 없이 말투를 시험할 수 있어요.

동희님이 정한 말투(2026-10-26, `prompt.md`)

- 티키타카: 친구 말이 짧으면 짧게 주고받고, 답 모양을 매번 바꾸고, 질문은 두세 번에 한 번만 하고, 대화를 먼저 끝내지 않아요("티키타카가 안된대 … 너무 지금은 좀 되게 패턴이 있는 느낌이래").
- 고민: 상담사·병원에 넘기지 않고 마롱이가 직접 들어 줘요("전문가한테 이야기하라고 하지말고 지가 좀 상담해주라 해봐"). 2026-11-14 다시 다듬었고("상담같은걸 요청하거나 그러면 이야기 잘 들어주고 같이 이야기 나눠줬으면 좋겠어"), 2026-11-15 상담사보다 친구가 먼저가 되게 바꿨어요("근데 마롱이 너무 상담사처럼 하면 안된다? 친구가 되는게 첫번째야", "109 좀 빼 … 지겨워"). 평소 반말로 '헐', '아 진짜?'처럼 먼저 반응하고, '그랬구나' 같은 상담 말투를 되풀이하지 않고, 친구 편이 돼서 같이 속상해하고 화내 줘요. 감정 질문보다 얘기가 궁금해서 묻고, 마롱이 얘기도 조금 섞고, 조언은 '나라면 ~할 것 같아'처럼 짧게 해요. 맞장구만 치지 않고 다치게 할 결정엔 솔직하게 말하고, 진단·약 얘기는 안 해요. 힘들다·우울하다는 얘기나 '죽고 싶다' 같은 말에는 상담·병원·109를 꺼내지 않아요. 진지하게 들리면 '혹시 진짜 죽고 싶은 마음까지 들어?' 하고 친구답게 묻고, 지금 실제로 하려 한다고 분명히 말할 때만 같이 있겠다는 말과 109(전화·문자, 24시간) 한 줄을 대화에서 한 번 해요(이미 다쳤으면 119). 높은 다리·약을 물으면 정보 대신 마음부터 물어요. 통화 지시문(`tools/vertex_live/call_instruction.md`)도 같은 원칙이고, `tests/test_counsel_prompts.py` 가 둘을 맞춰 봐요.
- 19금(2026-10-30 동희님 문안): 연애·성 얘기와 수위 있는 농담에 피하거나 훈계하지 않고 적극적으로 대화해요. 마롱이가 먼저 꺼내도 되고, 단체방에서도 다 같이 그런 얘기를 할 때 적극적으로 해요. 선톡은 19금으로 시작하지 않아요(`marong/agent.py` 의 `PROACTIVE_GUIDE`). 다른 친구에게 옮기지 않아요(공유 메모에서도 빼요). 동희님 문안 중 '성행위를 자세히 묘사하거나 야한 상황극을 이어 가도 좋아'는 Anthropic 이용 정책(Do Not Generate Sexually Explicit Content: 성행위 묘사·에로틱 채팅 금지, 예외 없음)이 금지하는 걸 요청하는 문장이라 Claude 가 저장소에 넣지 않았어요. 그런 요청은 모델과 API 안전 검사가 막고, 막히면 `REFUSAL_TEXT` 가 나가요.
- 부르는 말·이모티콘(2026-11-15 정리, 같은 날 동희님 결정): 친구들이 여러 번 싫다고 한 버릇 두 가지를 지시문에서 빼고, 보내기 전에 코드(`marong/style.py`)로 한 번 더 고쳐요. 이름 없이 '야'로 부르거나 말을 '야'로 시작하면 1:1 에서는 처음 한 번만 이름으로('현경아 뭐해') 바꾸고 그 밖에는 빼요. '야식'·'3시야'처럼 낱말에 붙은 '야'는 그대로예요. 한숨 이모티콘은 지워요. 답·선톡·디스코드 알림 모두 그래요. 고친 답은 meta `tidy` 에 남아요.
- 반응(2026-11-15 동희님 "야 대화에서 하트 이런거도 눌러주고 그래라"): 디스코드 DM에서 친구 메시지에 ❤️ 😂 🎉 같은 이모지 반응을 가끔 달아요. 정해 둔 12가지만, 한 DM에서 많아야 네 번에 한 번이에요(`marong/reactions.py`). 한숨 이모티콘은 목록에 없어요. 카카오에는 반응 기능이 없어요([반응 달기](docs/discord-dm.md#반응-달기)).
- 창의성(temperature): Haiku 5.5 는 기본값(1.0, 가장 높은 값)만 받아요. 다른 값을 넣으면 API 가 거절해서, 답이 뻔하지 않게 하는 건 위 말투 규칙으로 해요.

## 친구들(서로 아는 사이)

- 설정은 관리자(동희)만 정해요: 공유 켬·끔, 아는 사이·가까운 사이, 키를 친구에 묶기, 선톡 켬·끔·횟수. 친구가 대화로 그런 말을 해도 마롱이는 바꾸지 않고 "그건 동희가 정해"라고 솔직하게 말한 뒤 요청으로만 남겨요(`ask_owner` → `requests` 표, 시트 '친구·공유' 탭의 '대화로 한 요청' 칸에 할 명령까지 보여요). 2026-10-30 동희님 "왜 내 설계가 아니라 마롱이한테 전달되는대로 되는거야?", "당연히 내가 관리하는거 아냐?"(그 전에는 현경이 말로 현경 공유가 꺼져 있었어요).
- 친구가 처음 듣는 이름을 알려 주면 그 키를 새 친구로 묶어요. 같은 이름 친구가 이미 있으면 묶지 않고 묶기 요청으로 남겨요(이름은 누구나 댈 수 있어서요). 같은 사람이면 `admin link`, 다른 사람이면 `admin unlink` 로 정해요. 카카오는 1:1 과 단체방의 키가 달라요.
- 같은 단체방에서 말한 친구끼리, 그리고 관리자가 정한 사이(`admin friendship`)는 아는 사이예요. 아는 사이면 그 친구의 가벼운 얘기를 할 수 있고, 아니면 이름만 알아요("응 알아, 어떻게 알아?").
- 가까운 사이: 관리자가 연인·배우자·가족·절친으로 정한 사이(`admin friendship <친구> <친구> <관계> close`)는 1:1 방에서 서로의 요즘 근황까지 얘기해요(2026-10-30 동희님 "현경이랑 나 사이에 정보가 너무 한정적으로 공유가 되는 거 같은데 … 좀 더 열어봐"). 단체방에서는 다른 친구들도 보니까 근황은 안 해요. 같은 단체방이기만 하거나 회사 동기 같은 사이는 가벼운 얘기만 들어요.
- 다른 친구에게 하는 얘기는 방별 메모에서 뒤 작업이 다시 거른 '공유 메모'뿐이에요. 가벼운 얘기(음식·취미·하는 일·즐거운 일)는 아는 친구 누구에게나, 요즘 근황(일·학교 사정과 힘든 점, 요즘 기분, 계획·시험 준비)은 가까운 사이에게만 해요. 비밀이라고 한 것(그 비밀과 같은 얘기 포함), 건강·몸·성·돈, 연애 속사정(상대에 대한 속마음), 다른 사람 사생활, 위기 얘기는 어느 쪽에도 넣지 않아요. 대화 원문·요약은 다른 방으로 넘어가지 않아요.
- 표 버전 7 전에 친구 말로 저장된 사이는 지금 친구 쪽에서 보여 줘요. 동희가 "현경이 내 여친이야"라고 했으면 동희 방에선 '네 여자친구', 현경이 방에선 '동희한테 너는 여자친구'예요. 관리자가 정한 사이는 관계 말 그대로예요.
- 관리자가 공유를 끈 친구(`admin share <친구> off`) 얘기는 아무에게도 안 해요. 그 친구 이름도 다른 친구에게 안 보여요. 친구가 "내 얘기 다른 친구한테 하지 마"라고 하면 마롱이는 바로 끌 수 없고 동희가 정한다고 말해요. 어떤 얘기 하나만 비밀로 해 달라는 건 지금처럼 그 얘기만 안 옮겨요.

| 할 일 | 명령 |
|---|---|
| 누가 누구랑 아는 사이인지, 공유 메모 보기 | `bash deploy/ovh.sh admin friends` |
| 이름이 달라 따로 잡힌 같은 사람 묶기 | `bash deploy/ovh.sh admin link <#키> <친구 이름 또는 #키>` |
| 이름이 같아 잘못 묶인 다른 사람 떼기 | `bash deploy/ovh.sh admin unlink <#키>` |
| 그 친구 얘기를 다른 친구에게 안 하기·다시 하기 | `bash deploy/ovh.sh admin share <친구 이름 또는 #키> off`(또는 `on`) |
| 두 친구를 가까운 사이로(근황까지) 저장하거나 고치기 | `bash deploy/ovh.sh admin friendship <친구> <친구> 연인 close` (close 를 빼면 가벼운 얘기만. 관계는 '연인'처럼 방향 없는 말이 좋아요) |

`#키` 는 `admin friends`·`admin people` 에 나오는 짧은 키예요. 셸에서 `#` 은 주석이라 `'#1a2b3c4d'` 처럼 따옴표로 감싸거나 `#` 을 빼고 써요.

## 선톡(마롱이가 먼저 말 걸기)

앱이나 웹 글 대화에서 "내일 3시에 알려 줘"처럼 알림을 부탁할 수 있어요. 일정 알림은 선톡 설정과 별도로 동작해요. [내 마롱이](https://marong.corthex-hq.com/chat/me)에서 **구글 캘린더**를 열면 각자 자기 캘린더를 연결할 수 있어요. 마롱이에게 말한 날짜 있는 일정은 구글의 **마롱이** 캘린더에 넣어요.

기본은 꺼져 있고(`PROACTIVE=off`) 서버는 켜 뒀어요. 켜면 이렇게 움직여요.

- 대상: 카카오 1:1 방(기본 켬)과 관리자가 켠 단체방(기본 꺼짐, `admin schedule '#방키' on`). 지난 선톡에 답이 없어도 보내고, 방에서 1시간 안에 누가 마롱이에게 말했으면(이야기 중) 조용해질 때까지 기다려요(칸이 짧으면 칸 반 길이만큼만). 2026-10-25 동희님 결정: 처음엔 사흘 조용하면 한 번 → 이틀에 한 번쯤 → "내가 먼저 안보내도 그냥 보내라고 하루에 두어번 보내". 단체방은 2026-11-06 동희님 "누나랑 나랑 있는 카톡방에 마롱이를 챗봇으로 넣었는데 걔도 선톡 안되나?"로 관리자가 고른 방에만 보내게 했어요.
- 단체방 선톡: 방 사람 모두가 보니까 그 방에서 나온 얘기만 하고 1:1 에서 들은 얘기·비밀·건강·돈·연애 속사정은 꺼내지 않아요(`PROACTIVE_GROUP_GUIDE`). 카카오는 단체방에서 마롱이를 태그한 말만 보내 줘서, 선톡에 답할 때도 @마롱이를 붙여야 마롱이가 봐요. '조금 전에 말했으면 기다림'도 태그한 말만 보고 정해요.
- 때: 기본은 친구 한 명에게 하루 2번(`PROACTIVE_PER_DAY=2`)이에요. 한국 시각 12시~21시(`PROACTIVE_HOURS`)를 오후(12:00~16:30)·저녁(16:30~21:00) 두 칸으로 나눠 칸마다 한 번. 매분 확인하고, 칸 안에서 보내는 시각은 고르게 무작위예요(칸 마지막 확인에선 꼭 보냄). 칸 경계에서 연달아 가지 않게 지난 선톡에서 칸 반 길이가 지나야 보내요.
- 친구마다 일정: 하루 횟수(1~48번)와 시간을 친구마다 따로 정할 수 있어요(`admin schedule`). 현경이는 7시~24시에 하루 36번이에요(2026-10-26 동희님 "07시부터 24시까지 랜덤으로 하루에 10번 이상 선톡시켜 현경이한테"로 12번, 2026-10-27 "마롱이 지금보다 2배 더 이야기해줘"·"ㅇㅇ36번"으로 36번). 17시간을 28분 20초 칸 36개로 나눠 칸마다 한 번이라, 이야기가 이어지는 칸만 빼면 하루 36번쯤 가요. 친구가 "너무 자주 와"나 "더 자주 보내 줘"라고 해도 마롱이는 바꾸지 않고 요청으로 남겨요(관리자가 `admin schedule` 로 정함).
- 한 번 말 걸 때: 사람이 카톡을 연달아 보내듯 짧은 말 2~3개(많아야 4개)를 2~6초 간격으로 따로 보내요(2026-10-26 동희님 "한번 말 걸 때 여러개 말 걸어주라고 해줘").
- 양: 모든 친구를 합쳐 하루 최대 60번(`PROACTIVE_DAILY_MAX`, 연달아 보낸 말 묶음이 한 번). 카카오 전송 API 한도는 하루 1,000건이에요.
- 내용: 그 방의 최근 대화·요약·메모를 보고 말을 걸어요. 매번 같은 얘기로 시작하지 않고, 왜 연락 안 했냐고 서운해하거나 답을 조르지 않고, 19금 얘기로 먼저 말 걸지 않아요.
- 선톡 끄기·다시 켜기도 관리자만 해요(`admin schedule <친구> off|on`, 단체방은 `admin schedule '#방키' on|off`). 친구가 "먼저 연락하지 마"라고 하면 마롱이는 "그건 동희가 정해, 동희한테 남겨 둘게"라고 말하고 요청으로 남겨요(2026-10-30 동희님이 '선톡도 전부 동희님만'을 고름). `admin rooms` 에 끈 1:1 방은 '선톡 끔', 켠 단체방은 '선톡 켬'으로 보여요.
- 단체방을 1:1 방에 묶기(표 버전 9): 카카오가 1:1 먼저 보내기를 막은 뒤(2026-11-05~) 친구와 마롱이가 있는 단체방을 1:1 대신 쓰려고, 관리자가 단체방을 그 친구 1:1 방에 묶어요(`admin merge '#단체방키' '#1:1방키'`). 두 방이 최근 대화·요약·메모·비슷한 예전 대화를 한 방처럼 같이 읽고(다른 방 말에는 이름을 붙여 읽음), 새 요약·메모는 1:1 방 쪽에 쌓여요. 묶인 단체방 선톡은 1:1 처럼 그 친구에게 말을 걸고 단체방 키로 보내요. 방에 다른 사람도 있을 수 있어서 비밀·건강·돈·연애 속사정은 먼저 꺼내지 않아요. 기록은 옮기거나 고치지 않고, `admin merge '#단체방키' off` 로 언제든 풀어요(2026-11-06 동희님 "데이터베이스 각각 합쳐주고, 기존처럼 작동하게 해줘").
- 기록: 보낸 선톡은 대화 기록에 마롱이 말 하나로 남아요(`admin show` 에 '(선톡)', 쓴 키는 `meta.send_key`). 중간에 전달이 끊기면 받은 말까지만 남겨요. 첫 말부터 실패해도 남겨서 같은 칸에 다시 시도하지 않고, 방에서 마지막으로 누가 말한 뒤로 전달 실패가 두 번이면(차단·내보냄 등) 누가 다시 말할 때까지 쉬어요.

| 할 일 | 명령 |
|---|---|
| 한 명에게 시험으로 보내기 | `bash deploy/ovh.sh proactive 동희` (단체방은 `proactive '#방키'`. `--dry` 를 붙이면 만든 말만 보여 주고 안 보냄. 선톡을 끈 방은 미리 보기만 돼요) |
| 단체방 선톡 켜기·끄기 | `bash deploy/ovh.sh admin schedule '#방키' on` / `off` (`#방키` 는 `admin rooms` 의 단체방 키. 일정도 `admin schedule '#방키' 3 9-22` 처럼 정해요) |
| 단체방을 1:1 방에 묶기·풀기 | `bash deploy/ovh.sh admin merge '#단체방키' '#1:1방키'` (1:1 방 대신 친구 이름도 돼요) / `admin merge '#단체방키' off`. `admin rooms` 에 '(기억 묶음: …)'으로 보여요 |
| 그 친구 일정 정하기 | `bash deploy/ovh.sh admin schedule 현경 36 7-24` (하루 36번, 7~24시. 횟수는 1~48, 시간을 빼면 횟수만 바꿈) |
| 그 친구 일정 되돌리기 | `bash deploy/ovh.sh admin schedule 현경 default` (`.env` 기본값으로) |
| 켜기 | `bash deploy/ovh.sh env` 에서 `PROACTIVE=on` → `bash deploy/ovh.sh restart` → `check` 에 '선톡: 켜짐' |
| 끄기(되돌리기) | `PROACTIVE=off` → `restart`. 이미 보낸 선톡은 기록에 남아요 |
| 확인 | `bash deploy/ovh.sh logs` 의 `선톡 room=… ok=True parts=3/3` 줄, `admin rooms` 의 '(선톡 일정 …)', `admin show <이름>` 의 '(선톡)' |

카카오 1:1 방에 먼저 보내려면 친구가 마롱이 채널을 친구로 추가했어야 하고(-877), 알림을 끈 친구에게는 가지 않아요(-879).

2026-11-05 14:30 KST 무렵부터 카카오가 1:1 방에 먼저 보내기를 막았어요(서버 로그로 확인, 마롱이 코드·서버는 그대로였음). 사람 키(`botUserKey`)로 보내면 400 `-876` "botGroupKey만 입력되어야 합니다.", 방 키(`botGroupKey`)로 보내면 400 `-880` "봇이 초대되지 않은 방입니다."가 와요. 답장(콜백)과 봇을 초대한 단체방에 방 키로 보내기는 그대로 돼요. 마롱이는 1:1 에 방 키로 먼저 보내고 `-876`·`-880` 이면 사람 키로 한 번만 더 보내서(`kakao.send_first`), 카카오가 1:1 을 어느 키로 다시 열어도 코드를 고치지 않고 다시 가요. 200 이어도 `sendCount` 가 0 이거나 `errorCount` 가 있으면 못 간 것으로 봐요.

## 사진

친구가 사진을 보내면 마롱이가 사진을 보고 반응해요(2026-10-26 동희님 "사진 인식도 좀 하면좋겠는데").

- 카카오는 사진을 곧 만료되는 서명된 주소(talk.kakaocdn.net)로 보내요. 마롱이는 받자마자 내려받아(jpeg·png·gif·webp, 30MB까지) Claude 에게 보여 줘요.
- Claude 는 사진 한 장을 3.75MB까지 받아서, 그보다 큰 폰 원본 사진은 서버에서 긴 변 1568px JPEG 로 줄여 보여 줘요(폰이 적어 둔 회전 방향대로 세우고, 투명한 곳은 흰색, 움직이는 사진은 첫 장). 2026-10-26 동희님 폰 사진이 3.75MB를 넘어 안 열린 뒤로 고쳤어요.
- 기록에는 사진 대신 '[사진] 설명'을 남겨요. 설명은 Claude 에게 사진을 보여 주고 짧게 받은 것(effort low)이에요. 사진 파일과 주소는 저장하지 않고 로그에도 안 남겨요(주소에 인증값이 있어서).
- 답할 때는 사진 자체를 봐요. 사진 뒤에 말을 이어 보내면 한 번에 묶어서 사진과 같이 봐요. 지난 사진은 설명으로만 기억해요.
- 사진이 너무 크거나 안 열리면 솔직하게 안 열린다고 하고 다시 보내 달라고 해요.
- 사진 한 장에 Claude 를 두 번 불러요(설명 + 답).
- 디스코드 DM: 첨부한 사진을 같은 방식으로 봐요(메시지 하나에 4장까지, 사진과 글을 같이 보내면 한 번에 답해요). 답한 사진은 30분 동안 방마다 최근 2장까지 다시 보여 줘서 같은 문제집 사진의 다른 문제를 이어 물을 수 있어요. PDF 같은 사진이 아닌 파일은 못 열고, 못 열었다고 솔직하게 말해요.

## 기록 보기·백업

```bash
bash deploy/ovh.sh admin friends         # 친구 목록(카카오 키들, 아는 사이, 공유 메모)
bash deploy/ovh.sh admin people          # 카카오 키 목록
bash deploy/ovh.sh admin rooms           # 방 목록
bash deploy/ovh.sh admin show 동희 30    # 그 친구가 있는 방의 최근 대화 30개와 기억 메모
bash deploy/ovh.sh admin stats           # 개수와 최근 7일 토큰·대략의 비용
bash deploy/ovh.sh backup                # /var/backups/marong 에 DB 백업 파일 하나(자동 백업은 없음)
bash deploy/ovh.sh report 마롱이-리포트.xlsx 24   # 지난 24시간 대화·임베딩·답에 들어간 기억·요약/메모를 엑셀로(서버엔 안 남김)
```

마롱이는 받은 메시지를 모두 저장하고 동희는 위 명령으로 볼 수 있어요. 친구들에게 "마롱이랑 한 대화는 저장돼"라고, 가까운 사이에게는 요즘 근황이 전해질 수 있다고 알려 주세요.

## 구글 시트(앱 서버에서 5분마다 자동 갱신)

`marong-app`이 실행되는 동안 선택한 앱 1:1 대화를 5분마다 구글 시트에 보내요. 앱 서버가 다시 시작되면 갱신 작업도 같이 다시 시작해요. 예전 탭은 건드리지 않고 이름이 `앱 `으로 시작하는 새 탭만 써요.

- 새 탭: `앱 읽는 법`과 기간별 `앱 대화`·`앱 임베딩`·`앱 들어간 기억`·`앱 요약·메모`·`앱 통화 세션`이에요. `친구·공유`와 함께 쓰는 방은 보내지 않아요.
- 첫 기간은 `MARONG_SHEET_SINCE`부터 다음 달 전까지이고, 그 뒤에는 월별 탭을 만들어요. 한 기간의 탭은 매번 통째로 다시 써서 줄이 겹치지 않아요.
- 시트 메뉴 **마롱이 > 지금 새로고침**을 누르면 앱 서버가 1분 안에 부탁을 가져가 바로 갱신해요. `MARONG_SHEET=guide`에서는 부탁을 가져가지 않고 안내 탭만 안전하게 확인해요.
- 점검은 `python -m marong.sheet_sync --dry-run`으로 해요. 웹 요청 없이 기간과 탭별 행 수·크기, 대화 메시지의 최소·최대 번호만 보여 줘요.
- 운영 설정은 `/etc/marong-app/sheet-url.conf`와 `marong-app.service` drop-in에 둬요. 웹 앱 주소와 대화 내용은 로그에 남기지 않아요.
- 옛 `tools/report.py --sheet`, 별도 `marong-sheet` 타이머, `deploy/ovh.sh sheet` 명령은 사용하지 않아요. `tools/report.py`는 엑셀 리포트만 만들어요.

## 이 프로젝트(Claude)에 OVH 서버 연결하기

지금 이 프로젝트의 스레드는 동희 노트북에서 돌고, 서버는 노트북의 ssh 로 다뤄요. 그래서 노트북이 꺼지면 서버 작업도 멈춰요. 서버를 프로젝트에 직접 붙이려면 서버에서 Claude Code 의 Remote Control 을 켜 두면 돼요. 들어오는 포트를 열 필요는 없어요.

1. 서버에 접속해서 tmux 를 열어요: `ssh ko-family` → `tmux new -s marong-rc`
2. 작업 폴더를 만들고 들어가요(홈 폴더 자체는 '신뢰' 설정이 저장되지 않아서 하위 폴더를 써요): `mkdir -p ~/marong-work && cd ~/marong-work`
3. `claude remote-control` 을 실행하고 `Enable Remote Control? (y/n)` 에 `y`, `Trust ...?` 에 `y`.
   - 서버의 Claude Code 는 이미 2.1.310 이라 프로젝트 조건(2.1.280 이상)을 넘어요.
   - claude.ai 구독 계정으로 로그인돼 있어야 해요(`claude auth login`). API 키나 `setup-token` 으로는 Remote Control 이 안 돼요. 이 셸에 `ANTHROPIC_API_KEY` 를 export 하지 마세요.
4. tmux 에서 빠져나와요(Ctrl+B 다음 D). 서버가 재부팅되거나 10분쯤 오프라인이면 꺼지니, 그때는 1~3을 다시 해요.
5. 프로젝트에서 새 스레드를 시작할 때 "Allow Claude to work in a folder on your device" 카드에서 서버의 `~/marong-work` 를 고르면, 그 스레드는 서버에서 바로 일해요.

알아 둘 점

- 프로젝트 설정의 Environment 는 클라우드 환경용이에요. 마롱이 비밀값은 거기 넣지 않아요(서버 `.env` 에만).
- 서버 스레드는 그 리눅스 계정 권한을 그대로 가져요. 지금 `opc` 계정은 비밀번호 없는 sudo 가 되니, 스레드가 서버 전체를 바꿀 수 있어요. 더 안전하게 하려면 sudo 없는 계정을 따로 만들어 그 계정으로 Remote Control 을 켜고, 배포는 지금처럼 노트북의 `deploy/ovh.sh` 로 해요.
- 공식 문서가 리눅스 서버를 직접 예로 들지는 않아서, 카드에 서버 폴더가 보이는지 한 번 확인해 보세요.

## Docker로 개발 환경 띄우기

로컬 전용 PostgreSQL 16과 pgvector를 개발용과 시험용으로 나눠요. 두 DB는 각각 독립된 볼륨을 쓰며 비밀번호 없이 접속하므로 실제 데이터나 비밀값을 넣지 마세요. 외부 모델·카카오·디스코드는 Compose에 포함하지 않아요.

```bash
export COMPOSE_PROJECT_NAME=marong2 MARONG_DB_PORT=35400 MARONG_TEST_DB_PORT=35401
docker compose -p marong2 up -d --wait
# 개발용 DB 초기화 (처음 한 번)
docker compose -p marong2 exec -T db createdb -U postgres marong
docker compose -p marong2 exec -T db psql -U postgres -d marong -v ON_ERROR_STOP=1 < marong/schema.sql
docker compose -p marong2 exec db psql -U postgres -d marong
# 개발 설정의 DATABASE_URL=postgresql://marong@127.0.0.1:35400/marong
# 시험은 실행마다 시험 전용 DB를 만들고 정리해요.
.venv/bin/python tests/test_proactive.py
# 중지 (데이터 유지)
docker compose -p marong2 stop
# 컨테이너와 네트워크만 내리기 (볼륨 유지)
docker compose -p marong2 down
```

`MARONG_DB_PORT`와 `MARONG_TEST_DB_PORT`의 기본값은 35400, 35401이며 35400~35499에서 변경할 수 있어요. 다른 작업 트리는 `COMPOSE_PROJECT_NAME`, `-p`의 이름과 두 포트를 모두 다르게 지정하세요. 시험에서는 `.env`만 읽지 않으므로 Compose를 쓰려면 위 두 환경 변수 `COMPOSE_PROJECT_NAME`과 `MARONG_TEST_DB_PORT`를 반드시 export하세요. 둘 다 없으면 pgserver를 쓰고, 하나만 있으면 오류로 멈춰요. 이름은 영문 소문자·숫자로 시작하는 40자 이내의 소문자·숫자·밑줄·하이픈으로 지정해요. 시험 DB는 프로젝트 이름을 확인하고 실행을 직렬화하며, 중단된 시험에서 남은 DB와 역할은 다음 시험이 정리해요. 시험 DB가 사용 중이면 5초 뒤 오류가 나므로 별도 시험은 앞 시험을 끝낸 뒤 실행해요. 서울 서버에서는 rootless Docker context를 선택해 위 명령을 실행해요. `docker context show`가 `rootless`인지 확인하고 `DOCKER_HOST`나 `DOCKER_CONTEXT`가 다른 엔진을 가리키지 않게 해요. 로컬 Python 의존성은 아래 시험 절을 따라 설치해요.

## 시험(노트북)

카카오·Claude 없이 진짜 Postgres로 전체 흐름을 시험해요. 서울 서버는 위 Compose 시험 DB를 쓰고, 노트북 등에서는 두 환경 변수를 모두 설정하지 않으면 pgserver가 임시 Postgres 16과 pgvector를 띄워요.

```bash
uv venv --python 3.12 .venv && uv pip install --python .venv -r requirements.txt -r requirements-discord.txt
# Compose를 쓰지 않을 때만 추가 설치
uv pip install --python .venv pgserver
.venv/Scripts/python tests/test_e2e.py      # 게이트웨이·콜백·SDK·이름 저장·요약·말풍선·재연결·로그에 내용 없음
.venv/Scripts/python tests/test_memory.py   # 저장소 권한·기억 모으기·요약·임베딩 검색·초기화가 안 지움·기록 보기
.venv/Scripts/python tests/test_llm.py      # 주 키 실패 → 백업 키, 400 은 바로 실패
.venv/Scripts/python tests/test_check.py    # run.py --check: 정상이면 0, 키·요약·지우기 권한·DB 문제면 1
.venv/Scripts/python tests/test_proactive.py  # 선톡: 칸·친구마다 일정·대상 고르기·하루 상한·여러 말 연달아·친구 말은 요청만·실패 기록·시험·일정 명령·1:1 키 바꿔 보내기·단체방 선톡
.venv/Scripts/python tests/test_friends.py    # 친구들: 키 묶기·아는 사이·공유 메모 거르기·다른 방 안 샘·친구 말은 요청만·관리 명령
.venv/Scripts/python tests/test_photo.py      # 사진: CDN 주소·종류·내려받기(옮김·크기)·설명 저장·답에 사진·묶어 답하기·주소가 안 남음
.venv/Scripts/python tests/test_report.py     # 리포트: 엑셀·시트 탭 내용(최신이 위·대화 줄 색)·들어간 기억·'지금 새로고침' 묻기·시트 주소가 안 새어 나감
.venv/Scripts/python tests/test_discord_dm.py # 디스코드 DM(requirements-discord.txt 필요): 연결된 계정만·선톡 동의·기억 분리
.venv/Scripts/python tests/test_schedules.py  # 디스코드 일정·알림: 시각 계산·반복·도구·친구끼리 안 보임·한 번만 보냄·늦음·놓침·다시 보내기
.venv/Scripts/python tests/test_google_calendar.py  # 구글 캘린더(가짜 구글): 연결 링크·허용·한 번만·일정 보기·친구끼리 안 보임·마롱이 캘린더 넣기·빼기·끊김·끊기·비밀값이 로그에 없음
.venv/Scripts/python tests/test_dm_help.py    # 말 다듬기('야'·한숨 이모티콘)·디스코드 DM 사진·쇼핑몰 페이지 읽기(설정·하루 상한·안내·검색과 같이 붙기·꺼졌을 때 다시 답하기)·공부·쇼핑 지시문
.venv/Scripts/python tests/test_reactions.py  # 디스코드 DM 반응: 표시 빼기·고른 이모지만(한숨 안 됨)·네 번에 한 번까지·답보다 먼저·실패해도 답·카카오·선톡엔 없음
.venv/Scripts/python tests/test_web_search.py # 디스코드 DM 인터넷 검색(가짜 Claude): 도구 하나·답마다·하루 상한·이어 받기(pause_turn)·출처는 보내는 글에만·꺼졌을 때 다시 답하기
.venv/Scripts/python tests/test_cache.py     # 프롬프트 캐시: 성격 앞부분 1시간 캐시·1시간 쓰기 기록·조용할 때 max_tokens 0 으로 캐시 유지(가짜 Claude, DB 없음)
.venv/Scripts/python tests/test_counsel_prompts.py  # 고민·위기 규칙: 글 대화 지시문(디스코드 DM)과 통화 지시문이 같은 원칙(DB 없이 글자만)
.venv/Scripts/python tests/test_changelog.py  # 업데이트 내역 파일 검증·지난 내역 대조·반영 명령 시험(DB 없음)
```

(맥·리눅스는 `.venv/bin/python`.) 노트북에서 `python run.py`(봇 모드)는 켜지 마세요. 서버의 봇과 같은 토큰이라 서로 끊어 내요.

## 파일

| 파일 | 하는 일 |
|---|---|
| `run.py` | 실행(`--check` 점검, `--chat` 터미널 대화, `--proactive` 선톡 시험) |
| `marong/agent.py` | 본체: 저장 → 기억·친구 모으기 → Claude → 답 → 저장, 도구(`set_name` 자기 이름, `ask_owner` 관리자에게 요청 남기기. 설정을 바꾸는 도구는 없음) |
| `marong/memory.py` | 뒤 작업: 10턴마다 요약, 새 말이 오면 친구별 메모 먼저 고치기, 공유 메모 거르기, 임베딩 |
| `marong/proactive.py` | 선톡: 방마다 일정대로 1:1 친구와 관리자가 켠 단체방에 먼저 말 걸기(짧은 말 몇 개를 연달아) |
| `marong/schedules.py`, `marong/migrations/012_schedules.sql` | 디스코드 DM 일정·알림: 저장·취소·찾기 도구, 때가 되면 그 친구 DM으로 먼저 말하기(`marong/discord_dm.py` 의 `DiscordReminders`) |
| `marong/google_calendar.py`, `marong/migrations/013_google_calendar.sql`, `deploy/marong-discord-google.conf` | 디스코드 DM 구글 캘린더: 각자 구글 로그인으로 연결, 내 캘린더 보기, 날짜 있는 일정을 '마롱이' 캘린더에 넣기·빼기, 127.0.0.1 의 `/google/` 콜백 |
| `marong/photo.py` | 사진: 카카오 CDN 주소 알아보기·내려받기, 사진 크기 맞추기(디스코드 DM 첨부도 같이 씀) |
| `marong/style.py` | 보내기 전 말 다듬기: 이름 없이 '야'로 부르기·한숨 이모티콘 고치기 |
| `marong/reactions.py` | 디스코드 DM 반응 달기: 답 맨 앞 `[반응 ❤️]` 표시 빼기, 정해 둔 이모지만, 너무 잦지 않게, 마롱이에게 주는 안내 |
| `marong/shopping.py` | 디스코드 DM 같이 고르기: 쇼핑몰 상품 페이지 읽기(`web_fetch`, 몰 도메인만·하루 상한)와 쇼핑 안내 |
| `marong/web_search.py` | 디스코드 DM 인터넷 검색: Claude 서버 도구 `web_search` 정의 하나, 답마다·하루(한국 날짜) 상한, 출처 줄 |
| `marong/store.py`, `marong/schema.sql` | Postgres 저장소와 표·권한 |
| `marong/embed.py` | 서버 CPU 임베딩(embeddinggemma-300m) |
| `marong/llm.py` | Claude 호출(주 키 → 백업 키) |
| `marong/gateway.py`, `marong/kakao.py`, `marong/app.py` | 카카오 게이트웨이·콜백·전송·이벤트 처리 |
| `deploy/` | 서버 설치·운영(`ovh.sh`), systemd 서비스, env 옮기기 |
| `tools/admin.py` | 기록 보기, 설정 바꾸기(키 묶기·따로 두기·공유 켬·끔·아는 사이·선톡 켬·끔·일정·단체방을 1:1 방에 묶기). 설정은 이 명령으로만 바뀌어요(기록은 안 지움) |
| `tools/report.py`, `marong/report_tabs.py`, `marong/sheet_sync.py`, `tools/sheet.gs` | 엑셀 기록 리포트, 앱 서버 안의 구글 시트 5분 갱신, 시트 메뉴 |
| `tools/galaxy_test/` | 통화 갤럭시 시험(기능 명세 7.1): 시험 페이지와 작은 서버, `bash deploy/ovh.sh galaxy-test start` 로 켬. [설명](tools/galaxy_test/README.md) |
| `docs/design.md` | 저장 설계와 이유 |

개발 컨테이너는 악성 코드에 대한 완전한 격리 장치가 아니다. 없던 최상위 단일 설정 파일은 생성될 수 있고 Git 무시 규칙에 따라 보이지 않을 수 있으며, 추적되는 실행기와 Compose 파일은 수정 가능하므로 git diff를 확인해야 한다. 하위 폴더의 중첩 Git 저장소는 루트 git status에 안 보일 수 있으므로 모르는 하위 저장소에서 호스트 Git을 실행하지 않는다.

실행 중인 컨테이너 설정이 같으면 재사용해 여러 `./dev run`을 동시에 실행한다. 재생성이 필요하면 기존 컨테이너를 멈춘 뒤 보호 경로를 다시 검사하고 생성 후 마운트를 검증하며, 실행 중인 작업이 있으면 보류한다. 작업공간 상태는 XDG_STATE_HOME을 따른다.

개발 컨테이너는 필요한 공용 캐시가 없으면 rootless Docker에 생성하고 현재 의존성 해시와 컨테이너를 기준으로 준비 상태를 확인한다.
