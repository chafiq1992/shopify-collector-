"""Shopify OAuth for apps installed in the store owner's own organization."""

from __future__ import annotations

import asyncio
import os
import re
import time
from dataclasses import dataclass, field

import httpx
from fastapi import HTTPException


def enabled(store: str) -> bool:
    # Explicit store keys only. Never send a shared OAuth app's credentials.
    raw = os.getenv("SHOPIFY_CLIENT_CREDENTIALS_STORES", "")
    return bool(store) and store in {s.strip().lower() for s in raw.split(",")}


def _settings(store: str) -> tuple[str, str, str]:
    suffix = re.sub(r"[^A-Z0-9]+", "_", store.upper()).strip("_")
    shop = os.getenv(f"SHOPIFY_SHOP_DOMAIN_{suffix}", "").strip().lower()
    if not shop and store in {"irrakids", "irranova"}:
        shop = os.getenv(f"{suffix}_STORE_DOMAIN", "").strip().lower()
    client_id = os.getenv(f"SHOPIFY_CLIENT_ID_{suffix}", "").strip()
    secret = os.getenv(f"SHOPIFY_CLIENT_SECRET_{suffix}", "").strip()
    valid_shop = re.fullmatch(r"[a-z0-9][a-z0-9-]*\.myshopify\.com", shop)
    if not enabled(store) or not valid_shop or not client_id or not secret:
        raise HTTPException(503, "Shopify OAuth needs a configured shop domain and dedicated app credentials.")
    return shop, client_id, secret


@dataclass(frozen=True)
class Grant:
    shop: str
    token: str = field(repr=False)
    scopes: str
    expires_at: float


# Collector runs one process. Renew on demand and coalesce concurrent orders.
_grants: dict[tuple[str, str, str], Grant] = {}
_locks: dict[str, asyncio.Lock] = {}
_retry_after: dict[tuple[str, str, str], float] = {}


async def get_grant(store: str) -> Grant:
    shop, client_id, secret = _settings(store)
    key = store, shop, client_id
    async with _locks.setdefault(store, asyncio.Lock()):
        current = _grants.get(key)
        now = time.monotonic()
        if current and now < current.expires_at - 30:
            if now < current.expires_at - 300 or now < _retry_after.get(key, 0):
                return current
        if now < _retry_after.get(key, 0):
            raise HTTPException(502, "Shopify OAuth is unavailable. Try again shortly.")
        try:
            async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
                response = await client.post(
                    f"https://{shop}/admin/oauth/access_token",
                    data={"grant_type": "client_credentials", "client_id": client_id, "client_secret": secret},
                )
                response.raise_for_status()
                data = response.json()
            token = data["access_token"]
            lifetime = int(data["expires_in"])
            if not isinstance(token, str) or not token.strip() or lifetime <= 0:
                raise ValueError("Invalid grant")
        except (httpx.HTTPError, ValueError, KeyError, TypeError, OverflowError):
            # Keep serving with the current OAuth token during a transient renewal
            # failure, never an expired token or a different app's static token.
            _retry_after[key] = time.monotonic() + 15
            if current and time.monotonic() < current.expires_at - 30:
                return current
            raise HTTPException(502, "Shopify OAuth failed. Check the app installation and credentials.") from None
        grant = Grant(shop, token.strip(), str(data.get("scope") or ""), now + lifetime)
        _grants[key] = grant
        _retry_after.pop(key, None)
        return grant


async def check_connection(store: str) -> dict:
    """Confirm the cached grant still works when the user checks Shopify Connect."""
    grant = await get_grant(store)
    version = os.getenv("SHOPIFY_API_VERSION", "2025-01").strip()
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(
                f"https://{grant.shop}/admin/api/{version}/graphql.json",
                headers={"X-Shopify-Access-Token": grant.token},
                json={"query": "{ shop { myshopifyDomain } }"},
            )
            if response.status_code == 401:
                shop, client_id, _ = _settings(store)
                key = store, shop, client_id
                if _grants.get(key) is grant:
                    _grants.pop(key)
            response.raise_for_status()
            if response.json()["data"]["shop"]["myshopifyDomain"] != grant.shop:
                raise ValueError("Shop mismatch")
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        raise HTTPException(502, "Could not verify the Shopify connection. Check the app and refresh status.") from None
    return connection_status(store)


def connection_status(store: str) -> dict:
    # Loading a store picker on every page must not make a Shopify request.
    try:
        shop, client_id, _ = _settings(store)
    except HTTPException:
        shop, client_id = None, None
    cached = _grants.get((store, shop, client_id)) if shop else None
    return {
        "connected": bool(shop),
        "shop": shop,
        "scopes": cached.scopes if cached and cached.expires_at > time.monotonic() else None,
        "source": "oauth",
        "grant_type": "client_credentials",
        "oauth_enabled": True,
    }
