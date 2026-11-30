"""로컬 개발용 .env 로더. 의존성을 늘리지 않으려고 필요한 문법(KEY=VALUE, # 주석)만 지원한다."""

import os
from pathlib import Path

from src.domain.errors import BusinessError


def load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        # 빈 값은 "설정됨"으로 오인되므로 건너뛴다.
        # 이미 있는 값(Actions Secret 등)은 덮지 않는다.
        if key and value and key not in os.environ:
            os.environ[key] = value


def require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise BusinessError(f"environment variable {name} is not set")
    return value
