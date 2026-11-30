/**
 * 0-5 검증용 메신저봇R 테스트 스크립트 (레거시 API 기준).
 *
 * 확인할 것
 *  1. "!핑"  → 같은 방에 답장 (기본 동작)
 *  2. "!푸시" → TARGET_ROOM으로 먼저 말 걸기 (실제 서비스에서 큐 메시지를 보내는 방식)
 *  3. "!http" → 공기계에서 외부 HTTPS 호출 가능 여부 (Supabase 폴링 가능성)
 */

var TARGET_ROOM = "여기에_단톡방_이름";

function response(room, msg, sender, isGroupChat, replier) {
  if (msg === "!핑") {
    replier.reply("퐁 (" + room + ")");
    return;
  }

  if (msg === "!푸시") {
    // replyRoom은 봇 컴파일 이후 해당 방의 알림을 한 번 이상 받아야 동작한다
    var ok = Api.replyRoom(TARGET_ROOM, "[민원알리미 테스트] 푸시 발송 확인");
    replier.reply("replyRoom 결과: " + ok);
    return;
  }

  if (msg === "!http") {
    try {
      var res = org.jsoup.Jsoup.connect("https://httpbin.org/get")
        .ignoreContentType(true)
        .timeout(10000)
        .execute();
      replier.reply("HTTP 성공: " + res.statusCode());
    } catch (e) {
      replier.reply("HTTP 실패: " + e);
    }
  }
}
