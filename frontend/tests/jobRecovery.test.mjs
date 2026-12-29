import assert from "node:assert/strict";
import test from "node:test";

import {
  activeJobStorageKey,
  classifyJobStatus,
  nextBackoffMs,
  pollDurableJob,
} from "../src/lib/jobRecovery.ts";

test("FE-02 actor- and tenant-scoped storage key", () => {
  assert.equal(activeJobStorageKey("tenant-a", "user-1"), "veridict-active-job:tenant-a:user-1");
  assert.notEqual(
    activeJobStorageKey("tenant-a", "user-1"),
    activeJobStorageKey("tenant-b", "user-1")
  );
  assert.equal(classifyJobStatus("QUEUED"), "active");
  assert.equal(classifyJobStatus("RETRYING"), "active");
  assert.equal(classifyJobStatus("SUCCEEDED"), "terminal_ok");
  assert.equal(classifyJobStatus("CANCELLED"), "terminal_err");
  assert.equal(nextBackoffMs(0, 1000, 8000), 1000);
  assert.equal(nextBackoffMs(2, 1000, 8000), 4000);
  assert.equal(nextBackoffMs(9, 1000, 8000), 8000);
});

test("FE-02 pollDurableJob recovers from transient network errors and completes", async () => {
  const calls = [];
  let cleared = false;
  let completedId = null;
  const res = await pollDurableJob("job-12345678", new AbortController().signal, {
    getJob: async () => {
      calls.push(calls.length);
      if (calls.length === 1) throw new Error("network blip");
      if (calls.length === 2) return { status: "RUNNING" };
      return { status: "SUCCEEDED", result_investigation_id: "inv-99" };
    },
    onStatus: () => {},
    onComplete: (id) => {
      completedId = id;
    },
    onError: () => assert.fail("should not error"),
    onClearStored: () => {
      cleared = true;
    },
    sleep: async () => {},
    maxForegroundPolls: 5,
  });
  assert.equal(res, "completed");
  assert.equal(completedId, "inv-99");
  assert.equal(cleared, true);
  assert.equal(calls.length, 3);
});

test("FE-02 pollDurableJob preserves stored job ID when foreground budget expires", async () => {
  let cleared = false;
  let lastStatus = "";
  const res = await pollDurableJob("job-long9999", new AbortController().signal, {
    getJob: async () => ({ status: "RUNNING" }),
    onStatus: (s) => {
      lastStatus = s;
    },
    onComplete: () => assert.fail("should not complete"),
    onError: () => assert.fail("should not error"),
    onClearStored: () => {
      cleared = true;
    },
    sleep: async () => {},
    maxForegroundPolls: 3,
  });
  assert.equal(res, "paused");
  assert.equal(cleared, false);
  assert.match(lastStatus, /still running/i);
});

test("FE-02 pollDurableJob aborts cleanly on account switch/unmount without clearing", async () => {
  const ac = new AbortController();
  let cleared = false;
  const res = await pollDurableJob("job-abort999", ac.signal, {
    getJob: async () => {
      ac.abort();
      return { status: "RUNNING" };
    },
    onStatus: () => {},
    onComplete: () => assert.fail("should not complete"),
    onError: () => assert.fail("should not error"),
    onClearStored: () => {
      cleared = true;
    },
    sleep: async () => {},
  });
  assert.equal(res, "aborted");
  assert.equal(cleared, false);
});

test("FE-02 pollDurableJob handles terminal failure and clears stored job ID", async () => {
  let cleared = false;
  let errMsg = "";
  const res = await pollDurableJob("job-fail9999", new AbortController().signal, {
    getJob: async () => ({ status: "FAILED", error: "provider timeout" }),
    onStatus: () => {},
    onComplete: () => assert.fail("should not complete"),
    onError: (m) => {
      errMsg = m;
    },
    onClearStored: () => {
      cleared = true;
    },
    sleep: async () => {},
  });
  assert.equal(res, "failed");
  assert.equal(cleared, true);
  assert.equal(errMsg, "provider timeout");
});
