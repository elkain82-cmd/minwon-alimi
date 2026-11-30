"""0-4 검증용: 아파트너 로그인 후 민원 게시판 목록 구조를 확인한다.

계정·글 내용은 출력하지 않고 구조(개수, URL 패턴, 태그 구성)만 출력한다.
계정은 git에서 제외된 .env의 APARTNER_ID / APARTNER_PASSWD에서 읽는다.
"""

import os
import re
import sys
from collections import Counter

import httpx

BASE = "https://nhcentral.aptner.com"
LIST_PATH = "/v2/board/lists/complaint"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def load_dotenv() -> dict[str, str]:
    path = os.path.join(os.path.dirname(__file__), "..", ".env")
    values = {}
    with open(path, encoding="utf-8") as file:
        for line in file:
            key, sep, value = line.strip().partition("=")
            if sep and not key.startswith("#"):
                values[key.strip()] = value.strip().strip('"')
    return values


def pattern(url: str) -> str:
    # 글 번호 같은 숫자를 지워야 개별 글 정보 없이 URL 구조만 비교할 수 있다
    return re.sub(r"\d+", "{n}", url)


def main() -> int:
    env = load_dotenv()
    user_id, passwd = env.get("APARTNER_ID"), env.get("APARTNER_PASSWD")
    if not user_id or not passwd:
        print(".env의 APARTNER_ID / APARTNER_PASSWD가 비어 있습니다.")
        return 2

    with httpx.Client(base_url=BASE, headers={"User-Agent": USER_AGENT}, timeout=15) as client:
        login_page = client.get(LIST_PATH)
        hidden = re.findall(r'<input[^>]+type=["\']hidden["\'][^>]*name=["\']([^"\']+)', login_page.text)
        print(f"[로그인 전] status={login_page.status_code}, hidden inputs={hidden}")
        print(f"[로그인 전] cookies={sorted(client.cookies.keys())}")

        form = {"id": user_id, "passwd": passwd, "refer": LIST_PATH}
        signin = client.post(
            "/v2/sign/in",
            data=form,
            headers={"X-Requested-With": "XMLHttpRequest", "Referer": BASE + LIST_PATH},
        )
        try:
            body = signin.json()
        except ValueError:
            body = {}
        print(f"[로그인] status={signin.status_code}, result={body.get('result')}, "
              f"keys={sorted(body.keys())}, data keys={sorted((body.get('data') or {}).keys())}")
        print(f"[로그인] cookies={sorted(client.cookies.keys())}")
        if body.get("result") != "success":
            print(f"[로그인] message 존재={bool(body.get('message') or body.get('msg'))}")
            return 1

        page = client.get(LIST_PATH)
        html = page.text
        print(f"[목록] status={page.status_code}, final={pattern(str(page.url))}, length={len(html)}")
        print(f"[목록] 로그인 폼 포함={'loginForm' in html}")

        links = re.findall(r'href=["\']([^"\']*board[^"\']*)["\']', html)
        print(f"[목록] board 링크 패턴={Counter(pattern(link) for link in links).most_common(8)}")
        print(f"[목록] <tr> {html.count('<tr')}개, <li> {html.count('<li')}개, "
              f"<table> {html.count('<table')}개")
        ajax = set(re.findall(r'url\s*:\s*["\']([^"\']+)["\']', html))
        print(f"[목록] 페이지 내 ajax url={sorted(pattern(a) for a in ajax)}")
        scripts = re.findall(r'<script[^>]+src=["\']([^"\']+)["\']', html)
        print(f"[목록] 스크립트={[pattern(s) for s in scripts if 'board' in s or 'module' in s]}")
        dates = re.findall(r"20\d\d[.\-/]\d\d[.\-/]\d\d", html)
        print(f"[목록] 날짜 형식 출현 {len(dates)}회, 예시 패턴={sorted({pattern(d) for d in dates})}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
