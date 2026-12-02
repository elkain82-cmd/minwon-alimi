// 민원알리미 메신저봇R 발송 스크립트 (API2)
// 설치 방법은 bot/README.md 참고. 메신저봇R의 Rhino 엔진 호환을 위해 ES5 문법만 쓴다.

// ===== 설정: 공기계에 붙여 넣은 뒤 이 부분만 채운다 =====
var CONFIG = {
  // Supabase 프로젝트 주소 (https://xxxx.supabase.co)
  SUPABASE_URL: "https://YOUR-PROJECT.supabase.co",
  // 반드시 publishable 키(sb_publishable_...). secret 키는 공기계에 두지 않는다
  SUPABASE_ANON_KEY: "sb_publishable_REPLACE_ME",
  // 관리자 알림에서 어느 기기인지 구분하는 이름
  DEVICE_ID: "phone-1",
  POLL_INTERVAL_MS: 120000,
  BATCH_SIZE: 5,
  // 연속 발송 시 카카오톡 도배 제재를 피하기 위한 간격
  SEND_DELAY_MS: 1500,
  HTTP_TIMEOUT_MS: 30000
};
// ===== 설정 끝 =====

var VERSION = "minwon-alimi-bot/1.0";
var MIN_POLL_INTERVAL_MS = 30000;
var REPORT_ATTEMPTS = 2;
var ERROR_TEXT_LIMIT = 200;
var NO_SESSION_ERROR =
  "room session missing: send any message in the room once after the app starts";

function errorText(e) {
  var text = e && e.message ? String(e.message) : String(e);
  return text.slice(0, ERROR_TEXT_LIMIT);
}

function validateConfig(config) {
  var problems = [];
  var url = String(config.SUPABASE_URL || "");
  var key = String(config.SUPABASE_ANON_KEY || "");
  if (!/^https:\/\/.+/.test(url) || url.indexOf("YOUR-PROJECT") >= 0) {
    problems.push("SUPABASE_URL is not set");
  }
  if (key.indexOf("sb_secret_") === 0) {
    problems.push("SUPABASE_ANON_KEY must not be a sb_secret_ key");
  } else if (!key || key.indexOf("REPLACE_ME") >= 0) {
    problems.push("SUPABASE_ANON_KEY is not set");
  }
  if (!config.DEVICE_ID) {
    problems.push("DEVICE_ID is not set");
  }
  if (!(config.POLL_INTERVAL_MS >= MIN_POLL_INTERVAL_MS)) {
    problems.push("POLL_INTERVAL_MS must be at least " + MIN_POLL_INTERVAL_MS);
  }
  return problems;
}

// httpPost(url, headers, body, timeoutMs) -> { status, body }
function createRpcClient(config, httpPost) {
  var base = String(config.SUPABASE_URL).replace(/\/+$/, "") + "/rest/v1/rpc/";
  // 새 publishable 키는 JWT가 아니라서 Authorization 헤더 없이 apikey로만 보낸다
  var headers = {
    apikey: config.SUPABASE_ANON_KEY,
    "Content-Type": "application/json; charset=utf-8",
    Accept: "application/json",
    "User-Agent": VERSION
  };

  function call(name, args) {
    var res = httpPost(base + name, headers, JSON.stringify(args), config.HTTP_TIMEOUT_MS);
    var body = res.body ? String(res.body) : "";
    if (res.status < 200 || res.status >= 300) {
      throw new Error("rpc " + name + " failed: HTTP " + res.status + " " +
        body.slice(0, ERROR_TEXT_LIMIT));
    }
    return body ? JSON.parse(body) : null;
  }

  return {
    claim: function (limit) {
      var rows = call("claim_notifications", { p_limit: limit });
      if (rows === null) {
        return [];
      }
      if (!(rows instanceof Array)) {
        throw new Error("rpc claim_notifications returned a non-list response");
      }
      return rows;
    },
    complete: function (id, success, error) {
      call("complete_notification", {
        p_id: id,
        p_success: success,
        p_error: error === undefined ? null : error
      });
    },
    heartbeat: function (deviceId, appInfo) {
      call("record_heartbeat", { p_device_id: deviceId, p_app_info: appInfo });
    }
  };
}

function trySend(send, item) {
  try {
    // Rhino는 java.lang.Boolean을 객체로 넘길 수 있어 문자열로 비교한다
    return String(send(item.room, item.message)) === "true" ? null : NO_SESSION_ERROR;
  } catch (e) {
    return "send threw: " + errorText(e);
  }
}

