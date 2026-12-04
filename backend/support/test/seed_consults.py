"""협진 이력 고정본(fixture)을 consults.sqlite 에 넣기 (LLM 없음).

    python -m support.test.seed_consults

- 대상: support/test/fixtures/consult_*.json (make_fixture.py 로 생성)
- 같은 thread_id 가 이미 있으면 건너뜀 (여러 번 실행해도 한 번만 들어감)
- 회신이 있으면 함께 저장 (2-1 의 1차 회신: 2-2 재협진의 '이전 협진 요약'에 필요)
- 위치: .env 의 CONSULT_DB_PATH (없으면 support/consults.sqlite)
"""
import json
from pathlib import Path

from support import consults

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def seed() -> list[str]:
    """고정본을 모두 넣고 처리 결과 줄 목록을 돌려줌."""
    out = []
    for f in sorted(FIXTURES.glob("consult_*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        c = data["consult"]
        if consults.get_by_thread(c["thread_id"]):
            out.append(f"{f.name}: 이미 있음 (건너뜀)")
            continue
        cid = consults.save_consult(**c)
        if data.get("reply"):
            r = data["reply"]
            consults.add_reply(cid, r["replier"], r["text"], r["replied_at"])
        out.append(f"{f.name}: 협진 이력 #{cid} 저장" + (" + 회신" if data.get("reply") else ""))
    return out


if __name__ == "__main__":
    for line in seed() or ["고정본 없음 (python -X utf8 -m support.test.make_fixture 2-1 로 생성)"]:
        print(line)
