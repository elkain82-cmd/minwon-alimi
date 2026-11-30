from datetime import timedelta, timezone

# 한국은 서머타임이 없으므로 고정 오프셋으로 충분하고, Windows에서 tzdata 의존성도 피할 수 있다
KST = timezone(timedelta(hours=9), "KST")
