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


def main() -> int:
    cookie = os.environ.get("NAVER_COOKIE")
    report("쿠키 없음", fetch(None))
    if not cookie:
        print("NAVER_COOKIE 환경변수가 없어 쿠키 테스트는 건너뜁니다.")
        return 0
    report("쿠키 있음", fetch(cookie))
    return 0


if __name__ == "__main__":
    sys.exit(main())
