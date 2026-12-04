"""시험용 EMR DB 생성: schema.sql 로 테이블 생성, test.xlsx 데이터 적재.

    python -m support.test.load_test

- 테이블 구조의 기준: support/schema.sql. 엑셀은 데이터만 담당
- 엑셀 탭 하나 = 테이블 하나 ('07_labevents' → labevents). '안내' 탭은 제외
- 값의 자료형: schema.sql 기준 (INT 컬럼은 숫자, TEXT 컬럼은 글자 그대로)
- 적재 후 검사 항목 (하나라도 어기면 DB 를 만들지 않고 틀린 엑셀 행 안내)
  - 엑셀 탭·컬럼과 schema.sql 의 일치
  - 기본키 중복, 필수 값 누락
  - 외래키: 없는 환자·입원·처방·검사 항목을 가리키는 행
  - 시각 형식: TIMESTAMP 'YYYY-MM-DD HH:MM:SS', DATE 'YYYY-MM-DD' (뒤의 00:00:00 허용)
    (시각은 글자로 비교 → 형식이 다르면 기준 시점 필터 오작동)
  - 결과 보고 시각(storetime) ≥ 발생 시각(charttime)
  - labevents 의 같은 specimen_id: 환자·입원·채취 시각·검체 종류 동일 (한 번의 채취)
  - emar 의 pharmacy_id: 처방(prescriptions)에 있는 번호 (가상 데이터에만 하는 검사.
    schema.sql 은 MIMIC 처럼 외래키를 두지 않음)
- 실제 DB 전환: .env 의 EMR_DB_PATH 만 변경 (나머지 코드는 SQLite 만 읽음)
"""
import re
import sqlite3
from datetime import datetime
from pathlib import Path

import openpyxl

HERE = Path(__file__).resolve().parent
XLSX = HERE / "test.xlsx"
DB = HERE / "test.sqlite"
SCHEMA = HERE.parent / "schema.sql"

RE_TS = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
RE_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}( 00:00:00)?$")


class LoadError(Exception):
    """적재 검사 실패. 메시지: 틀린 엑셀 행 목록 (최대 50건)."""
    pass


def _normalize_time(value: str) -> str:
    """흔한 시각 변형을 표준 형식으로 변환 ('T' 구분자, 초 생략 '2181-05-10 06:30')."""
    v = value.replace("T", " ")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", v):
        v += ":00"
    return v


def _cell(v):
    """엑셀 칸 값 → 글자 또는 None.

    - 날짜·시각 → 'YYYY-MM-DD HH:MM:SS'
    - 정수로 표시된 실수(4.0) → '4'
    - 빈 칸 → None. 자료형 변환은 schema.sql 담당
    """
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(v, float) and v.is_integer():           # 엑셀이 정수를 4.0 으로 줄 때
        v = int(v)
    v = str(v).strip()
    return v or None


def _read_sheets(xlsx: Path) -> dict[str, tuple[list[str], list[tuple[int, dict]]]]:
    """엑셀 탭별 데이터 읽기 (읽기 전용 모드).

    - '안내' 탭 제외, 탭 이름 앞의 번호 제거 ('07_labevents' → labevents)
    - 빈 행 제외
    - 반환: {테이블: (컬럼 목록, [(엑셀 행 번호, {컬럼: 값})])}
    """
    wb = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    out = {}
    for ws in wb.worksheets:
        if "안내" in ws.title:
            continue
        it = ws.iter_rows(values_only=True)
        cols = [str(c).strip() for c in next(it) if c is not None]
        rows = []
        for i, values in enumerate(it, start=2):         # 1행은 머리글
            row = {c: _cell(v) for c, v in zip(cols, values)}
            if any(v is not None for v in row.values()):
                rows.append((i, row))
        out[re.sub(r"^\d+_", "", ws.title.strip())] = (cols, rows)
    wb.close()
    return out


