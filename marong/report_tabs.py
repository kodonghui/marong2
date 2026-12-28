"""Read Marong records and build plain tab dictionaries.

This module deliberately has no spreadsheet writer or HTTP client so the app
server can use it without importing ``openpyxl``.
"""
import hashlib
import json
import math
import re
from datetime import datetime

from marong.safety import owner_private
from marong.room_scope import writing_room


ILLEGAL_CHARACTERS_RE = re.compile(r"[\000-\010]|[\013-\014]|[\016-\037]")


def report_private(row):
    if (row.get("meta") or {}).get("persona_care") is not None:
        return True
    return any(owner_private(value) for key, value in row.items()
               if key in ("content", "text", "close_content", "summary", "detail") and isinstance(value, str))

STAMP = "%Y-%m-%d %H:%M:%S"
REPLY_CHARS = 100  # '들어간 기억'에는 마롱이 답의 앞부분만
FRIEND_COLOR, MARONG_COLOR = "#fce8e6", "#e8f0fe"
DONGHUI_COLOR, HYUNGKYUNG_COLOR = "#d9ead3", "#fff2cc"
RECALL = {"short": "안 함(말이 짧아서)", "off": "안 함(임베딩 준비 안 됨)", "slow": "안 함(임베딩이 1.5초 넘음)",
          "error": "오류(검색 실패)"}
UNRECORDED = "모름(기록 시작 전)"  # 답마다 넣은 기억을 적기 시작한 2026-10-26 밤 전의 답
MEMORY_KIND_LABELS = {
    "message": "메시지",
    "summary": "요약",
    "note": "메모",
    "shared_note": "공유 메모",
    "call_turn": "통화",
    "search_result": "검색 결과",
}


def speaker_color(role: str, name: str | None) -> str:
    """카톡과 통화에 기록된 화자 기준. 음성이나 대화 내용으로 신원을 추측하지 않는다."""
    if role == "assistant":
        return MARONG_COLOR
    name = (name or "").strip().removesuffix("님").strip()
    if name in {"동희", "고동희"}:
        return DONGHUI_COLOR
    if name in {"현경", "현경이"}:
        return HYUNGKYUNG_COLOR
    return FRIEND_COLOR


def key(k: str | None) -> str:
    return "#" + hashlib.sha1((k or "").encode()).hexdigest()[:8]


def stamp(dt, tz) -> str | None:
    """시간대가 붙은 시각 → 'YYYY-MM-DD HH:MM:SS' 한국 시각 글."""
    return dt.astimezone(tz).strftime(STAMP) if dt else None


def cut(text, n: int):
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n - 1] + "…"


def yes(v) -> str:
    return "-" if v is None else ("예" if v else "아니오")


def plain(v):
    """칸 값은 글·정수·실수·빈칸만(엑셀과 시트가 같은 값을 받게). 글에서는 엑셀이 못 받는 제어 문자를 뺌."""
    if isinstance(v, bool):
        return yes(v)
    if v is None or isinstance(v, int):
        return v
    if isinstance(v, float):
        return v if math.isfinite(v) else str(v)
    if not isinstance(v, str):
        v = json.dumps(v, ensure_ascii=False)  # meta 에 뜻밖의 모양이 들어 있어도 글로
    return ILLEGAL_CHARACTERS_RE.sub("", v)


def tab(name: str, headers: list[str], rows: list[list], widths: list[float], wrap=(), colors=None) -> dict:
    """탭 하나. widths(칸 너비, 글자 수)·wrap(줄바꿈할 칸 번호, 1부터)·colors(줄마다 바탕색 '#rrggbb')는 보기용."""
    t = {"name": name, "headers": headers, "rows": [[plain(v) for v in r] for r in rows],
         "widths": widths, "wrap": sorted(wrap)}
    if colors is not None:
        t["colors"] = colors
    return t


def call_sessions(c, start, until, tz, call_ids=None):
    """The report role sees a metadata-only view, never voice content."""
    if not c.execute("SELECT to_regclass('call.session_report') AS report").fetchone()['report']:
        return None  # Older Kakao-only installations still produce their six tabs.
    scoped = " AND id = ANY(%s::uuid[])" if call_ids is not None else ""
    params = (until, start, sorted(call_ids)) if call_ids is not None else (until, start)
    records = c.execute("""SELECT * FROM call.session_report
        WHERE started_at < %s AND (ended_at IS NULL OR ended_at >= %s)""" + scoped
        + " ORDER BY started_at DESC,id", params).fetchall()
    state = {'live': '통화 중', 'resting': '연결 대기', 'ended': '종료'}
    paths = {'webrtc': 'WebRTC', 'pcm': 'WebSocket PCM', 'discord': 'Discord 음성', None: '이전 기록 없음'}
    organized = {'none': '대기 전', 'pending': '대기', 'running': '정리 중', 'done': '완료', 'skipped': '생략', 'failed': '실패'}
    reasons = {'start': '시작/재연결', 'rtc_disconnected': 'WebRTC 끊김', 'rtc_reconnecting': 'WebRTC 재연결',
        'rtc_media_stalled': '음성 수신 정지', 'rtc_track_lost': '음성 트랙 끊김', 'rtc_no_media': '음성 수신 안 됨',
        'control_reconnect': '인터넷 재연결', 'network_change': '네트워크 변경', 'server_pcm': '서버 PCM 선택',
        'rtc_server_lost': '음성 중계 연결 끊김', None: '이전 기록 없음'}
    rows = [[str(r['id']), stamp(r['started_at'], tz), stamp(r['ended_at'], tz), state[r['status']],
        round(r['session_seconds'], 1), r['segment_count'], paths[r['initial_transport']], paths[r['last_transport']],
        r['fallback_count'], reasons[r['last_reason']], organized[r['organize_status']],
        r.get('input_tokens', ''), r.get('output_tokens', ''), float(r['usd']) if r.get('usd') is not None else '',
        '추정' if r.get('usd_estimated') else '', r.get('tunings') or ''] for r in records]
    return tab('통화 세션', ['통화 ID', '시작(한국 시각)', '종료(한국 시각)', '상태', '세션 시간(초)', '연결 구간 수',
        '첫 전송 방식', '마지막 전송 방식', '자동 전환 수', '마지막 연결 사유', '기억 정리',
        '입력 토큰', '출력 토큰', '비용(USD)', '추정 여부', '설정 실험'],
        rows, [42, 21, 21, 12, 16, 15, 20, 20, 15, 24, 12, 15, 15, 16, 14, 24])


