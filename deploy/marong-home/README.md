# 마롱이 앱 첫 화면

앱 첫 화면(`/`)과 얼굴 그림(`/face/v1/`)을 제공하는 작은 서버예요.
처음 열면 대화 화면(`/chat/`)으로 이동하고, 돌아오면 대화 버튼을 보여 줘요.
브라우저에서 `sessionStorage`를 사용할 수 없으면 돌아올 때도 대화 화면으로 바로 이동해요.
대화는 별도 앱 서버에서 처리하며 이 서버에는 통화 기능이 없어요.

## 설치

**이 서버와 `tools/vertex_live/server.py`는 같은 로컬 포트 `8792`를 사용해요.**
설치 전에 포트가 비어 있는지 확인하세요. 두 서버를 동시에 실행하려면 서로 다른 호스트나 네트워크가 분리된 컨테이너를 사용하세요.

1. `server.py`, `index.html`, `home.js`, `home.css`를 `/opt/marong-home/`에 복사해요.
2. `tools/vertex_live/static/face/v1/`의 얼굴 그림을 `/opt/marong-home/face/v1/`에 복사해요.
   해당 경로가 없는 저장소 사본에서는 `marong/call/static/face/v1/`의 그림을 사용해요.
3. `marong-home.service`를 `/etc/systemd/system/`에 설치해요.
   서비스는 `marong` 계정으로 `/opt/marong/.venv/bin/python`을 실행하며 `aiohttp`가 필요해요.

상태 확인 경로는 `/healthz`예요.
