# 기본 마롱이 옷 입히기 스위치 켜기

- 승인: 항목 253에서 친구 모두에게 켜기, 이벤트 `e5335`(2026-11-30). 설정 전환과 필요한 재시작이 범위예요.
- 반영 전: `MARONG_DEFAULT_WEAR`는 설정되지 않아 기본값 0, `MARONG_DECOR=1`이었어요. 최근 2분 글 대화, 진행 통화, 그림·반응 작업, 울리는 전화, 처리 중 일기 요청은 각각 0건이었어요.
- 백업: `/home/opc/marong-deploy/20261130-wear-on-253/diary-features.conf.before`. 되돌리기: `/home/opc/marong-deploy/20261130-wear-on-253/rollback.sh` (스위치 0과 앱 재시작).
- 반영: `/etc/marong-app/diary-features.conf`에 스위치 1을 넣고 앱만 재시작했어요. 앱 시작 시각은 2026-11-30 02:49:08 UTC(11:49:08 KST)예요. 통화 서버는 이 설정을 읽지 않아요.
- 기능 조건: 실행 중인 앱 환경의 두 스위치가 1이고, 운영 설정 코드에서 `default_wear`가 참이에요. 운영의 설정·프로필·보관함 화면 코드는 저장소와 해시가 같아요. API-216은 두 설정이 참이면 `features.defaultWear`를 참으로 제공하고 보관함은 그 값으로 입히기 단추를 보여요. 시험 계정 API와 실제 폰은 확인하지 않았어요.
- 업데이트 내역: `20261130-wear-on-253.json`을 `deploy/ovh.sh changelog put`으로 등록하고 `changelog check`를 통과했어요.
- 관찰: 진행 중.
- 남은 확인: 사용자님 아이폰 TC-769.
