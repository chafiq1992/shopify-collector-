import React, { useEffect, useState } from "react";
import { authFetch } from "../lib/auth";

// Callers key this component by URL so an order change clears the old image
// immediately. A blob URL also lets staff open the full-size image in a tab
// without putting an access token into a link or a Shopify note.
export default function AgentScreenshot({ url, className = "w-full max-h-[70vh] object-contain rounded-xl border border-gray-200 bg-white" }) {
  const [image, setImage] = useState("");
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    setFailed(false);
    if (!url.startsWith("/api/order-screenshots/")) {
      setImage(url);
      return;
    }
    setImage("");
    const controller = new AbortController();
    let objectUrl;
    let active = true;
    const timeout = setTimeout(() => controller.abort(), 20000);
    async function load() {
      try {
        const response = await authFetch(url, {
          cache: "no-store", signal: controller.signal, redirect: "error",
        });
        if (!response.ok || response.headers.get("content-type")?.split(";")[0] !== "image/png") {
          throw new Error("Screenshot unavailable");
        }
        const blob = await response.blob();
        if (active) {
          objectUrl = URL.createObjectURL(blob);
          setImage(objectUrl);
        }
      } catch {
        if (active) setFailed(true);
      } finally {
        clearTimeout(timeout);
      }
    }
    load();
    return () => {
      active = false;
      clearTimeout(timeout);
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [url, attempt]);

  if (failed) return (
    <div role="status" className="py-3 text-sm text-gray-600">
      Screenshot unavailable.
      <button type="button" className="ml-2 font-semibold text-blue-700 underline" onClick={() => setAttempt(n => n + 1)}>Retry</button>
    </div>
  );
  if (!image) return <div role="status" className="py-3 text-sm text-gray-500">Loading screenshot…</div>;
  return (
    <a href={image} target="_blank" rel="noreferrer" className="block">
      <img src={image} alt="Agent screenshot" className={className} loading="lazy" referrerPolicy="no-referrer" onError={() => setFailed(true)} />
    </a>
  );
}
