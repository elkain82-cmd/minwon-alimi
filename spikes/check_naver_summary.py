"""0-3 검증용: 쿠키를 넣었을 때 목록 API의 summary(본문 요약)가 채워지는지 확인한다.

값은 출력하지 않고 채워진 개수와 길이만 출력한다.

사용법 (PowerShell)
  $env:NAVER_COOKIE = "NID_AUT=...; NID_SES=..."
  python spikes/check_naver_summary.py
  Remove-Item Env:NAVER_COOKIE
"""

import json
import os
import sys
import urllib.request

from probe_http import USER_AGENT

LIST_URL = (
    "https://apis.naver.com/cafe-web/cafe-boardlist-api/v1/cafes/24780932/menus/94/articles"
    "?page=1&pageSize=15&sortBy=TIME&viewType=L"
)


def fetch(cookie: str | None) -> list[dict]:
    headers = {"User-Agent": USER_AGENT}
    if cookie:
        headers["Cookie"] = cookie
    request = urllib.request.Request(LIST_URL, headers=headers)
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)["result"]["articleList"]


def report(label: str, articles: list[dict]) -> None:
    lengths = [len(a["item"].get("summary") or "") for a in articles]
    filled = sum(1 for n in lengths if n)
    print(f"[{label}] summary 채워짐: {filled}/{len(articles)}, 길이: {lengths}")


def cookie_from_dotenv() -> str | None:
    # 쿠키를 터미널·채팅에 노출하지 않도록 git에서 제외된 .env에서만 읽는다
    path = os.path.join(os.path.dirname(__file__), "..", ".env")
    if not os.path.exists(path):
        return None
    values = {}
    with open(path, encoding="utf-8") as file:
        for line in file:
            key, sep, value = line.strip().partition("=")
            if sep and not key.startswith("#"):
                values[key.strip()] = value.strip().strip('"')
    aut, ses = values.get("NAVER_NID_AUT"), values.get("NAVER_NID_SES")
    if not aut or not ses:
        return None
    return f"NID_AUT={aut}; NID_SES={ses}"


def main() -> int:
    cookie = os.environ.get("NAVER_COOKIE") or cookie_from_dotenv()
    report("쿠키 없음", fetch(None))
    if not cookie:
        print(".env의 NAVER_NID_AUT / NAVER_NID_SES가 비어 있어 쿠키 테스트는 건너뜁니다.")
        return 0
    report("쿠키 있음", fetch(cookie))
    return 0


if __name__ == "__main__":
    sys.exit(main())
