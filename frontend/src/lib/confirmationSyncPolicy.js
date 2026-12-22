export const MAX_CONFIRMATION_BACKOFF_MS = 60_000;

export function queueItemBelongsToActor(item, actorId) {
  const queuedActor = String(item?.actorId || "").trim();
  const activeActor = String(actorId || "").trim();
  return !queuedActor || (!!activeActor && queuedActor === activeActor);
}

export function queueOrderKey(item) {
  const store = String(item?.store || "").trim().toLowerCase();
  const orderId = String(item?.orderId || "").trim();
  return `${store}::${orderId}`;
}

export function isBlockingConfirmationStatus(status) {
  return (
    status === 400
    || status === 401
    || status === 403
    || status === 404
    || status === 409
    || status === 422
    || status === "wrong-agent"
  );
}

export function isQueueItemBlocked(item) {
  return !!(item?.blocked || isBlockingConfirmationStatus(item?.lastStatus));
}

export function firstReadyQueueIndex(items, actorId, now = Date.now()) {
  // Per-order FIFO: keep writes for the same order strictly serialized (so an
  // "add N2" never jumps ahead of a failed "remove N1"), while allowing other
  // orders to drain instead of freezing the entire queue behind one dead order.
  const seenOrders = new Set();
  for (let i = 0; i < (items || []).length; i += 1) {
    const item = items[i];
    if (!queueItemBelongsToActor(item, actorId)) continue;
    const orderKey = queueOrderKey(item);
    if (seenOrders.has(orderKey)) continue;
    seenOrders.add(orderKey);
    if (isQueueItemBlocked(item)) continue;
    if (Number(item?.nextAttemptAt || 0) <= now) return i;
  }
  return -1;
}

export function summarizeSyncQueue(items) {
  const list = Array.isArray(items) ? items : [];
  const blockedOrderKeys = new Set();
  const blockedItems = [];
  const pendingItems = [];
  const blockedGroupsByKey = new Map();

  for (const item of list) {
    const orderKey = queueOrderKey(item);
    const directlyBlocked = isQueueItemBlocked(item);
    if (directlyBlocked) blockedOrderKeys.add(orderKey);
    if (directlyBlocked || blockedOrderKeys.has(orderKey)) {
      blockedItems.push(item);
      const existing = blockedGroupsByKey.get(orderKey);
      if (existing) {
        existing.items.push(item);
        if (!existing.error && item?.lastError) existing.error = item.lastError;
        if (!existing.status && item?.lastStatus) existing.status = item.lastStatus;
      } else {
        blockedGroupsByKey.set(orderKey, {
          orderKey,
          orderId: item?.orderId || "",
          orderLabel: item?.orderLabel || item?.orderId || "Order",
          store: item?.store || "",
          status: item?.lastStatus || null,
          error: item?.lastError || null,
          items: [item],
        });
      }
    } else {
      pendingItems.push(item);
    }
  }

  const retryingWithError = pendingItems.filter((item) => Number(item?.attempts || 0) >= 2 && item?.lastError);
  const latestError = [...blockedItems, ...pendingItems].reverse().find((item) => item?.lastError);

  return {
    count: list.length,
    pendingCount: pendingItems.length,
    blockedCount: blockedItems.length,
    retryingErrorCount: retryingWithError.length,
    blockedGroups: [...blockedGroupsByKey.values()],
    items: list,
    lastError: latestError?.lastError || null,
    lastStatus: latestError?.lastStatus || null,
  };
}

export function confirmationRetryDelay(attempts) {
  const safeAttempts = Math.max(1, Number(attempts || 1));
  return Math.min(
    MAX_CONFIRMATION_BACKOFF_MS,
    1000 * 2 ** Math.min(6, safeAttempts - 1),
  );
}

export function shouldRekeyConfirmationAction(status, detail) {
  return status === 409 && /already used for a different action/i.test(String(detail || ""));
}
