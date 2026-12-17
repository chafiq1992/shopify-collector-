import React, { useEffect, useState } from "react";
import { authFetch } from "../lib/auth";
import StorePicker from "../components/StorePicker";
import { normalizeStoreKey } from "../lib/stores";

function rememberedShop(store) {
  try {
    return (localStorage.getItem(`shopifyConnectShop:${store}`) || "").trim();
  } catch {
    return "";
  }
}

function StoreConnection({ store }) {
  const [status, setStatus] = useState(null);
  const [draft, setDraft] = useState(null);
  const [refresh, setRefresh] = useState(0);
  const [busy, setBusy] = useState(true);
  const [err, setErr] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    async function loadStatus() {
      setBusy(true);
      setErr("");
      try {
        const res = await authFetch(`/api/shopify/oauth/status?store=${encodeURIComponent(store)}`, {
          signal: controller.signal,
        });
        const data = await res.json();
        if (!res.ok || typeof data?.oauth_enabled !== "boolean") {
          throw new Error(data?.detail || "Could not check this store. Refresh the status to try again.");
        }
        if (!controller.signal.aborted) setStatus(data);
      } catch (e) {
        if (controller.signal.aborted) return;
        setStatus(null);
        setErr(e.message || "Could not check this store.");
      } finally {
        if (!controller.signal.aborted) setBusy(false);
      }
    }
    loadStatus();
    return () => controller.abort();
  }, [store, refresh]);

  const automatic = status?.grant_type === "client_credentials";
  const canInstall = status?.oauth_enabled === true && !automatic;
  const serverToken = status?.source === "env";
  const shop = canInstall ? draft ?? (status.shop || rememberedShop(store)) : status?.shop || "";
  const params = new URLSearchParams(location.search);
  const installed = params.get("connected") === "1" && params.get("store") === store;

  function editShop(value) {
    setDraft(value);
    setErr("");
    try { localStorage.setItem(`shopifyConnectShop:${store}`, value); } catch {}
  }

  function startOAuth() {
    if (busy || !canInstall || !normalizeStoreKey(store, "")) return;
    if (!shop.trim()) {
      setErr("Enter a shop domain like your-store.myshopify.com");
      return;
    }
    const query = new URLSearchParams({ store, shop: shop.trim() });
    window.location.href = `/api/shopify/oauth/start?${query}`;
  }

  return (
    <>
      <label className="block min-w-0">
        <div className="text-xs font-semibold text-gray-600">Shop domain</div>
        <input
          value={shop}
          onChange={(e) => editShop(e.target.value)}
          readOnly={!canInstall || busy}
          placeholder={canInstall ? "your-store.myshopify.com" : "—"}
          className="mt-1 w-full text-sm border border-gray-300 rounded-xl px-3 py-2 read-only:bg-gray-50"
        />
      </label>

      <div className="sm:col-span-2" aria-live="polite">
        {status && (
          <div className={`rounded-xl border px-4 py-3 text-sm ${status.connected
            ? "border-emerald-200 bg-emerald-50 text-emerald-950"
            : "border-gray-200 bg-gray-50 text-gray-800"}`}>
            <div className="font-semibold">
              {serverToken ? "Connected with a server token" : status.connected ? "Connected with OAuth" : "Not connected"}
            </div>
            {serverToken && (
              <p className="mt-1">
                {canInstall
                  ? "Collector will keep using the server token until an administrator removes it."
                  : "No installation is needed. OAuth is disabled for this store."}
              </p>
            )}
            {automatic && (
              <p className="mt-1">Collector renews the Shopify access token automatically. No browser installation is needed.</p>
            )}
            {!serverToken && !automatic && !canInstall && (
              <p className="mt-1">
                OAuth is disabled for this store. An administrator can register the store in{" "}
                <a className="underline" href="/invoices-verifier?settings=1">Invoice Verifier settings</a>.
              </p>
            )}
            {!serverToken && canInstall && !status.connected && (
              <p className="mt-1">Enter the shop domain to start the Shopify installation.</p>
            )}
            {installed && canInstall && status.source === "oauth" && <p className="mt-1">Installation complete.</p>}
            {status.scopes && (
              <details className="mt-2 text-xs">
                <summary className="cursor-pointer font-semibold">Granted permissions</summary>
                <p className="mt-1 break-words">{status.scopes.split(",").join(", ")}</p>
              </details>
            )}
          </div>
        )}
        {err && <p className="mt-2 text-sm text-amber-900" role="alert">{err}</p>}
      </div>

      <div className="sm:col-span-2 flex flex-wrap gap-2">
        {canInstall && (
          <button
            onClick={startOAuth}
            disabled={busy}
            className="px-4 py-2 rounded-xl text-sm font-semibold text-white bg-blue-600 hover:bg-blue-700 disabled:opacity-60"
          >
            {status.source === "oauth" ? "Reconnect with OAuth" : "Connect (OAuth install)"}
          </button>
        )}
        <button
          onClick={() => setRefresh((value) => value + 1)}
          disabled={busy}
          className="px-4 py-2 rounded-xl text-sm font-semibold border border-gray-300 bg-white hover:bg-gray-50 disabled:opacity-60"
        >
          {busy ? "Checking status…" : "Refresh status"}
        </button>
      </div>
    </>
  );
}

export default function ShopifyConnect({ store, setStore }) {
  function changeStore(next) {
    const params = new URLSearchParams(location.search);
    params.set("store", next);
    params.delete("connected");
    history.replaceState(null, "", `${location.pathname}?${params}`);
    setStore(next);
  }

  return (
    <div className="min-h-screen w-full bg-gray-50 text-gray-900">
      <div className="max-w-2xl mx-auto px-4 py-6">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-extrabold tracking-tight">Shopify Connect</h1>
            <p className="text-sm text-gray-600 mt-1">
              Select a store to check how Collector connects to Shopify.
            </p>
          </div>
          <button
            className="text-sm px-3 py-2 rounded-xl border border-gray-300 bg-white hover:bg-gray-50"
            onClick={() => {
              try {
                history.pushState(null, "", "/");
                try { window.dispatchEvent(new PopStateEvent("popstate")); } catch {}
              } catch { location.href = "/"; }
            }}
          >
            Back
          </button>
        </div>

        <div className="mt-5 grid grid-cols-1 sm:grid-cols-2 gap-4 rounded-2xl border border-gray-200 bg-white p-4">
          <label className="block">
            <div className="text-xs font-semibold text-gray-600">Store</div>
            <div className="mt-1">
              <StorePicker value={store} onChange={changeStore} />
            </div>
          </label>
          <StoreConnection key={store} store={store} />
        </div>
      </div>
    </div>
  );
}