function report(rpc, item, error, log) {
  var lastError = null;
  for (var attempt = 0; attempt < REPORT_ATTEMPTS; attempt++) {
    try {
      rpc.complete(item.id, error === null, error);
      return true;
    } catch (e) {
      lastError = e;
    }
  }
  // 보고가 끝내 실패하면 서버가 10분 뒤 재시도로 돌려 중복 발송될 수 있다
  log.error("report failed id=" + item.id + ": " + errorText(lastError));
  return false;
}

// deps: { config, rpc, send(room, message) -> boolean, sleep(ms), log }
function processOnce(deps) {
  var config = deps.config;
  var log = deps.log;
  try {
    deps.rpc.heartbeat(config.DEVICE_ID, VERSION);
  } catch (e) {
    log.error("heartbeat failed: " + errorText(e));
  }

  var items = deps.rpc.claim(config.BATCH_SIZE);
  var summary = { claimed: items.length, sent: 0, failed: 0, unreported: 0 };
  for (var i = 0; i < items.length; i++) {
    if (i > 0) {
      deps.sleep(config.SEND_DELAY_MS);
    }
    var error = trySend(deps.send, items[i]);
    if (error === null) {
      summary.sent++;
    } else {
      summary.failed++;
      log.error("send failed id=" + items[i].id + ": " + error);
    }
    if (!report(deps.rpc, items[i], error, log)) {
      summary.unreported++;
    }
  }
  if (summary.claimed > 0) {
    log.info("claimed=" + summary.claimed + " sent=" + summary.sent +
      " failed=" + summary.failed + " unreported=" + summary.unreported);
  }
  return summary;
}

// deps: { runOnce(), sleep(ms), intervalMs, isStopped(), log }
function runLoop(deps) {
  while (!deps.isStopped()) {
    try {
      deps.runOnce();
    } catch (e) {
      deps.log.error("poll failed: " + errorText(e));
    }
    if (deps.isStopped()) {
      break;
    }
    try {
      deps.sleep(deps.intervalMs);
    } catch (e) {
      // 재컴파일 시 interrupt로 깨어나므로 루프를 끝낸다
      break;
    }
  }
  deps.log.info("loop stopped");
}

// env: { config, httpPost, startThread(fn) -> { interrupt() }, sleep(ms), log }
function startBot(bot, env) {
  var problems = validateConfig(env.config);
  if (problems.length > 0) {
    env.log.error("config invalid: " + problems.join("; "));
    return null;
  }
  var rpc = createRpcClient(env.config, env.httpPost);
  var state = { stopped: false };
  var send = function (room, message) {
    return bot.send(room, message);
  };
  var thread = env.startThread(function () {
    runLoop({
      runOnce: function () {
        processOnce({ config: env.config, rpc: rpc, send: send, sleep: env.sleep, log: env.log });
      },
      sleep: env.sleep,
      intervalMs: env.config.POLL_INTERVAL_MS,
      isStopped: function () {
        return state.stopped;
      },
      log: env.log
    });
  });
  // 재컴파일하면 새 스크립트가 또 스레드를 띄우므로 이전 스레드를 멈춰 중복 발송을 막는다
  bot.addListener("startCompile", function () {
    state.stopped = true;
    thread.interrupt();
  });
  env.log.info(VERSION + " started, interval=" + env.config.POLL_INTERVAL_MS + "ms");
  return state;
}

// ===== 메신저봇R 연결부 (Node 테스트에서는 실행되지 않음) =====
function jsoupHttpPost(url, headers, body, timeoutMs) {
  var conn = org.jsoup.Jsoup.connect(url)
    .method(org.jsoup.Connection.Method.POST)
    .ignoreContentType(true)
    .ignoreHttpErrors(true)
    .timeout(timeoutMs)
    .requestBody(body);
  for (var name in headers) {
    conn = conn.header(name, headers[name]);
  }
  var res = conn.execute();
  return { status: res.statusCode(), body: String(res.body()) };
}

function javaStartThread(fn) {
  var thread = new java.lang.Thread(new java.lang.Runnable({ run: fn }));
  thread.setDaemon(true);
  thread.start();
  return thread;
}

if (typeof BotManager !== "undefined") {
  startBot(BotManager.getCurrentBot(), {
    config: CONFIG,
    httpPost: jsoupHttpPost,
    startThread: javaStartThread,
    sleep: function (ms) {
      java.lang.Thread.sleep(ms);
    },
    log: {
      info: function (m) {
        Log.i(m);
      },
      error: function (m) {
        Log.e(m);
      }
    }
  });
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    CONFIG: CONFIG,
    VERSION: VERSION,
    validateConfig: validateConfig,
    createRpcClient: createRpcClient,
    processOnce: processOnce,
    runLoop: runLoop,
    startBot: startBot
  };
}