def forget_marks_available(c):
    return bool(c.execute("SELECT to_regclass('marong.forget_marks') AS marks").fetchone()["marks"])


def forget_filter(available, target, ident, *, rewritten=False):
    if not available:
        return ""
    state = " AND fm.state<>'rewritten'" if rewritten else ""
    return (f" AND NOT EXISTS (SELECT 1 FROM marong.forget_marks fm "
            f"WHERE fm.target_type={target} AND fm.target_id={ident}{state}) ")


def call_transcripts(c, start, until, caller_names=None):
    """Saved ASR/output text, including drafts, through the filtered read-only view."""
    if not c.execute("SELECT to_regclass('call.transcript_report') AS report").fetchone()['report']:
        return []
    filter_ = forget_filter(forget_marks_available(c), "'call_turn'", "t.id")
    scoped = " AND t.caller_name = ANY(%s)" if caller_names is not None else ""
    params = (start, until, sorted(caller_names)) if caller_names is not None else (start, until)
    records = c.execute("""SELECT t.* FROM call.transcript_report t
        WHERE t.started_at >= %s AND t.started_at < %s""" + scoped + filter_ + " ORDER BY t.started_at,t.id",
        params).fetchall()
    return [row for row in records if not report_private(row)]


def rung_calls(c, call_ids) -> set:
    """Calls that answered a call Marong placed at a time the friend set (marong.app_rings, docs/app-ring.md
    SPEC-142). Empty before 015_app_ring.sql."""
    if not call_ids or not c.execute("SELECT to_regclass('marong.app_rings') AS rings").fetchone()['rings']:
        return set()
    return {str(r['call_id']) for r in c.execute(
        "SELECT call_id FROM marong.app_rings WHERE status = 'answered' AND call_id = ANY(%s::uuid[])",
        (sorted({str(i) for i in call_ids}),)).fetchall()}


def hits(memory: dict, field: str) -> list[tuple[str, int, float | None]]:
    """meta.memory 의 candidates·recalled → (종류, 번호, 비슷함). 모양이 틀린 항목은 건너뜀."""
    out = []
    for h in memory.get(field) or []:
        try:
            sim = h.get("similarity")
            kind = h.get("type") if h.get("type") in MEMORY_KIND_LABELS else "unknown"
            out.append((kind, int(h["id"]),
                        None if sim is None else float(sim)))
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    return out


def also(memory: dict) -> str:
    """임베딩 검색 말고 같이 넣은 기억(최근 대화 구간·요약·메모·친구 수)."""
    parts = []
    recent = memory.get("recent") or []
    if len(recent) == 2:
        parts.append(f"최근 대화 #{recent[0]}~#{recent[1]}")
    for field, label, unit in (("summaries", "요약", "개"), ("notes", "메모", "개"), ("friends", "친구", "명"),
                               ("close", "근황", "명")):
        if memory.get(field):
            parts.append(f"{label} {len(memory[field])}{unit}")
    return " · ".join(parts) or "-"


