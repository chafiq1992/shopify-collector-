import test from "node:test";
import assert from "node:assert/strict";

import {
  confirmationRetryDelay,
  firstReadyQueueIndex,
  isBlockingConfirmationStatus,
  isQueueItemBlocked,
  queueOrderKey,
  shouldRekeyConfirmationAction,
  summarizeSyncQueue,
} from "../src/lib/confirmationSyncPolicy.js";


test("confirmation actions stay FIFO while the first action backs off for the same order", () => {
  const items = [
    { id: "remove-n1", orderId: "gid://shopify/Order/1", store: "irranova", actorId: "agent-1", nextAttemptAt: 5_000 },
    { id: "add-n2", orderId: "gid://shopify/Order/1", store: "irranova", actorId: "agent-1", nextAttemptAt: 0 },
  ];
  assert.equal(firstReadyQueueIndex(items, "agent-1", 4_000), -1);
  assert.equal(firstReadyQueueIndex(items, "agent-1", 5_000), 0);
});


test("a permanently failed order never blocks actions for other orders", () => {
  const items = [
    {
      id: "bad-remove",
      orderId: "gid://shopify/Order/1",
      orderLabel: "#1001",
      store: "irranova",
      actorId: "agent-1",
      lastStatus: 400,
      lastError: "Shopify tag remove failed: [{'field': ['id'], 'message': 'Order does not exist'}]",
      nextAttemptAt: 0,
    },
    {
      id: "bad-add",
      orderId: "gid://shopify/Order/1",
      orderLabel: "#1001",
      store: "irranova",
      actorId: "agent-1",
      nextAttemptAt: 0,
    },
    {
      id: "good-confirm",
      orderId: "gid://shopify/Order/2",
      orderLabel: "#1002",
      store: "irranova",
      actorId: "agent-1",
      nextAttemptAt: 0,
    },
  ];
  // Item 0 is blocked (400) and Item 1 belongs to the same blocked order, so Item 2 runs immediately.
  assert.equal(firstReadyQueueIndex(items, "agent-1", 1_000), 2);
});


test("another order still drains while a different order backs off on transient error", () => {
  const items = [
    { id: "retry-1", orderId: "gid://shopify/Order/1", store: "irrakids", actorId: "agent-1", nextAttemptAt: 9_000 },
    { id: "ready-2", orderId: "gid://shopify/Order/2", store: "irrakids", actorId: "agent-1", nextAttemptAt: 0 },
  ];
  assert.equal(firstReadyQueueIndex(items, "agent-1", 4_000), 1);
});


test("another user's queued action does not block the active agent", () => {
  const items = [
    { id: "other", orderId: "gid://shopify/Order/1", actorId: "agent-2", nextAttemptAt: 0 },
    { id: "mine", orderId: "gid://shopify/Order/1", actorId: "agent-1", nextAttemptAt: 0 },
  ];
  assert.equal(firstReadyQueueIndex(items, "agent-1", 1_000), 1);
});


test("permanent 4xx failures are treated as blocking while 5xx stay retryable", () => {
  assert.equal(isBlockingConfirmationStatus(400), true);
  assert.equal(isBlockingConfirmationStatus(401), true);
  assert.equal(isBlockingConfirmationStatus(403), true);
  assert.equal(isBlockingConfirmationStatus(404), true);
  assert.equal(isBlockingConfirmationStatus(409), true);
  assert.equal(isBlockingConfirmationStatus(422), true);
  assert.equal(isBlockingConfirmationStatus(429), false);
  assert.equal(isBlockingConfirmationStatus(500), false);
  assert.equal(isBlockingConfirmationStatus(502), false);
  assert.equal(isBlockingConfirmationStatus(503), false);
  assert.equal(isQueueItemBlocked({ lastStatus: 400, blocked: false }), true);
  assert.equal(confirmationRetryDelay(1), 1_000);
  assert.equal(confirmationRetryDelay(20), 60_000);
});


test("summarizeSyncQueue separates blocked order chains from active pending writes", () => {
  const items = [
    {
      id: "a1",
      orderId: "gid://shopify/Order/1",
      orderLabel: "#1001",
      store: "irranova",
      action: "remove",
      tag: "n1",
      lastStatus: 400,
      lastError: "Order does not exist",
    },
    {
      id: "a2",
      orderId: "gid://shopify/Order/1",
      orderLabel: "#1001",
      store: "irranova",
      action: "add",
      tag: "n2",
    },
    {
      id: "b1",
      orderId: "gid://shopify/Order/2",
      orderLabel: "#1002",
      store: "irranova",
      action: "add",
      tag: "cod 22/12/26",
      attempts: 2,
      lastStatus: 502,
      lastError: "Shopify temporarily unavailable",
    },
  ];
  const summary = summarizeSyncQueue(items);
  assert.equal(summary.count, 3);
  assert.equal(summary.blockedCount, 2);
  assert.equal(summary.pendingCount, 1);
  assert.equal(summary.retryingErrorCount, 1);
  assert.equal(summary.blockedGroups.length, 1);
  assert.equal(summary.blockedGroups[0].orderKey, queueOrderKey(items[0]));
  assert.equal(summary.blockedGroups[0].items.length, 2);
  assert.equal(summary.blockedGroups[0].error, "Order does not exist");
});


test("only a true id collision receives a new client action id", () => {
  assert.equal(shouldRekeyConfirmationAction(409, "client_action_id was already used for a different action"), true);
  assert.equal(shouldRekeyConfirmationAction(409, "queued action belongs to another agent"), false);
});
