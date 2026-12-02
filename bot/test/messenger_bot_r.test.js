// 실행: node --test bot/test
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const SCRIPT_PATH = path.join(__dirname, "..", "messenger_bot_r.js");
const bot = require(SCRIPT_PATH);

const CONFIG = {
  SUPABASE_URL: "https://example.supabase.co/",
  SUPABASE_ANON_KEY: "sb_publishable_test",
  DEVICE_ID: "phone-1",
  POLL_INTERVAL_MS: 120000,
  BATCH_SIZE: 5,
  SEND_DELAY_MS: 1500,
  HTTP_TIMEOUT_MS: 30000,
};

function fakeHttp(responder) {
  const calls = [];
  const httpPost = (url, headers, body, timeoutMs) => {
    const call = { url, headers, body: JSON.parse(body), timeoutMs };
    calls.push(call);
    return responder(call);
  };
  return { calls, httpPost };
}

function fakeRpc(overrides = {}) {
  const calls = { claim: [], complete: [], heartbeat: [] };
  return {
    calls,
    claim(limit) {
      calls.claim.push(limit);
      return overrides.claim ? overrides.claim(limit) : [];
    },
    complete(id, success, error) {
      calls.complete.push({ id, success, error });
      if (overrides.complete) overrides.complete(id, success, error);
    },
    heartbeat(deviceId, appInfo) {
      calls.heartbeat.push({ deviceId, appInfo });
      if (overrides.heartbeat) overrides.heartbeat(deviceId, appInfo);
    },
  };
}

function fakeLog() {
  const lines = { info: [], error: [] };
  return {
    lines,
    info: (m) => lines.info.push(String(m)),
    error: (m) => lines.error.push(String(m)),
  };
}

function deps(rpc, send, extra = {}) {
  const sleeps = [];
  return {
    sleeps,
    value: {
      config: CONFIG,
      rpc,
      send,
      sleep: (ms) => sleeps.push(ms),
      log: extra.log || fakeLog(),
    },
  };
}

test.describe("validateConfig", () => {
  test.it("accepts a filled config", () => {
    assert.deepEqual(bot.validateConfig(CONFIG), []);
  });

  test.it("rejects placeholders left from the template", () => {
    const problems = bot.validateConfig(bot.CONFIG);
    assert.ok(problems.some((p) => p.includes("SUPABASE_URL")));
    assert.ok(problems.some((p) => p.includes("SUPABASE_ANON_KEY")));
  });

  test.it("refuses a secret key because the phone must only hold the publishable key", () => {
    const problems = bot.validateConfig({ ...CONFIG, SUPABASE_ANON_KEY: "sb_secret_xxx" });
    assert.ok(problems.some((p) => p.includes("sb_secret_")));
  });

  test.it("rejects a polling interval under 30 seconds", () => {
    const problems = bot.validateConfig({ ...CONFIG, POLL_INTERVAL_MS: 1000 });
    assert.ok(problems.some((p) => p.includes("POLL_INTERVAL_MS")));
  });
});

