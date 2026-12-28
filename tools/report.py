"""Create Marong Excel reports and run the legacy sheet command."""

import argparse
import io
import json
import logging
import os
from pathlib import Path
import sys
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import psycopg
import httpx
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from marong.config import load_dotenv  # noqa: E402
from marong.report_tabs import *  # noqa: E402,F403


CELL_MAX = 32767
SHEET_PREFIX = "https://script.google.com/"
SHEET_TIMEOUT_S = 120
ASK_TIMEOUT_S = 30
HEADER_FILL = PatternFill("solid", fgColor="E8E3F3")
TOP = Alignment(vertical="top")
TOP_WRAP = Alignment(vertical="top", wrap_text=True)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)


def clean(v):
    """Trim values that exceed Excel's per-cell limit."""
    return v[:CELL_MAX - 1] + "…" if isinstance(v, str) and len(v) > CELL_MAX else v


def workbook(tabs: list[dict]) -> Workbook:
    wb = Workbook()
    for n, item in enumerate(tabs):
        ws = wb.active if n == 0 else wb.create_sheet()
        ws.title = item["name"]
        ws.append(item["headers"])
        for cell in ws[1]:
            cell.font = Font(bold=True)
            cell.fill = HEADER_FILL
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        wrap = set(item["wrap"])
        colors, fills = item.get("colors") or [], {}
        for index, row in enumerate(item["rows"]):
            ws.append([clean(value) for value in row])
            color = colors[index] if index < len(colors) else None
            fill = fills.setdefault(color, PatternFill("solid", fgColor=color.lstrip("#").upper())) if color else None
            for cell in ws[ws.max_row]:
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    cell.data_type = "s"
                cell.alignment = TOP_WRAP if cell.column in wrap else TOP
                if fill:
                    cell.fill = fill
        for index, width in enumerate(item["widths"], 1):
            ws.column_dimensions[get_column_letter(index)].width = width
        ws.freeze_panes = "A2"
        if item["rows"] and len(item["headers"]) > 1:
            ws.auto_filter.ref = ws.dimensions
    return wb


def post(url: str, payload: dict, timeout: float, transport=None) -> httpx.Response:
    with httpx.Client(transport=transport, follow_redirects=True, timeout=timeout) as client:
        return client.post(url, content=json.dumps(payload, ensure_ascii=False).encode(),
                           headers={"Content-Type": "application/json"})


def asked(url: str, transport=None) -> bool:
    try:
        response = post(url, {"poll": True}, ASK_TIMEOUT_S, transport)
        answer = response.json() if response.status_code == 200 else None
    except Exception:
        return False
    return (isinstance(answer, dict) and answer.get("ok") is True
            and isinstance(answer.get("asked"), (int, float)) and answer["asked"] > 0)


def send(url: str, payload: dict, transport=None) -> str | None:
    for attempt in range(2):
        try:
            response = post(url, payload, SHEET_TIMEOUT_S, transport)
        except (httpx.TransportError, OSError) as exc:
            if attempt == 1:
                return type(exc).__name__
        except Exception as exc:
            return type(exc).__name__
        else:
            if response.status_code not in (429, 500, 502, 503, 504) or attempt == 1:
                break
        time.sleep(2 ** (attempt + 1))
    if response.status_code != 200:
        return f"HTTP {response.status_code}"
    try:
        answer = response.json()
    except ValueError:
        return "답이 JSON 이 아님(웹 앱을 '액세스: 모든 사용자'로 배포했는지 확인)"
    if not (isinstance(answer, dict) and answer.get("ok") is True):
        return "시트 스크립트가 실패함(Apps Script 의 실행 기록에서 확인)"
    return None


def main(argv: list[str] | None = None, transport=None) -> int:
    parser = argparse.ArgumentParser(description="마롱이 기록 엑셀 리포트")
    parser.add_argument("--hours", type=float, default=24, help="끝 시각에서 거꾸로 이만큼(기본 24시간)")
    parser.add_argument("--until", help="끝 시각. 시간대가 없으면 TIMEZONE, 기본은 지금")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--out", help="엑셀을 저장할 파일. 없으면 stdout")
    output.add_argument("--sheet", action="store_true", help="엑셀 대신 구글 시트로 보냄")
    parser.add_argument("--if-asked", action="store_true", help="새로고침 부탁이 있을 때만 보냄")
    args = parser.parse_args(argv)
    if args.if_asked and not args.sheet:
        parser.error("--if-asked 는 --sheet 와 같이 씀")

    load_dotenv(str(ROOT / ".env"))
    tz = ZoneInfo(os.getenv("TIMEZONE") or "Asia/Seoul")
    now = datetime.now(tz)
    until = datetime.fromisoformat(args.until) if args.until else now
    if until.tzinfo is None:
        until = until.replace(tzinfo=tz)
    start = until - (timedelta(days=float(os.getenv("SHEET_DAYS") or 30))
                     if args.sheet else timedelta(hours=args.hours))
    url = (os.getenv("SHEET_URL") or "").strip()
    if args.sheet and not url.startswith(SHEET_PREFIX):
        if args.if_asked:
            return 0
        print("SHEET_URL 이 비었거나 Apps Script 웹 앱 주소가 아님", file=sys.stderr)
        return 1
    if args.if_asked and not asked(url, transport):
        return 0
    threshold = float(os.getenv("RECALL_MIN_SIMILARITY") or 0.4)
    recent_turns = int(os.getenv("REPLY_TURNS") or 15)
    with psycopg.connect(os.getenv("DATABASE_URL") or "postgresql:///marong", row_factory=dict_row) as connection:
        connection.read_only = True
        tabs, counts = build(connection, start, until, tz, now, threshold, recent_turns,
                             vectors=not args.sheet)  # noqa: F405
    span = f"{stamp(start, tz)[5:16]}~{stamp(until, tz)[5:16]}(한국)"  # noqa: F405
    if args.sheet:
        what = "시트 갱신(시트에서 누름)" if args.if_asked else "시트 갱신"
        why = send(url, {"updated": stamp(now, tz), "tabs": tabs}, transport)  # noqa: F405
        if why:
            print(f"{what} 실패: {why}", file=sys.stderr)
            return 1
        print(f"{what} {span}: " + " · ".join(f"{item['name']} {len(item['rows'])}줄" for item in tabs[1:]))
        return 0
    buffer = io.BytesIO()
    workbook(tabs).save(buffer)
    if args.out:
        Path(args.out).write_bytes(buffer.getvalue())
    else:
        sys.stdout.buffer.write(buffer.getvalue())
        sys.stdout.buffer.flush()
    print(f"리포트 {span}: 메시지 {counts['messages']}개(마롱이 답 {counts['replies']}·선톡 {counts['proactive']}) · "
          f"임베딩 {counts['embeddings']}개 · 기억 기록 있는 마롱이 말 {counts['with_memory']}개 · "
          f"요약 {counts['summaries']} · 메모 {counts['notes']} · 공유 메모 {counts['shared']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
