"""Create Marong records Excel reports."""

import argparse
import io
import os
from pathlib import Path
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import psycopg
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from marong.config import load_dotenv  # noqa: E402
from marong.report_tabs import *  # noqa: E402,F403


CELL_MAX = 32767
HEADER_FILL = PatternFill("solid", fgColor="E8E3F3")
TOP = Alignment(vertical="top")
TOP_WRAP = Alignment(vertical="top", wrap_text=True)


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


def main(argv: list[str] | None = None, transport=None) -> int:
    parser = argparse.ArgumentParser(description="마롱이 기록 엑셀 리포트")
    parser.add_argument("--hours", type=float, default=24, help="끝 시각에서 거꾸로 이만큼(기본 24시간)")
    parser.add_argument("--until", help="끝 시각. 시간대가 없으면 TIMEZONE, 기본은 지금")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--out", help="엑셀을 저장할 파일. 없으면 stdout")
    output.add_argument("--sheet", action="store_true", help="사용 종료: 앱 서버의 시트 동기화를 사용")
    parser.add_argument("--if-asked", action="store_true", help="사용 종료: 앱 서버의 시트 동기화를 사용")
    args = parser.parse_args(argv)
    if args.sheet or args.if_asked:
        print("시트 갱신은 marong-app의 MARONG_SHEET 설정으로 옮겨졌습니다.", file=sys.stderr)
        return 0

    load_dotenv(str(ROOT / ".env"))
    tz = ZoneInfo(os.getenv("TIMEZONE") or "Asia/Seoul")
    now = datetime.now(tz)
    until = datetime.fromisoformat(args.until) if args.until else now
    if until.tzinfo is None:
        until = until.replace(tzinfo=tz)
    start = until - timedelta(hours=args.hours)
    threshold = float(os.getenv("RECALL_MIN_SIMILARITY") or 0.4)
    recent_turns = int(os.getenv("REPLY_TURNS") or 15)
    with psycopg.connect(os.getenv("DATABASE_URL") or "postgresql:///marong", row_factory=dict_row) as connection:
        connection.read_only = True
        tabs, counts = build(connection, start, until, tz, now, threshold, recent_turns)  # noqa: F405
    span = f"{stamp(start, tz)[5:16]}~{stamp(until, tz)[5:16]}(한국)"  # noqa: F405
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