test.describe("createRpcClient", () => {
  test.it("claims with the publishable key in the apikey header", () => {
    const http = fakeHttp(() => ({ status: 200, body: '[{"id":1,"room":"방","message":"글"}]' }));
    const rpc = bot.createRpcClient(CONFIG, http.httpPost);

    const items = rpc.claim(5);

    assert.deepEqual(items, [{ id: 1, room: "방", message: "글" }]);
    const call = http.calls[0];
    assert.equal(call.url, "https://example.supabase.co/rest/v1/rpc/claim_notifications");
    assert.equal(call.headers.apikey, "sb_publishable_test");
    assert.equal(call.headers["Content-Type"], "application/json; charset=utf-8");
    assert.ok(!("Authorization" in call.headers));
    assert.deepEqual(call.body, { p_limit: 5 });
    assert.equal(call.timeoutMs, 30000);
  });

  test.it("treats an empty claim response as no work", () => {
    const http = fakeHttp(() => ({ status: 200, body: "" }));
    assert.deepEqual(bot.createRpcClient(CONFIG, http.httpPost).claim(5), []);
  });

  test.it("sends complete and heartbeat arguments by their SQL names", () => {
    const http = fakeHttp(() => ({ status: 204, body: "" }));
    const rpc = bot.createRpcClient(CONFIG, http.httpPost);

    rpc.complete(7, false, "room session missing");
    rpc.heartbeat("phone-1", "minwon-alimi-bot/1.0");

    assert.match(http.calls[0].url, /\/rpc\/complete_notification$/);
    assert.deepEqual(http.calls[0].body, {
      p_id: 7,
      p_success: false,
      p_error: "room session missing",
    });
    assert.match(http.calls[1].url, /\/rpc\/record_heartbeat$/);
    assert.deepEqual(http.calls[1].body, {
      p_device_id: "phone-1",
      p_app_info: "minwon-alimi-bot/1.0",
    });
  });

  test.it("sends a null error on success", () => {
    const http = fakeHttp(() => ({ status: 204, body: "" }));
    bot.createRpcClient(CONFIG, http.httpPost).complete(7, true);
    assert.deepEqual(http.calls[0].body, { p_id: 7, p_success: true, p_error: null });
  });

  test.it("throws with the RPC name and status on an HTTP error", () => {
    const http = fakeHttp(() => ({ status: 401, body: '{"message":"Invalid API key"}' }));
    const rpc = bot.createRpcClient(CONFIG, http.httpPost);
    assert.throws(() => rpc.claim(5), /claim_notifications.*401/);
  });

  test.it("throws when the claim response is not a list", () => {
    const http = fakeHttp(() => ({ status: 200, body: '{"id":1}' }));
    const rpc = bot.createRpcClient(CONFIG, http.httpPost);
    assert.throws(() => rpc.claim(5), /claim_notifications/);
  });
});

