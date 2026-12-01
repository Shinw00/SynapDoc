"""단계별 진행 로그

- 터미널 출력 형식: '시:분:초 [단계] 내용'
- 실행 흐름 확인 수단 (LangSmith 미사용)
"""
import logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
_log = logging.getLogger("synapdoc")


def log(step: str, message: str) -> None:
    """로그 한 줄 출력.

    - step: 단계 이름 (예: '6 검증')
    - message: 내용
    """
    _log.info("[%s] %s", step, message)