def fetch(c, start: datetime, until: datetime, vectors: bool = True, *, room_keys=None,
          friend_ids=None, include_friends: bool = True) -> dict:
    selected_friends = None if friend_ids is None else tuple(sorted(set(friend_ids)))
    friends = (c.execute("SELECT id,name FROM marong.friends WHERE id = ANY(%s) ORDER BY id",
                         (list(selected_friends),)).fetchall() if selected_friends is not None else [])
    if selected_friends is not None and room_keys is None:
        room_keys = [row["room_key"] for row in c.execute(
            "SELECT r.room_key FROM marong.rooms r WHERE r.owner_friend_id = ANY(%s) AND "
            + writing_room("r") + " ORDER BY r.room_key", (list(selected_friends),)).fetchall()]
    selected_rooms = None if room_keys is None else tuple(sorted(set(room_keys)))
    w = {"s": start, "u": until, "rooms": list(selected_rooms or ())}
    scoped = (lambda alias: f" AND {alias}.room_key = ANY(%(rooms)s)") if selected_rooms is not None else (lambda alias: "")
    available = forget_marks_available(c)
    summary = "s.content"
    if available:
        summary = ("coalesce((SELECT fm.replacement FROM marong.forget_marks fm WHERE "
                   "fm.target_type='summary' AND fm.target_id=s.id AND fm.state='rewritten'),s.content)")
    # 벡터 전체가 필요 없으면(시트) 앞 8개 값만 읽음: 768개짜리를 30일치 통째로 읽지 않게
    vector = "e.embedding::text" if vectors else "((e.embedding::real[])[1:8])::text"
    data = {
        "messages": c.execute(
            "SELECT m.id, m.room_key, m.user_key, p.name, f.name AS friend_name, m.role, m.content, m.reply_to, m.meta, m.created_at "
            "FROM marong.messages m LEFT JOIN marong.people p ON p.user_key = m.user_key "
            "LEFT JOIN marong.friends f ON f.id = p.friend_id "
            "WHERE m.created_at >= %(s)s AND m.created_at < %(u)s" + scoped("m")
            + forget_filter(available, "'message'", "m.id")
            + forget_filter(available, "'message'", "m.reply_to") + " ORDER BY m.id", w).fetchall(),
        "embeddings": c.execute(
            "SELECT e.model, e.source_type, e.source_id, e.room_key, e.created_at, vector_dims(e.embedding) AS dims, "
            f"  {vector} AS vector, coalesce(m.content, s.content) AS content FROM marong.embeddings e "
            "LEFT JOIN marong.messages m ON e.source_type = 'message' AND m.id = e.source_id "
            "LEFT JOIN marong.summaries s ON e.source_type = 'summary' AND s.id = e.source_id "
            "WHERE e.created_at >= %(s)s AND e.created_at < %(u)s " + scoped("e")
            + forget_filter(available, "e.source_type", "e.source_id")
            + forget_filter(available, "'message'", "m.reply_to")
            + "ORDER BY e.created_at, e.source_type, e.source_id", w).fetchall(),
        "summaries": c.execute(
            f"SELECT s.id,s.room_key,s.first_id,s.last_id,{summary} AS content,s.meta,s.created_at FROM marong.summaries s "
            "WHERE s.created_at >= %(s)s AND s.created_at < %(u)s" + scoped("s")
            + forget_filter(available, "'summary'", "s.id", rewritten=True) + " ORDER BY s.id", w).fetchall(),
        "notes": c.execute(
            "SELECT n.id, n.room_key, n.user_key, p.name, n.content, n.summary_id, n.created_at FROM marong.notes n "
            "LEFT JOIN marong.people p ON p.user_key = n.user_key "
            "WHERE n.created_at >= %(s)s AND n.created_at < %(u)s" + scoped("n")
            + forget_filter(available, "'note'", "n.id") + " ORDER BY n.id", w).fetchall(),
        "shared": c.execute(
            "SELECT s.id, s.friend_id, f.name, s.content, s.close_content, s.meta, s.created_at FROM marong.shared_notes s "
            "JOIN marong.friends f ON f.id = s.friend_id "
            "WHERE s.created_at >= %(s)s AND s.created_at < %(u)s"
            + (" AND false" if not include_friends else "")
            + forget_filter(available, "'shared_note'", "s.id") + " ORDER BY s.id", w).fetchall(),
        # 친구·공유 탭은 기간과 상관없이 지금 상태: 친구(카카오 키가 묶인 친구만), 말해 준 사이, 같은 단체방, 가장 최근 공유 메모
        "friends": c.execute(
            "SELECT f.id, f.name, f.share, max(p.last_seen) AS last FROM marong.friends f "
            "JOIN marong.people p ON p.friend_id = f.id "
            + ("WHERE f.id = ANY(%s) " if selected_friends is not None else "")
            + "GROUP BY f.id ORDER BY last DESC, f.name",
            (list(selected_friends),) if selected_friends is not None else ()).fetchall(),
        "friendships": c.execute("SELECT friend_a, friend_b, label, close, told_by FROM marong.friendships").fetchall(),
        "mates": c.execute(
            "WITH rf AS (SELECT DISTINCT m.room_key, p.friend_id FROM marong.messages m "
            "  JOIN marong.people p ON p.user_key = m.user_key JOIN marong.rooms r ON r.room_key = m.room_key "
            "  WHERE NOT r.is_channel AND p.friend_id IS NOT NULL) "
            "SELECT DISTINCT a.friend_id AS a, b.friend_id AS b FROM rf a "
            "  JOIN rf b ON b.room_key = a.room_key AND b.friend_id <> a.friend_id").fetchall(),
        "latest_shared": {r["friend_id"]: r for r in c.execute(
            "SELECT DISTINCT ON (s.friend_id) s.friend_id,s.content,s.close_content,s.created_at "
            "FROM marong.shared_notes s WHERE true" + forget_filter(available, "'shared_note'", "s.id")
            + " ORDER BY s.friend_id,s.id DESC").fetchall()},
        "requests": c.execute(
            "SELECT q.user_key, q.friend_id, q.kind, q.detail, q.created_at, r.is_channel, r.proactive, "
            "  r.proactive_per_day, p.name AS key_name, p.friend_id AS key_friend, p.last_seen AS key_seen "
            "FROM marong.requests q LEFT JOIN marong.rooms r ON r.room_key = q.room_key "
            "LEFT JOIN marong.people p ON p.user_key = q.user_key ORDER BY q.id DESC").fetchall(),
    }
    # Safety-state information and its content never enter the research export (SPEC-211).
    blocked = {row["id"] for row in data["messages"] if report_private(row)}
    replies = [row["reply_to"] for row in data["messages"] if row["reply_to"]]
    reply_sources = c.execute("SELECT id,content FROM marong.messages WHERE id=ANY(%s)", (replies,)).fetchall()
    blocked.update(row["id"] for row in reply_sources if report_private(row))
    blocked.update(row["id"] for row in data["messages"] if row["reply_to"] in blocked)
    data["messages"] = [row for row in data["messages"] if row["id"] not in blocked]
    for row in data["messages"]:
        row["meta"] = {key: value for key, value in (row["meta"] or {}).items() if key != "persona_check"}
    for key in ("embeddings", "summaries", "notes", "shared"):
        data[key] = [row for row in data[key] if not report_private(row)
                     and not (key == "embeddings" and row["source_type"] == "message" and row["source_id"] in blocked)]
    data["latest_shared"] = {id: row for id, row in data["latest_shared"].items() if not report_private(row)}
    data["requests"] = [row for row in data["requests"] if not owner_private(json.dumps(row["detail"], ensure_ascii=False))]
    # 답에 넣은(또는 찾고 안 넣은) 예전 기억과 친구가 한 말은 기간 밖일 수 있어서 따로 읽음
    msg_ids, sum_ids = set(), set()
    for m in data["messages"]:
        memory = (m["meta"] or {}).get("memory") or {}
        for t, i, _ in hits(memory, "candidates") + hits(memory, "recalled"):
            if t == "summary":
                sum_ids.add(i)
            elif t == "message":
                msg_ids.add(i)
        if m["reply_to"]:
            msg_ids.add(m["reply_to"])
    data["ref_messages"] = {r["id"]: r for r in c.execute(
        "SELECT m.id, m.room_key, m.role, m.user_key, p.name, m.content FROM marong.messages m "
        "LEFT JOIN marong.people p ON p.user_key = m.user_key WHERE m.id = ANY(%s)"
        + forget_filter(available, "'message'", "m.id") + forget_filter(available, "'message'", "m.reply_to"),
        (sorted(msg_ids),)).fetchall()}
    data["ref_summaries"] = {r["id"]: r for r in c.execute(
        f"SELECT s.id,s.room_key,{summary} AS content FROM marong.summaries s WHERE s.id = ANY(%s)"
        + forget_filter(available, "'summary'", "s.id", rewritten=True), (sorted(sum_ids),)).fetchall()}
    data["ref_messages"] = {id: row for id, row in data["ref_messages"].items() if not report_private(row)}
    data["ref_summaries"] = {id: row for id, row in data["ref_summaries"].items() if not report_private(row)}
    room_keys = sorted({x["room_key"] for k in ("messages", "embeddings", "summaries", "notes") for x in data[k]})
    data["rooms"] = {r["room_key"]: r for r in c.execute(
        "SELECT room_key, is_channel FROM marong.rooms WHERE room_key = ANY(%s)", (room_keys,)).fetchall()}
    data["speakers"] = c.execute(
        "SELECT DISTINCT m.room_key, m.user_key, p.name FROM marong.messages m "
        "LEFT JOIN marong.people p ON p.user_key = m.user_key "
        "WHERE m.role = 'user' AND m.room_key = ANY(%s)", (room_keys,)).fetchall()
    if selected_rooms is not None:
        for row in [*data["ref_messages"].values(), *data["ref_summaries"].values()]:
            if row["room_key"] not in selected_rooms:
                if "name" in row:
                    row["name"] = "(다른 방 기록)"
                row["content"] = "(다른 방 기록)"
    data["selection"] = {
        "friend_ids": list(selected_friends or ()),
        "found_friend_ids": [row["id"] for row in friends],
        "room_keys": list(selected_rooms or ()),
        "friend_names": [row["name"] for row in friends],
    }
    return data