test.describe("processOnce", () => {
  const items = [
    { id: 1, room: "민원방", message: "첫 글" },
    { id: 2, room: "민원방", message: "둘째 글" },
  ];

  test.it("sends each claimed item and reports success", () => {
    const rpc = fakeRpc({ claim: () => items });
    const sent = [];
    const d = deps(rpc, (room, message) => {
      sent.push([room, message]);
      return true;
    });

    const summary = bot.processOnce(d.value);

    assert.deepEqual(sent, [["민원방", "첫 글"], ["민원방", "둘째 글"]]);
    assert.deepEqual(rpc.calls.claim, [5]);
    assert.deepEqual(rpc.calls.complete, [
      { id: 1, success: true, error: null },
      { id: 2, success: true, error: null },
    ]);
    assert.deepEqual(summary, { claimed: 2, sent: 2, failed: 0, unreported: 0 });
  });

  test.it("records a heartbeat before claiming", () => {
    const order = [];
    const rpc = fakeRpc({
      heartbeat: () => order.push("heartbeat"),
      claim: () => {
        order.push("claim");
        return [];
      },
    });
    bot.processOnce(deps(rpc, () => true).value);
    assert.deepEqual(order, ["heartbeat", "claim"]);
    assert.equal(rpc.calls.heartbeat[0].deviceId, "phone-1");
    assert.match(rpc.calls.heartbeat[0].appInfo, /^minwon-alimi-bot\//);
  });

  test.it("still claims when the heartbeat fails", () => {
    const rpc = fakeRpc({
      heartbeat: () => {
        throw new Error("timeout");
      },
      claim: () => items.slice(0, 1),
    });
    const log = fakeLog();
    const summary = bot.processOnce(deps(rpc, () => true, { log }).value);
    assert.equal(summary.sent, 1);
    assert.ok(log.lines.error.some((l) => l.includes("heartbeat")));
  });

  test.it("pauses between messages but not after the last one", () => {
    const rpc = fakeRpc({ claim: () => items });
    const d = deps(rpc, () => true);
    bot.processOnce(d.value);
    assert.deepEqual(d.sleeps, [1500]);
  });

  test.it("reports a missing room session as a failure with a hint", () => {
    const rpc = fakeRpc({ claim: () => items.slice(0, 1) });
    const summary = bot.processOnce(deps(rpc, () => false).value);
    assert.equal(rpc.calls.complete[0].success, false);
    assert.match(rpc.calls.complete[0].error, /room session missing/);
    assert.deepEqual(summary, { claimed: 1, sent: 0, failed: 1, unreported: 0 });
  });

  test.it("treats a Java Boolean false as a failure", () => {
    // Rhino는 java.lang.Boolean을 객체로 넘길 수 있어 truthy 판정이 틀린다
    const javaFalse = { toString: () => "false" };
    const rpc = fakeRpc({ claim: () => items.slice(0, 1) });
    const summary = bot.processOnce(deps(rpc, () => javaFalse).value);
    assert.equal(summary.failed, 1);
  });

  test.it("reports a send exception as a failure and keeps going", () => {
    const rpc = fakeRpc({ claim: () => items });
    let n = 0;
    const summary = bot.processOnce(
      deps(rpc, () => {
        n += 1;
        if (n === 1) throw new Error("kakao crashed");
        return true;
      }).value,
    );
    assert.equal(rpc.calls.complete[0].success, false);
    assert.match(rpc.calls.complete[0].error, /kakao crashed/);
    assert.equal(rpc.calls.complete[1].success, true);
    assert.deepEqual(summary, { claimed: 2, sent: 1, failed: 1, unreported: 0 });
  });

  test.it("retries the report once because a lost report means a duplicate send", () => {
    let attempts = 0;
    const rpc = fakeRpc({
      claim: () => items.slice(0, 1),
      complete: () => {
        attempts += 1;
        if (attempts === 1) throw new Error("timeout");
      },
    });
    const summary = bot.processOnce(deps(rpc, () => true).value);
    assert.equal(attempts, 2);
    assert.deepEqual(summary, { claimed: 1, sent: 1, failed: 0, unreported: 0 });
  });

  test.it("counts reports that failed twice as unreported", () => {
    const rpc = fakeRpc({
      claim: () => items.slice(0, 1),
      complete: () => {
        throw new Error("down");
      },
    });
    const log = fakeLog();
    const summary = bot.processOnce(deps(rpc, () => true, { log }).value);
    assert.deepEqual(summary, { claimed: 1, sent: 1, failed: 0, unreported: 1 });
    assert.ok(log.lines.error.some((l) => l.includes("id=1")));
  });

  test.it("does nothing else when the queue is empty", () => {
    const rpc = fakeRpc();
    const sent = [];
    const summary = bot.processOnce(deps(rpc, (r, m) => sent.push(m)).value);
    assert.deepEqual(sent, []);
    assert.deepEqual(rpc.calls.complete, []);
    assert.deepEqual(summary, { claimed: 0, sent: 0, failed: 0, unreported: 0 });
  });

  test.it("propagates claim errors so the loop can log them", () => {
    const rpc = fakeRpc({
      claim: () => {
        throw new Error("HTTP 500");
      },
    });
    assert.throws(() => bot.processOnce(deps(rpc, () => true).value), /HTTP 500/);
  });

  test.it("never logs message bodies or room names", () => {
    const rpc = fakeRpc({ claim: () => items });
    const log = fakeLog();
    bot.processOnce(deps(rpc, () => false, { log }).value);
    const all = [...log.lines.info, ...log.lines.error].join("\n");
    assert.ok(!all.includes("첫 글"));
    assert.ok(!all.includes("민원방"));
  });
});

test.describe("runLoop", () => {
  test.it("polls, sleeps the interval and stops when asked", () => {
    let runs = 0;
    let stopped = false;
    const sleeps = [];
    bot.runLoop({
      runOnce: () => {
        runs += 1;
        if (runs === 3) stopped = true;
      },
      sleep: (ms) => sleeps.push(ms),
      intervalMs: 120000,
      isStopped: () => stopped,
      log: fakeLog(),
    });
    assert.equal(runs, 3);
    assert.deepEqual(sleeps, [120000, 120000]);
  });

  test.it("survives a failing poll", () => {
    let runs = 0;
    const log = fakeLog();
    bot.runLoop({
      runOnce: () => {
        runs += 1;
        if (runs === 1) throw new Error("network");
      },
      sleep: () => {},
      intervalMs: 1,
      isStopped: () => runs >= 2,
      log,
    });
    assert.equal(runs, 2);
    assert.ok(log.lines.error.some((l) => l.includes("network")));
  });

  test.it("exits when the sleep is interrupted", () => {
    let runs = 0;
    bot.runLoop({
      runOnce: () => {
        runs += 1;
      },
      sleep: () => {
        throw new Error("java.lang.InterruptedException");
      },
      intervalMs: 1,
      isStopped: () => false,
      log: fakeLog(),
    });
    assert.equal(runs, 1);
  });
});

test.describe("startBot", () => {
  function fakeBot() {
    const listeners = {};
    const sends = [];
    return {
      listeners,
      sends,
      addListener: (name, fn) => {
        listeners[name] = fn;
      },
      send: (room, message) => {
        sends.push([room, message]);
        return true;
      },
    };
  }

  test.it("starts nothing when the config is invalid", () => {
    const b = fakeBot();
    let started = false;
    const log = fakeLog();
    const handle = bot.startBot(b, {
      config: bot.CONFIG,
      httpPost: () => assert.fail("must not call the network"),
      startThread: () => {
        started = true;
      },
      sleep: () => {},
      log,
    });
    assert.equal(handle, null);
    assert.equal(started, false);
    assert.ok(log.lines.error.length > 0);
  });

  test.it("runs the loop in a thread and stops it on recompile", () => {
    const b = fakeBot();
    let body = null;
    let interrupted = false;
    const http = fakeHttp((call) => {
      if (call.url.endsWith("claim_notifications")) {
        return { status: 200, body: '[{"id":9,"room":"민원방","message":"새 글"}]' };
      }
      return { status: 204, body: "" };
    });
    const handle = bot.startBot(b, {
      config: CONFIG,
      httpPost: http.httpPost,
      startThread: (fn) => {
        body = fn;
        return { interrupt: () => (interrupted = true) };
      },
      sleep: () => {
        // 첫 폴링 직후 재컴파일이 일어난 상황
        b.listeners.startCompile();
      },
      log: fakeLog(),
    });

    assert.ok(handle);
    assert.equal(typeof b.listeners.startCompile, "function");
    body();

    assert.deepEqual(b.sends, [["민원방", "새 글"]]);
    assert.ok(interrupted);
    const complete = http.calls.find((c) => c.url.endsWith("complete_notification"));
    assert.deepEqual(complete.body, { p_id: 9, p_success: true, p_error: null });
  });
});

test.describe("Rhino compatibility", () => {
  const source = fs.readFileSync(SCRIPT_PATH, "utf8");
  const code = source
    .split("\n")
    .filter((line) => !line.trim().startsWith("//"))
    .join("\n");

  for (const [name, pattern] of [
    ["arrow functions", /=>/],
    ["let", /\blet\s/],
    ["const", /\bconst\s/],
    ["template literals", /`/],
    ["classes", /\bclass\s/],
    ["async", /\basync\s/],
    ["spread", /\.\.\./],
  ]) {
    test.it(`avoids ${name}`, () => {
      assert.doesNotMatch(code, pattern);
    });
  }

  test.it("ships placeholders only, never real keys", () => {
    assert.doesNotMatch(source, /sb_publishable_[A-Za-z0-9]{10,}/);
    assert.doesNotMatch(source, /sb_secret_[A-Za-z0-9]{6,}/);
    assert.doesNotMatch(source, /https:\/\/[a-z0-9]{20}\.supabase\.co/);
  });
});
