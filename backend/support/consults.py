"""협진 이력 저장소. EMR 과 별도의 SQLite 파일, 쓰기가 일어나는 유일한 저장소.

- 저장: 승인(발송)·취소된 의뢰 한 건마다 한 행 (8 승인, 9 발송), API 로 받은 감염내과 회신
- 조회: 1단계의 재협진 판단(승인된 건만), 받는 화면(review_json 스냅샷), 협진 이력
- 테이블 구조: support/consults.sql. 파일 위치: .env 의 CONSULT_DB_PATH
- 외래키는 연결마다 켬 (SQLite 기본값은 꺼짐)
"""
import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()
ROOT = Path(__file__).resolve().parent.parent
SCHEMA = Path(__file__).resolve().parent / "consults.sql"
JSON_COLS = ("draft_ai_json", "draft_final_json", "verification_json", "approval_json", "review_json", "mail_json")


class OldSchemaError(RuntimeError):
    """consults.sqlite 가 옛 구조 (approval_status 칸 없음). 파일을 지우고 다시 만들어야 함."""


def _path() -> Path:
    """협진 이력 DB 파일 경로. 상대 경로면 backend 폴더 기준."""
    p = Path(os.getenv("CONSULT_DB_PATH", "support/consults.sqlite"))
    return p if p.is_absolute() else ROOT / p


def _con() -> sqlite3.Connection:
    """DB 연결. 테이블이 없으면 consults.sql 로 생성, 외래키 켬. 옛 구조 파일이면 OldSchemaError."""
    con = sqlite3.connect(_path())
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(SCHEMA.read_text(encoding="utf-8"))
    cols = {r["name"] for r in con.execute("PRAGMA table_info(consults)")}
    if "approval_status" not in cols:
        con.close()
        raise OldSchemaError(f"{_path()} 는 옛 구조입니다. 파일을 지우고 다시 만드세요 (시험 발송 기록만 사라짐).")
    return con


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _row(r: sqlite3.Row) -> dict:
    """행 → dict. *_json 칸은 JSON 을 풀어서 같은 이름(…_json)으로 돌려줌."""
    out = dict(r)
    for k in JSON_COLS:
        if out.get(k):
            out[k] = json.loads(out[k])
    return out


def save_consult(**row) -> int:
    """의뢰 한 건 저장 (승인 또는 취소).

    - created_at: 저장 시각
    - *_json 칸: 글자가 아니면 JSON 글자로 변환
    - 같은 thread_id 가 이미 있으면 sqlite3.IntegrityError (중복 저장 방지)
    - 반환: consult_id
    """
    row = {**row, "created_at": _now()}
    for k in JSON_COLS:
        if k in row and not isinstance(row[k], str) and row[k] is not None:
            row[k] = json.dumps(row[k], ensure_ascii=False)
    cols = ", ".join(row)
    con = _con()
    try:
        with con:
            cur = con.execute(f"INSERT INTO consults ({cols}) VALUES ({', '.join('?' for _ in row)})",
                              tuple(row.values()))
    finally:
        con.close()
    return cur.lastrowid


def set_mail_result(consult_id: int, mail_status: str, mail: dict) -> None:
    """발송 대기 건에 메일 결과 기록 (mail_status: sent | mail_failed)."""
    con = _con()
    try:
        with con:
            con.execute("UPDATE consults SET mail_status=?, mail_json=? WHERE consult_id=?",
                        (mail_status, json.dumps(mail, ensure_ascii=False), consult_id))
    finally:
        con.close()


def add_reply(consult_id: int, replier: str, text: str, replied_at: str) -> int:
    """감염내과 회신 한 건 저장. 없는 consult_id 면 외래키 오류. 반환: reply_id."""
    con = _con()
    try:
        with con:
            cur = con.execute("INSERT INTO replies (consult_id, replier, replied_at, text) VALUES (?,?,?,?)",
                              (consult_id, replier, replied_at, text))
    finally:
        con.close()
    return cur.lastrowid


def get_consult(consult_id: int) -> dict | None:
    """협진 한 건(JSON 칸은 풀어서)과 그 회신들 (회신 시각 순). 없으면 None."""
    con = _con()
    try:
        row = con.execute("SELECT * FROM consults WHERE consult_id=?", (consult_id,)).fetchone()
        if not row:
            return None
        out = _row(row)
        out["replies"] = [dict(r) for r in con.execute(
            "SELECT * FROM replies WHERE consult_id=? ORDER BY replied_at", (consult_id,))]
        return out
    finally:
        con.close()


def get_by_thread(thread_id: str) -> dict | None:
    """에이전트 실행 ID(thread_id)로 협진 한 건 검색. 없으면 None."""
    con = _con()
    try:
        row = con.execute("SELECT consult_id FROM consults WHERE thread_id=?", (thread_id,)).fetchone()
    finally:
        con.close()
    return get_consult(row["consult_id"]) if row else None


def list_for_patient(subject_id: int, target_dept: str | None = None,
                     before: str | None = None) -> list[dict]:
    """환자의 승인된 협진 이력 (기준 시점 순). 취소 건 제외.

    - 메일 발송 결과와 관계없이 승인된 건 모두
    - target_dept: 수신과로 거름
    - before: 그 시점보다 기준 시점이 앞선 것만 (재협진 판단용)
    - 반환: get_consult 형태의 목록 (회신 포함)
    """
    sql, params = "SELECT consult_id FROM consults WHERE subject_id=? AND approval_status='approved'", [subject_id]
    if target_dept:
        sql += " AND target_dept=?"
        params.append(target_dept)
    if before:
        sql += " AND as_of<?"
        params.append(before)
    con = _con()
    try:
        ids = [r["consult_id"] for r in con.execute(sql + " ORDER BY as_of", tuple(params))]
    finally:
        con.close()
    return [get_consult(i) for i in ids]