REQUESTS_SHOWN = 5


def request_text(q: dict, f: dict | None, friend_name: dict[int, str], pairs: dict[tuple[int, int], dict], tz) -> str:
    """대화로 한 요청 한 줄: 언제·어느 방에서 무엇을 말했는지와, 지금 그렇게 돼 있는지 아니면 관리자가 할 명령.
    f 는 요청을 붙인 친구 줄(말한 키가 지금 어느 친구에도 안 묶여 있으면 None). pairs 는 (작은 id, 큰 id) → 정해진 사이."""
    where = "1:1" if q["is_channel"] else "단체방" if q["is_channel"] is not None else "방 모름"
    head = f"{q['created_at'].astimezone(tz).strftime('%m/%d %H:%M')} {where}: "
    who = f["name"] if f else key(q["user_key"])
    if q["kind"] == "feature":
        return head + f"{q['detail']['feature']} 기능을 켜 달라고 함"
    if q["kind"].startswith("proactive_"):
        if q["kind"] == "proactive_off":
            return head + "선톡 그만 보내 달라고 함 → " + (
                "지금 안 보냄" if q["proactive"] is False else f"정할 일: admin schedule {who} off")
        if q["kind"] == "proactive_on":
            return head + "선톡 다시 보내 달라고 함 → " + (
                "지금 보냄" if q["proactive"] else f"정할 일: admin schedule {who} on")
        said = f"(하루 {q['detail']['per_day']}번)" if q["detail"].get("per_day") else ""
        now = f"하루 {q['proactive_per_day']}번" if q["proactive_per_day"] else "하루 횟수 기본값"
        return (head + f"선톡 {'더' if q['kind'] == 'proactive_more' else '덜'} 보내 달라고 함{said} → 지금 {now}, "
                f"정할 일: admin schedule {who} <하루 횟수>")
    if q["kind"] in ("share_off", "share_on", "friendship"):
        on = q["kind"] == "share_on"
        said = "공유 다시 켜 달라고 함" if on else "공유 꺼 달라고 함"
        if q["kind"] == "friendship":
            other = q["detail"].get("with")
            name = friend_name.get(other, q["detail"].get("name"))
            label = q["detail"].get("label") or "아는 사이"
            said = f"{name}(이)랑 '{label}' 사이라고 함"
        if f is None:  # 관리자가 그 키를 떼어 내서 지금은 어느 친구도 아님
            return head + said + f" → 이 키는 지금 어느 친구에도 안 묶여 있음, 정할 일: 먼저 admin link {who} <친구>"
        if q["kind"] != "friendship":
            return head + said + " → " + (f"지금 {'켜져' if on else '꺼져'} 있음" if f["share"] == on
                                          else f"정할 일: admin share {f['name']} {'on' if on else 'off'}")
        now = pairs.get(tuple(sorted((f["id"], other)))) if other else None
        arg = f'"{label}"' if " " in label else label
        todo = f"admin friendship {f['name']} {name} {arg} [close]"
        if now is None:
            return head + said + " → 정할 일: " + todo
        stored = (now["label"] or "아는 사이") + (" · 가까운 사이" if now["close"] else "")
        # 말한 관계가 정해진 것과 다르면(회사 동기 → 여자친구 같은) 바꿀 명령까지 보여 줌
        if q["detail"].get("label") and q["detail"]["label"] != now["label"]:
            return head + said + f" → 지금은 '{stored}'(으)로 정해져 있음, 바꾸려면: {todo}"
        return head + said + f" → 지금 '{stored}'(으)로 정해져 있음"
    k, name = key(q["user_key"]), q["detail"].get("name")
    return (head + f"{k} 키가 '{name}'(이)라고 함 → "
            + ("이 친구에 묶여 있음" if f and q["key_friend"] == f["id"]
               else "다른 친구에 묶여 있음" if q["key_friend"]
               else f"정할 일: 같은 사람이면 admin link {k} {name}, 다른 사람이면 admin unlink {k}"))


