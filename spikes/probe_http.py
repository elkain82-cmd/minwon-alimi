"""0단계 검증용 일회성 스크립트: 목록 API가 쿠키/토큰으로 호출되는지 확인한다.

public 저장소의 Actions 로그에 그대로 남기 때문에 응답 본문은 출력하지 않고
상태 코드, 크기, JSON 최상위 키 구조만 출력한다.

환경변수
  PROBE_URL     호출할 목록 API URL (필수)
  PROBE_COOKIE  "NID_AUT=...; NID_SES=..." 형태 (선택)
  PROBE_HEADERS 추가 헤더 JSON, 예: {"Authorization": "Bearer ..."} (선택)
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def describe_shape(value, depth=0, max_depth=3):
    # 값 대신 구조만 보여줘야 공개 로그에 개인정보가 남지 않는다
    indent = "  " * depth
    if depth >= max_depth:
        return f"{indent}..."
    if isinstance(value, dict):
        lines = []
        for key, child in list(value.items())[:20]:
            lines.append(f"{indent}{key}: {type(child).__name__}")
            if isinstance(child, (dict, list)):
                lines.append(describe_shape(child, depth + 1, max_depth))
        return "\n".join(lines)
    if isinstance(value, list):
        if not value:
            return f"{indent}[] (empty)"
        return f"{indent}[{len(value)} items]\n" + describe_shape(value[0], depth + 1, max_depth)
    return f"{indent}{type(value).__name__}"


def main() -> int:
    url = os.environ.get("PROBE_URL")
    if not url:
        print("PROBE_URL 환경변수가 필요합니다.")
        return 2

    headers = {"User-Agent": USER_AGENT, "Accept": "application/json, text/plain, */*"}
    cookie = os.environ.get("PROBE_COOKIE")
    if cookie:
        headers["Cookie"] = cookie
    extra = os.environ.get("PROBE_HEADERS")
    if extra:
        headers.update(json.loads(extra))

    request = urllib.request.Request(url, headers=headers)
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            status = response.status
            final_url = response.geturl()
            content_type = response.headers.get("Content-Type", "")
            body = response.read()
    except urllib.error.HTTPError as error:
        print(f"HTTP 오류: {error.code} {error.reason}")
        return 1
    except urllib.error.URLError as error:
        print(f"연결 실패: {error.reason}")
        return 1
    elapsed = time.monotonic() - started

    print(f"status       : {status}")
    print(f"elapsed      : {elapsed:.2f}s")
    print(f"content-type : {content_type}")
    print(f"length       : {len(body)} bytes")
    # 로그인 페이지로 리다이렉트되면 200이어도 인증 실패다
    print(f"login redirect: {'nid.naver.com' in final_url or 'login' in final_url.lower()}")

    if "json" in content_type:
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            print("json 파싱 실패")
            return 0
        print("json shape   :")
        print(describe_shape(data))
        articles = (data.get("result") or {}).get("articleList") if isinstance(data, dict) else None
        if isinstance(articles, list):
            # 쿠키가 실제로 인증되었는지는 summary 채워짐 여부로만 판별된다
            filled = sum(1 for a in articles if (a.get("item") or {}).get("summary"))
            print(f"summary filled: {filled}/{len(articles)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
