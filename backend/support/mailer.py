"""메일 발송.

- MAIL_DRY_RUN 이 'false' 가 아니면 시험 모드: 실제 발송 없이 outbox/ 에 저장
- 실제 발송: SMTP SSL (.env 의 MAIL_HOST, MAIL_PORT, MAIL_USER, MAIL_PASSWORD)
"""
import os
import smtplib
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()
ROOT = Path(__file__).resolve().parent.parent


def is_dry_run() -> bool:
    """시험 모드 여부. MAIL_DRY_RUN 이 'false' 일 때만 실제 발송 (기본값: 시험 모드)."""
    return os.getenv("MAIL_DRY_RUN", "true").strip().lower() != "false"


def send(to: str | None, subject: str, body: str, attachment_name: str, attachment_html: str) -> dict:
    """메일 한 통 발송 (HTML 첨부 1개).

    - 시험 모드: outbox/ 에 .eml 과 첨부 HTML 저장. 반환 {sent: False, dry_run: True, to, saved}
    - 실제 발송: 수신 주소나 MAIL_USER·MAIL_PASSWORD 없으면 ValueError. 반환 {sent: True, dry_run: False, to}
    """
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.getenv("MAIL_USER", "synapdoc@localhost")
    msg["To"] = to or "(수신 주소 미지정)"
    msg.set_content(body)
    msg.add_attachment(attachment_html.encode("utf-8"), maintype="text", subtype="html",
                       filename=attachment_name)

    if is_dry_run():
        out = ROOT / "outbox"
        out.mkdir(exist_ok=True)
        stem = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        (out / f"{stem}.eml").write_bytes(msg.as_bytes())
        (out / f"{stem}_{attachment_name}").write_text(attachment_html, encoding="utf-8")
        return {"sent": False, "dry_run": True, "to": to, "saved": str(out / f"{stem}.eml")}

    if not to:
        raise ValueError("수신 주소가 없습니다. config.RECIPIENTS 나 .env 의 MAIL_TO_DEFAULT 를 채워 주세요.")
    user, password = os.getenv("MAIL_USER"), os.getenv("MAIL_PASSWORD")
    if not user or not password:
        raise ValueError("실제 발송에는 .env 의 MAIL_USER, MAIL_PASSWORD 가 필요합니다 "
                         "(시험 모드로 두려면 MAIL_DRY_RUN=true).")
    with smtplib.SMTP_SSL(os.getenv("MAIL_HOST", "smtp.gmail.com"), int(os.getenv("MAIL_PORT", "465")),
                          timeout=30) as smtp:
        smtp.login(user, password)
        smtp.send_message(msg)
    return {"sent": True, "dry_run": False, "to": to}