def build(xlsx: Path = XLSX, db: Path = DB) -> dict[str, int]:
    """엑셀 → 시험 DB 생성.

    - 메모리 DB 에 schema.sql 로 테이블 생성 후 적재, 모듈 각주의 검사 수행
    - 문제 있음 → LoadError (DB 파일은 그대로)
    - 문제 없음 → db 파일로 저장 (기존 파일 교체)
    - 반환: {테이블: 행 수}
    """
    sheets = _read_sheets(xlsx)
    con = sqlite3.connect(":memory:")                 # 메모리 DB 에서 검사, 모두 통과해야 파일로 저장
    con.executescript(SCHEMA.read_text(encoding="utf-8"))
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    errors: list[str] = []

    missing, extra = set(tables) - set(sheets), set(sheets) - set(tables)
    if missing:
        errors.append(f"엑셀에 탭이 없는 테이블: {sorted(missing)}")
    if extra:
        errors.append(f"schema.sql 에 없는 탭: {sorted(extra)}")

    counts: dict[str, int] = {}
    excel_rows: dict[str, list[int]] = {}        # 테이블 적재 순서 → 엑셀 행 번호
    for table in tables:
        if table not in sheets:
            continue
        cols, rows = sheets[table]
        info = {r[1]: r[2].upper() for r in con.execute(f"PRAGMA table_info({table})")}
        unknown = [c for c in cols if c not in info]
        if unknown:
            errors.append(f"[{table}] schema.sql 에 없는 컬럼: {unknown}")
            continue
        times = [c for c in cols if info[c] in ("TIMESTAMP", "DATE")]
        sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
        for i, row in rows:
            for col in times:                           # 시각 형식
                if row[col] is None:
                    continue
                if info[col] == "TIMESTAMP":
                    row[col] = _normalize_time(row[col])
                if not (RE_TS if info[col] == "TIMESTAMP" else RE_DATE).match(row[col]):
                    errors.append(f"[{table}] 엑셀 {i}행 {col}: 시각 형식이 아님 '{row[col]}'")
            ct, st = row.get("charttime"), row.get("storetime")
            if ct and st and st < ct:                   # 보고 시각 < 발생 시각 → 오류
                errors.append(f"[{table}] 엑셀 {i}행: storetime {st} 이 charttime {ct} 보다 앞섬")
            try:
                con.execute(sql, [row[c] for c in cols])
                excel_rows.setdefault(table, []).append(i)
            except sqlite3.IntegrityError as e:         # 기본키 중복, 필수 값 누락
                errors.append(f"[{table}] 엑셀 {i}행: {e}")
        counts[table] = len(rows)

    for table, rowid, parent, _ in con.execute("PRAGMA foreign_key_check"):
        # rowid(적재 순서) → 엑셀 행 번호로 변환해 표시
        excel_row = excel_rows[table][rowid - 1] if rowid and rowid <= len(excel_rows[table]) else "?"
        errors.append(f"[{table}] 엑셀 {excel_row}행: {parent} 에 없는 값을 가리킴 (외래키)")

    # 같은 specimen_id = 한 번의 채취: 환자·입원·채취 시각·검체 종류(d_labitems.fluid) 동일 여부
    if "labevents" in excel_rows:
        groups: dict[str, list[tuple]] = {}
        for n, (rowid, spec, *key) in enumerate(con.execute(
                """SELECT l.rowid, l.specimen_id, l.subject_id, l.hadm_id, l.charttime, d.fluid
                   FROM labevents l LEFT JOIN d_labitems d ON d.itemid = l.itemid
                   WHERE l.specimen_id IS NOT NULL ORDER BY l.rowid""")):
            groups.setdefault(spec, []).append((excel_rows["labevents"][rowid - 1], tuple(key)))
        for spec, members in groups.items():
            if len({k for _, k in members}) > 1:
                detail = ", ".join(f"{i}행(환자 {k[0]}, 입원 {k[1]}, {k[2]}, {k[3]})" for i, k in members)
                errors.append(f"[labevents] specimen_id {spec}: 환자·입원·채취 시각·검체 종류 중 다른 값이 섞임 → {detail}")

    # 가상 데이터만: 투여 기록의 처방 번호가 처방에 있는지 (MIMIC 은 약제부 테이블을 가리켜 외래키 없음)
    if "emar" in excel_rows:
        for rowid, pid in con.execute(
                "SELECT rowid, pharmacy_id FROM emar WHERE pharmacy_id IS NOT NULL "
                "AND pharmacy_id NOT IN (SELECT pharmacy_id FROM prescriptions)"):
            errors.append(f"[emar] 엑셀 {excel_rows['emar'][rowid - 1]}행: pharmacy_id {pid} 가 처방에 없음")

    if errors:
        raise LoadError(f"test.xlsx 에 문제가 {len(errors)}건 있어 DB 를 만들지 않았습니다.\n- "
                        + "\n- ".join(errors[:50]))
    con.commit()                  # commit 전 backup 은 끝나지 않음 → 먼저 commit
    if db.exists():
        db.unlink()
    out = sqlite3.connect(db)
    con.backup(out)
    out.close()
    con.close()
    return counts


def stale_warning() -> str | None:
    """test.xlsx 수정 후 재적재 여부.

    - 조회 대상 DB 가 test.sqlite 가 아니면 None
    - test.xlsx 가 test.sqlite 보다 최근 수정이면 경고 문구, 아니면 None
    """
    from support import db
    path = db._db_path()
    if path != DB or not path.exists() or not XLSX.exists():
        return None
    if XLSX.stat().st_mtime > path.stat().st_mtime:
        return ("test.xlsx 가 test.sqlite 보다 최근에 수정되었습니다. 에이전트는 예전 데이터를 보고 있습니다. "
                "backend 폴더에서 python -m support.test.load_test 를 실행한 뒤 서버를 다시 켜세요.")
    return None


if __name__ == "__main__":
    try:
        counts = build()
    except LoadError as e:
        raise SystemExit(str(e))
    for table, n in counts.items():
        print(f"{table:22s} {n}행")
    print(f"검사 통과 (외래키, 기본키, 시각 형식, specimen_id 묶음, 투여 기록의 처방 번호) → {DB}")