def build(c, start: datetime, until: datetime, tz, now: datetime | None = None, threshold: float = 0.4,
          recent_turns: int = 15, vectors: bool = True, *, room_keys=None, friend_ids=None,
          include_friends: bool = True) -> tuple[list[dict], dict]:
    """기간 [start, until) 의 탭들(엑셀·시트 공용)과 개수. 탭마다 최신이 위. threshold·recent_turns 는 봇 설정(읽는 법 설명용).
    vectors 가 False 면 임베딩 벡터 전체 칸을 뺌(시트는 30일치를 5분마다 통째로 보내서 무거움)."""
    now = now or datetime.now(tz)
    data = fetch(c, start, until, vectors, room_keys=room_keys, friend_ids=friend_ids,
                 include_friends=include_friends)
    msgs, embs = data["messages"], data["embeddings"]
    caller_names = None
    calls_skipped_name = False
    if friend_ids is not None:
        names = data["selection"]["friend_names"]
        duplicate = c.execute("SELECT name FROM marong.friends WHERE name = ANY(%s) GROUP BY name HAVING count(*) > 1",
                              (names,)).fetchall() if names else []
        calls_skipped_name = bool(duplicate)
        caller_names = set() if calls_skipped_name else set(names)
    voice = call_transcripts(c, start, until, caller_names)
    rung = rung_calls(c, {t["call_id"] for t in voice})
    ref_msgs, ref_sums = data["ref_messages"], data["ref_summaries"]
    names: dict[str, set[str]] = {}
    for s in data["speakers"]:
        names.setdefault(s["room_key"], set()).add(s["name"] or key(s["user_key"]))

    def at(dt):
        return stamp(dt, tz)

    def room(k):
        if k == "terminal":
            return "터미널"
        who = ", ".join(sorted(names.get(k, ())))
        kind = ("앱 1:1" if k.startswith("app:") else "Discord DM" if k.startswith("discord-dm:") else
                "Discord 채널" if k.startswith("discord-ch:") else
                "1:1" if (data["rooms"].get(k) or {}).get("is_channel") else "단체")
        return f"{kind} {key(k)}" + (f" {who}" if who else "")

    def speaker(m):
        return "마롱이" if m["role"] == "assistant" else (m["name"] or key(m["user_key"]))

    def kind(m):
        # '(앱)': said in the in-app chat, or shown on the phone as an app notification (docs/app-chat.md SPEC-126)
        meta = m["meta"] or {}
        return what(m, meta) + ("(앱)" if meta.get("transport") == "app" else "")

    def what(m, meta):
        if m["role"] == "user":
            return "친구 말"
        if meta.get("missed"):
            return "알림(못 받은 전화)"
        if meta.get("reminder"):
            ring = meta.get("ring")
            return "알림(늦은 전화 약속)" if ring == "late" else "알림(전화 약속)" if ring else "알림(부탁한 일정)"
        if meta.get("google") == "connected":
            return "알림(구글 캘린더 연결)"
        if meta.get("proactive"):
            return "선톡"
        if meta.get("late"):
            return "늦은 답(안내)"
        if meta.get("error"):
            return f"대체 문구({meta['error']})"
        if meta.get("refusal"):
            return "거절 문구"
        return "답장"

    def no_memory(meta):
        if meta.get("reminder") or meta.get("missed"):
            return "알림(검색 안 함)"
        if meta.get("google"):
            return "구글 캘린더(검색 안 함)"
        return "기억 없이(늦음·오류)" if meta.get("late") or meta.get("error") else UNRECORDED

    def used(m):
        """그 답에 실제로 들어간 예전 기억(임베딩 검색) 수."""
        if m["role"] != "assistant":
            return None
        meta = m["meta"] or {}
        memory = meta.get("memory")
        if memory is None:
            return no_memory(meta)
        if meta.get("proactive"):
            return "선톡(검색 안 함)"
        return len(hits(memory, "recalled"))

    tabs = []

    # ── 대화: 동희(초록), 현경(노랑), 마롱이(파랑), 그 외 친구(분홍) ──
    rows, colors = [], []
    for m in reversed(msgs):
        meta = m["meta"] or {}
        mine = m["role"] == "assistant"
        rows.append([m["id"], at(m["created_at"]), room(m["room_key"]), speaker(m), kind(m), m["content"],
                     m["reply_to"], yes(meta.get("delivered")) if mine else "-", meta.get("model"), meta.get("effort"),
                     meta.get("input_tokens"), meta.get("output_tokens"), meta.get("cache_read_tokens"),
                     meta.get("cache_write_tokens"), used(m)])
        colors.append(HYUNGKYUNG_COLOR if friend_ids is not None and m["role"] != "assistant"
                      else speaker_color(m["role"], m["friend_name"] or m["name"]))
    if voice:
        # Merge only the exported conversation rows. Kakao storage, embeddings,
        # retrieval statistics and the running voice/bot processes stay intact.
        merged = [(m['created_at'], 0, m['id'], row, color)
                  for m, row, color in zip(reversed(msgs), rows, colors)]
        for t in voice:
            mine = t['role'] == 'assistant'
            label = ('통화(중단)' if t['interrupted'] else '통화(전사 중)' if not t['finalized']
                     else '통화(응답)' if mine else '통화(글)' if t['input_kind'] == 'text' else '통화(전사)')
            label += '(마롱이가 걺)' if str(t['call_id']) in rung else ''  # docs/app-ring.md SPEC-142
            room_label = 'Discord 통화' if t.get('entrypoint') == 'discord' else '통화'
            row = [f"V{t['id']}", at(t['started_at']), room_label + ' #' + str(t['call_id'])[:8],
                   '마롱이' if mine else (t['caller_name'] or '통화 사용자'), label, t['content'],
                   None, '미확인' if mine else '-', t['provider_model'], None, None, None, None, None,
                   '미집계' if mine else None]
            merged.append((t['started_at'], 1, t['id'], row,
                           HYUNGKYUNG_COLOR if friend_ids is not None and not mine else MARONG_COLOR))
        merged.sort(key=lambda item: item[:3], reverse=True)
        rows = [item[3] for item in merged]
        colors = [item[4] for item in merged]
    tabs.append(tab("대화", ["번호", "시각(한국)", "방", "보낸 쪽", "종류", "내용", "답한 메시지 번호", "전달됨", "모델",
                           "effort", "입력 토큰", "출력 토큰(생각 포함)", "캐시에서 읽은 토큰", "캐시에 쓴 토큰",
                           "들어간 예전 기억 수"],
                    rows, [7, 19, 22, 9, 10, 70, 9, 7, 17, 7, 9, 10, 10, 9, 12], wrap={5, 6}, colors=colors))

    # ── 임베딩 ──
    rows = []
    for e in reversed(embs):
        values = (e["vector"] or "").strip("[]{}").split(",")  # vector '[…]' 나 real[] '{…}'
        row = [e["model"], "메시지" if e["source_type"] == "message" else "요약", e["source_id"], room(e["room_key"]),
               at(e["created_at"]), e["dims"], e["content"], ", ".join(v.strip() for v in values[:8])]
        rows.append(row + [e["vector"]] if vectors else row)
    headers = ["모델", "원본 종류", "원본 번호", "방", "임베딩한 시각", "차원 수", "원본 글", "벡터 앞 8개 값"]
    widths = [26, 9, 9, 22, 19, 7, 60, 46]
    tabs.append(tab("임베딩", headers + ["벡터 전체"] if vectors else headers, rows,
                    widths + [40] if vectors else widths, wrap={7}))

    # ── 들어간 기억: 답마다 임베딩 검색 결과 한 줄씩(최신 답이 위, 한 답 안에서는 순위대로) ──
    rows = []
    with_memory = 0
    blank = [None] * 7  # 순위 ~ 찾은 것 원문
    for m in reversed(msgs):
        if m["role"] != "assistant":
            continue
        meta = m["meta"] or {}
        memory = meta.get("memory")
        asked = ref_msgs.get(m["reply_to"]) if m["reply_to"] else None
        if m["reply_to"] and asked is None:
            asked = {"content": "(다른 방 기록)"}
        base = [m["id"], at(m["created_at"]), room(m["room_key"]),
                (asked or {}).get("content") if m["reply_to"] else ("(선톡)" if meta.get("proactive") else
                                                                    "(못 받은 전화)" if meta.get("missed") else
                                                                    "(부탁한 알림)" if meta.get("reminder") else
                                                                    "(구글 캘린더 연결)" if meta.get("google") else None),
                cut(m["content"], REPLY_CHARS)]
        if memory is None:
            rows.append(base + [no_memory(meta), None] + blank)
            continue
        with_memory += 1
        if meta.get("proactive"):
            rows.append(base + ["선톡(검색 안 함)", also(memory)] + blank)
            continue
        found, put = hits(memory, "candidates"), hits(memory, "recalled")
        shown = {(t, i) for t, i, _ in found}
        listed = found + [h for h in put if (h[0], h[1]) not in shown]  # 넣은 것은 찾은 것에 없어도 보여 줌
        status = memory.get("recall")
        if not listed:
            rows.append(base + [RECALL.get(status) or ("함(찾은 것 없음)" if status == "ok" else "-"), also(memory)]
                        + blank)
            continue
        put_keys = {(t, i) for t, i, _ in put}
        for rank, (t, i, sim) in enumerate(listed, 1):
            src = ref_sums.get(i) if t == "summary" else ref_msgs.get(i) if t == "message" else None
            if src is None:
                src = {"content": "(다른 방 기록)", "name": "(다른 방 기록)",
                       "role": "user", "user_key": None}
            if (t, i) in put_keys:
                verdict = "넣음"
            elif src is not None and not src["content"]:
                verdict = "안 넣음(빈 글)"
            elif sim is not None and sim < threshold:
                verdict = f"안 넣음({threshold:g} 미만)"
            elif sim is None:  # 낱말 검색으로만 찾은 것(2026-11-16부터)
                verdict = "안 넣음(흔한 낱말이거나 개수 초과)"
            else:
                verdict = "안 넣음(개수 초과)"
            who = "요약" if t == "summary" and src["content"] != "(다른 방 기록)" else (
                speaker(src) if t == "message" and src["content"] != "(다른 방 기록)" else "(다른 방 기록)")
            rows.append(base + ["함" if status == "ok" else RECALL.get(status, "함"), also(memory), rank,
                                MEMORY_KIND_LABELS.get(t, "알 수 없음"), i, who,
                                None if sim is None else round(sim, 3), verdict, (src or {}).get("content")])
    tabs.append(tab("들어간 기억", ["답 번호", "답 시각", "방", "친구가 한 말", f"마롱이 답(앞 {REPLY_CHARS}자)",
                                "임베딩 검색", "같이 넣은 기억", "순위", "찾은 것 종류", "찾은 것 번호", "누구 말",
                                "비슷함(0~1)", "답에 넣었나", "찾은 것 원문"],
                    rows, [7, 19, 22, 40, 40, 16, 30, 6, 9, 9, 9, 10, 18, 60], wrap={4, 5, 14}))

    # ── 요약·메모(compact): 세 가지를 섞어 만든 시각이 최신인 것부터(같은 시각이면 요약·친구 메모·공유 메모 순) ──
    made = []
    for s in reversed(data["summaries"]):
        meta = s["meta"] or {}
        made.append((s["created_at"], [
            "요약", s["id"], at(s["created_at"]), room(s["room_key"]), s["content"] or "(빈 요약)",
            f"메시지 #{s['first_id']}~#{s['last_id']}" + (f" (건너뜀: {meta['skipped']})" if meta.get("skipped") else ""),
            meta.get("model"), meta.get("effort"), meta.get("input_tokens"), meta.get("output_tokens")]))
    for n in reversed(data["notes"]):
        made.append((n["created_at"], [
            "친구 메모", n["id"], at(n["created_at"]), f"{room(n['room_key'])} · {n['name'] or key(n['user_key'])}",
            n["content"], f"요약 #{n['summary_id']}" if n["summary_id"] else "요약 전에 먼저 고침",
            None, None, None, None]))
    for s in reversed(data["shared"]):
        meta = s["meta"] or {}
        told = s["content"] or "(다른 친구에게 할 얘기 없음)"
        if s["close_content"]:
            told += "\n[가까운 사이에게만: 요즘 근황]\n" + s["close_content"]
        made.append((s["created_at"], [
            "공유 메모", s["id"], at(s["created_at"]), s["name"], told,
            "거른 메모 " + (", ".join(f"#{x}" for x in meta.get("note_ids") or []) or "-"),
            meta.get("model"), meta.get("effort"), meta.get("input_tokens"), meta.get("output_tokens")]))
    made.sort(key=lambda x: x[0], reverse=True)  # 같은 시각은 넣은 순서 그대로(정렬이 안정적)
    tabs.append(tab("요약·메모", ["종류", "번호", "만든 시각", "방 또는 친구", "내용", "구간·재료", "모델", "effort",
                              "입력 토큰", "출력 토큰"],
                    [r for _, r in made], [9, 7, 19, 26, 80, 24, 17, 7, 9, 9], wrap={5}))

    # ── 친구·공유(지금 기준): 누구와 아는 사이인지와 다른 친구에게 하는 얘기. 공유를 끈 친구 얘기는 아무에게도 안 함 ──
    # (2026-10-30 현경 공유가 꺼져 있던 게 시트에 안 보여서 추가)
    friend_name = {f["id"]: f["name"] for f in data["friends"]}
    known: dict[int, dict[int, list[str]]] = {}
    for fs in data["friendships"]:
        if fs["friend_a"] not in friend_name or fs["friend_b"] not in friend_name:
            continue
        teller = (f"말해 준 친구 {friend_name[fs['told_by']]}" if fs["told_by"] in friend_name
                  else "관리자가 정함" if fs["told_by"] is None else None)
        parts = [x for x in (fs["label"] or "아는 사이", "가까운 사이" if fs["close"] else None, teller) if x]
        for me, other in ((fs["friend_a"], fs["friend_b"]), (fs["friend_b"], fs["friend_a"])):
            known.setdefault(me, {}).setdefault(other, []).extend(parts)
    for m in data["mates"]:
        if m["a"] in friend_name and m["b"] in friend_name:
            known.setdefault(m["a"], {}).setdefault(m["b"], []).append("같은 단체방")
    pairs = {(fs["friend_a"], fs["friend_b"]): fs for fs in data["friendships"]}
    by_id = {f["id"]: f for f in data["friends"]}
    asked: dict[int, list[str]] = {}  # 친구 → 대화로 한 요청(최신 먼저). 묶기 요청은 그 이름 친구에게 붙임
    loose: dict[str, list[dict]] = {}  # 어느 친구 줄에도 못 붙인 요청(친구에 안 묶인 키) → 키마다 한 줄
    for q in data["requests"]:
        if q["kind"] == "link":
            owners = [f for f in data["friends"] if q["detail"].get("name") == f["name"]]
        else:
            # 말한 사람은 그 키가 지금 묶인 친구. 관리자가 키를 다른 친구로 옮기면(admin link) 요청 때 친구는 키가 없어
            # 친구 목록에서 빠지므로 키 쪽을 먼저 본다
            f = by_id.get(q["key_friend"]) or by_id.get(q["friend_id"])
            owners = [f] if f else []
        for f in owners:
            asked.setdefault(f["id"], []).append(request_text(q, f, friend_name, pairs, tz))
        if not owners:
            loose.setdefault(q["user_key"], []).append(q)
    rows = []
    for f in data["friends"]:
        s = data["latest_shared"].get(f["id"])
        knows = sorted((friend_name[o], " · ".join(parts)) for o, parts in (known.get(f["id"]) or {}).items())
        if not f["share"]:
            light = close = "(공유 끔: 아무에게도 안 함)"
        elif s:
            light, close = s["content"] or "(없음)", s["close_content"] or "(없음)"
        else:
            light = close = "(아직 없음)"
        rows.append([f["name"], "켬" if f["share"] else "끔", "\n".join(f"{n}({how})" for n, how in knows) or "(아직 없음)",
                     light, close, "\n".join(asked.get(f["id"], [])[:REQUESTS_SHOWN]) or "(없음)",
                     at(s["created_at"]) if s else None, at(f["last"])])
    for k, qs in loose.items():
        who = f"{qs[0]['key_name'] or '이름 모름'}({key(k)}, 친구에 안 묶인 키)"
        texts = [request_text(q, None, friend_name, pairs, tz) for q in qs][:REQUESTS_SHOWN]
        rows.append([who, "-", "-", "-", "-", "\n".join(texts), None, at(qs[0]["key_seen"])])
    if include_friends:
        tabs.append(tab("친구·공유", ["친구", "공유", "아는 사이", "아는 친구 누구에게나: 가벼운 얘기",
                                   "가까운 사이에게만: 요즘 근황", f"대화로 한 요청(최근 {REQUESTS_SHOWN}개)", "공유 메모 만든 시각",
                                   "마지막으로 본 때"],
                        rows, [10, 6, 40, 50, 50, 60, 19, 19], wrap={3, 4, 5, 6}))

    calls_tab = call_sessions(c, start, until, tz,
                              {str(row["call_id"]) for row in voice} if friend_ids is not None else None)
    if calls_tab is not None:
        tabs.append(calls_tab)

    # ── 읽는 법(맨 앞) ──
    replies = [m for m in msgs if m["role"] == "assistant" and not (m["meta"] or {}).get("proactive")]
    proactive = [m for m in msgs if m["role"] == "assistant" and (m["meta"] or {}).get("proactive")]
    counts = {"messages": len(msgs), "replies": len(replies), "proactive": len(proactive), "embeddings": len(embs),
              "with_memory": with_memory, "summaries": len(data["summaries"]), "notes": len(data["notes"]),
              "shared": len(data["shared"])}
    if friend_ids is not None:
        counts.update(selection=data["selection"], calls_skipped_name=calls_skipped_name)
    lines = [
        f"기간: {at(start)} ~ {at(until)} (한국 시각, 끝 시각은 빼고)",
        f"마지막 갱신: {at(now)}",
        "",
        "■ 탭",
        f"대화: 이 기간에 오간 채팅 메시지 {len(msgs)}개(친구 말 {len(msgs) - len(replies) - len(proactive)}, "
        f"마롱이 답 {len(replies)}, 선톡 {len(proactive)}). 현경이는 노랑, 마롱이는 파랑, 동희는 초록 줄이에요. "
        "그 외 친구는 분홍이고, 기록된 화자 이름을 기준으로 칠해요. "
        "마지막 칸은 그 답에 임베딩 검색으로 실제로 넣은 예전 기억 수예요.",
        f"임베딩: 이 기간에 만든 임베딩 {len(embs)}개. 메시지·요약을 숫자 벡터로 바꾼 것이고, 뜻이 비슷한 글끼리 숫자도 비슷해요."
        + ("" if vectors else " 벡터 전체는 엑셀(bash deploy/ovh.sh report)에만 있어요."),
        f"들어간 기억: 기억 기록이 있는 마롱이 말 {with_memory}개. 답마다 임베딩 검색으로 찾은 예전 대화를 한 줄씩 적고, "
        "실제로 답에 넣었는지(넣음·안 넣음)와 그 원문을 보여 줘요.",
        f"요약·메모: 이 기간에 만든 요약 {len(data['summaries'])}개, 친구 메모 {len(data['notes'])}줄, "
        f"공유 메모 {len(data['shared'])}줄(compact 된 기억).",
        "",
        "■ 마롱이가 답할 때 넣는 기억",
        f"- 최근 대화 원문(같은 방에서 친구 말 {recent_turns}번이 들어가게 거슬러 올라감. 답 없는 선톡은 최근 3개만, "
        "많아야 60줄)",
        "- 그 방의 최근 요약 10개와 친구별 기억 메모",
        "- 지금 말과 비슷한 예전 대화: 지금 말을 임베딩한 검색과 두 글자 낱말 검색으로 같은 방의 예전 메시지·요약을 "
        "각각 12개까지 찾아 순위를 합쳐요(RRF). '뭔코트?'처럼 짧은 말은 바로 앞 두 마디를 붙여 찾아요. "
        f"비슷함 {threshold:g} 이상이거나 드문 낱말이 맞은 것 중 요약 3개·메시지 5개까지 넣고, 찾은 말은 그때 마롱이 답과 "
        "한 쌍으로 넣어요. 최근 대화와 이미 넣은 요약은 빼고 찾고, 임베딩이 준비 안 됐거나 1.5초를 넘기면 낱말 검색만 "
        "써요(2026-11-16부터. 그 전에는 임베딩 검색만, 요약 3개·메시지 4개).",
        "- 지금 친구와 아는 친구들의 가벼운 얘기(공유 메모). 연인·가족 같은 가까운 사이면 그 친구의 요즘 근황까지",
        "- 선톡은 그 방의 최근 대화·요약·메모만 보고 임베딩 검색은 하지 않아요.",
        "",
        "■ 참고",
        "- 탭마다 최신이 맨 위예요.",
        f"- '{UNRECORDED}'은 답마다 넣은 기억을 적기 시작한 2026-10-26 밤 11시쯤 전에 보낸 답이에요. "
        "그때도 임베딩 검색은 했지만 무엇을 찾아 넣었는지는 적지 않았어요.",
        "- '안 함(말이 짧아서)'은 'ㅋㅋ'처럼 짧은 말이라 검색하지 않은 것.",
        "- 시각은 모두 한국 시각이에요. 카카오 키 원문 대신 관리 명령(admin)과 같은 #짧은키를 적었어요.",
        "- 종류 칸의 '(앱)'은 마롱이 앱의 글 대화에서 오간 말이나 폰에 앱 알림으로 간 말이에요(방은 같은 Discord DM). "
        "'알림(전화 약속)'은 앱이 없어서 디스코드로 보낸 통화 초대, '알림(못 받은 전화)'는 마롱이가 건 전화를 못 받았을 때의 "
        "한마디, '(마롱이가 걺)'은 마롱이가 약속한 때 먼저 건 전화를 받은 통화예요.",
    ]
    if include_friends:
        lines.insert(8, f"친구·공유: 기간과 상관없이 지금 기준 친구 {len(data['friends'])}명. 친구마다 공유 켬·끔, 아는 사이(관리자가 정한 관계와 "
                        "같은 단체방), 다른 친구에게 하는 얘기예요. 가까운 사이(연인·가족·절친)끼리는 1:1 방에서 요즘 근황까지 하고, 공유를 끈 "
                        "친구 얘기는 아무에게도 안 해요. 공유 켬·끔, 아는 사이·가까운 사이, 새 키 묶기는 관리자만 정하고 친구 말로는 안 바뀌어요. "
                        "대화로 한 요청과 정할 일(노트북에서 bash deploy/ovh.sh admin …)은 '대화로 한 요청' 칸에 있어요.")
    if not vectors:
        lines.append("- 시트 메뉴 '마롱이 > 지금 새로고침'을 누르면 1분쯤 뒤에 새로 채워요. 안 눌러도 5분마다 새로 채워요.")
        lines.append("- 걸어 둔 필터는 새로 채운 뒤에도 그대로예요. 손으로 칠한 색·서식은 새로 채울 때 지워져요.")
    if calls_tab is not None:
        counts['calls'] = len(calls_tab['rows'])
        lines.append(f"- 통화 세션: 기간과 겹치는 통화 {len(calls_tab['rows'])}개. 통화 ID당 한 줄이며 자동 전환·재연결로 중복되지 않아요.")
        lines.append("- 세션 시간은 해당 통화의 서버 연결 구간을 합한 초예요(연결 대기 시간 제외, Google 청구 시간·요금 아님). 진행 중인 통화는 갱신 시각까지예요.")
        lines.append("- 통화 원문·요약·기억 내용·로그인 이메일은 이 탭에 보내지 않아요. 전송 방식 기록은 2026-11-13 배포 이후부터예요.")
    if voice:
        counts['call_transcripts'] = len(voice)
        lines.append(f"- 대화 탭에 저장된 통화 전사 {len(voice)}줄도 함께 표시해요. V로 시작하는 번호가 통화 발화이며 카톡·디스코드와 시각순으로 섞여 있어요.")
        lines.append("- '통화(전사 중)'은 아직 완성되지 않은 글로 다음 갱신에 같은 번호의 내용이 바뀌어요. '통화(중단)'은 중간에 끊긴 발화예요. 사용자 글 입력은 '통화(글)'로 구분해요.")
        lines.append("- 통화의 '전달됨: 미확인'은 실제 음성 청취 완료를 측정하지 않았다는 뜻이에요. 발화별 토큰·참고한 기억 수는 추정하지 않아요. 삭제·제외된 통화 발화는 내보내지 않아요.")
    tabs.insert(0, tab("읽는 법", ["마롱이 기록 리포트"], [[line] for line in lines], [130], wrap={1}))
    return tabs, counts
