"""Connection modes, credential isolation, and renewal for Shopify Connect."""

import asyncio
import os
from urllib.parse import parse_qs, urlsplit
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.app import main
from backend.app import shopify_client_credentials as grants
from backend.app import shopify_oauth_routes as oauth


SHOP = "kids-test.myshopify.com"
START = f"/api/shopify/oauth/start?store=irrakids&shop={SHOP}"
STATUS = "/api/shopify/oauth/status?store=irrakids"


@pytest.fixture(autouse=True)
def config(monkeypatch):
    for name in list(os.environ):
        if name.startswith(("SHOPIFY_", "IRRAKIDS_", "IRRANOVA_")):
            monkeypatch.delenv(name)
    for name, value in {
        "SHOPIFY_OAUTH_STORES": "irranova",
        "SHOPIFY_CLIENT_ID": "shared-id",
        "SHOPIFY_CLIENT_SECRET": "shared-secret",
        "BASE_URL": "https://collector.example.test",
        "SHOPIFY_OAUTH_SCOPES": "read_orders",
        "OAUTH_STATE_SECRET": "state-test-key",
        "IRRAKIDS_STORE_DOMAIN": SHOP,
        "IRRAKIDS_SHOPIFY_PASSWORD": "static-token",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(oauth, "list_registered_shopify_store_labels", AsyncMock(return_value=[]))
    monkeypatch.setattr(oauth, "list_shopify_oauth_store_labels", AsyncMock(return_value=[]))
    monkeypatch.setattr(oauth, "get_shopify_oauth_record", AsyncMock(return_value=None))
    monkeypatch.setattr(grants, "_grants", {})
    monkeypatch.setattr(grants, "_locks", {})
    monkeypatch.setattr(grants, "_retry_after", {})


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(oauth.router)
    app.dependency_overrides[oauth.get_current_user] = lambda: object()
    app.dependency_overrides[oauth.get_session] = lambda: None
    with TestClient(app, follow_redirects=False) as client:
        yield client


@pytest.fixture
def managed(monkeypatch):
    monkeypatch.setenv("SHOPIFY_CLIENT_CREDENTIALS_STORES", " IRRAKIDS ")
    monkeypatch.setenv("SHOPIFY_CLIENT_ID_IRRAKIDS", "kids-id")
    monkeypatch.setenv("SHOPIFY_CLIENT_SECRET_IRRAKIDS", "kids-secret")
    calls = []

    async def exchange(self, url, *, data=None, headers=None, json=None):
        if headers:
            assert url == f"https://{SHOP}/admin/api/2025-01/graphql.json"
            assert headers == {"X-Shopify-Access-Token": f"temporary-{len(calls)}"}
            assert json == {"query": "{ shop { myshopifyDomain } }"}
            return httpx.Response(200, request=httpx.Request("POST", url),
                                  json={"data": {"shop": {"myshopifyDomain": SHOP}}})
        assert url == f"https://{SHOP}/admin/oauth/access_token"
        assert data == {"grant_type": "client_credentials", "client_id": "kids-id", "client_secret": "kids-secret"}
        assert not self.follow_redirects
        calls.append(url)
        await asyncio.sleep(0)
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "access_token": f"temporary-{len(calls)}", "expires_in": 86400, "scope": "read_orders,write_orders",
        })

    monkeypatch.setattr(httpx.AsyncClient, "post", exchange)
    return calls


def test_server_token_and_disabled_oauth(client, monkeypatch):
    expected = {"connected": True, "shop": SHOP, "scopes": None, "source": "env", "oauth_enabled": False}
    assert client.get(STATUS).json() == expected
    monkeypatch.setattr(oauth, "get_shopify_oauth_record", AsyncMock(return_value={
        "shop": "old.myshopify.com", "access_token": "old-token", "scopes": "read_customers",
    }))
    assert client.get(STATUS).json() == expected
    stores = client.get("/api/shopify/stores").json()["stores"]
    assert next(s for s in stores if s["key"] == "irrakids") == dict(expected, key="irrakids", label="irrakids")
    assert client.get(START).status_code == 400
    browser = client.get(START, headers={"Accept": "text/html"})
    assert browser.status_code == 303
    assert browser.headers["location"] == "/shopify-connect?store=irrakids"


@pytest.mark.parametrize("mode", ["listed", "registered", "wildcard"])
def test_browser_oauth_still_works_for_enabled_stores(client, monkeypatch, mode):
    if mode == "registered":
        monkeypatch.setenv("SHOPIFY_STORE_KEYS", "another")
        monkeypatch.setattr(oauth, "list_registered_shopify_store_labels", AsyncMock(return_value=["irranova"]))
    elif mode == "wildcard":
        monkeypatch.setenv("SHOPIFY_STORE_KEYS", "*")
    rec = {"shop": "other.myshopify.com", "access_token": "saved", "scopes": "read_orders"}
    monkeypatch.setattr(oauth, "get_shopify_oauth_record", AsyncMock(return_value=rec))
    status = client.get("/api/shopify/oauth/status?store=irranova").json()
    assert status == dict(connected=True, shop=rec["shop"], source="oauth", scopes="read_orders", oauth_enabled=True)
    start = client.get("/api/shopify/oauth/start?store=irranova")
    assert start.status_code == 302
    target = urlsplit(start.headers["location"])
    assert target.hostname == rec["shop"]
    assert parse_qs(target.query)["client_id"] == ["shared-id"]


def test_managed_status_and_callback_isolation(managed, client, monkeypatch):
    monkeypatch.setenv("SHOPIFY_STORE_KEYS", "*")
    listed = client.get("/api/shopify/stores").json()["stores"]
    assert next(s for s in listed if s["key"] == "irrakids")["grant_type"] == "client_credentials"
    assert not managed  # No network calls for the normal store picker.
    start = client.get(START.replace(SHOP, "other.myshopify.com"))
    assert start.status_code == 303 and start.headers["location"] == "/shopify-connect?store=irrakids"
    state = oauth.sign_state({"store": "irrakids", "shop": SHOP})
    callback = client.get("/api/shopify/oauth/callback", params={"state": state, "shop": SHOP, "code": "old"})
    assert callback.status_code == 400 and callback.json()["detail"] == "oauth not enabled for this store"
    assert not managed
    status = client.get(STATUS)
    assert status.json() == dict(connected=True, shop=SHOP, source="oauth", scopes="read_orders,write_orders",
                                 oauth_enabled=True, grant_type="client_credentials")
    assert len(managed) == 1
    assert client.get("/api/shopify/oauth/status?store=irranova").json()["connected"] is False


def test_status_discards_a_revoked_cached_grant(managed, client, monkeypatch):
    assert client.get(STATUS).status_code == 200
    rejected = httpx.Response(401, request=httpx.Request("POST", "https://example.test"), text="secret")
    with monkeypatch.context() as mock:
        mock.setattr(httpx.AsyncClient, "post", AsyncMock(return_value=rejected))
        result = client.get(STATUS)
        assert result.status_code == 502 and "secret" not in result.text
    assert client.get(STATUS).status_code == 200
    assert len(managed) == 2


@pytest.mark.asyncio
async def test_server_oauth_renews_once_for_concurrent_orders_and_overrides_static_token(managed, monkeypatch):
    now = 1000
    monkeypatch.setattr(grants, "time", type("Clock", (), {"monotonic": lambda: now}))
    results = await asyncio.gather(*(main.resolve_store_settings_effective(None) for _ in range(6)))
    assert results == [(SHOP, "temporary-1", "")] * 6
    assert len(managed) == 1
    now += 86400 - 200
    assert await main.resolve_store_settings_effective("IRRAKIDS") == (SHOP, "temporary-2", "")
    assert len(managed) == 2
    monkeypatch.setenv("IRRANOVA_STORE_DOMAIN", "other.myshopify.com")
    monkeypatch.setenv("IRRANOVA_SHOPIFY_PASSWORD", "other-token")
    assert (await main.resolve_store_settings_effective("irranova"))[:2] == ("other.myshopify.com", "other-token")
    assert len(managed) == 2


@pytest.mark.asyncio
async def test_failed_renewal_never_uses_expired_or_static_credentials(managed, monkeypatch):
    now = 1000
    monkeypatch.setattr(grants, "time", type("Clock", (), {"monotonic": lambda: now}))
    grant = await grants.get_grant("irrakids")
    monkeypatch.setattr(httpx.AsyncClient, "post", AsyncMock(side_effect=httpx.ConnectError("sensitive detail")))
    now += 86400 - 100
    assert await grants.get_grant("irrakids") == grant
    now += 101
    with pytest.raises(HTTPException) as exc:
        await main.resolve_store_settings_effective("irrakids")
    assert exc.value.status_code == 502 and "sensitive" not in exc.value.detail


@pytest.mark.parametrize("field, value", [
    ("SHOPIFY_CLIENT_SECRET_IRRAKIDS", ""),
    ("SHOPIFY_CLIENT_ID_IRRAKIDS", ""),
    ("IRRAKIDS_STORE_DOMAIN", "kids-test.myshopify.com.example.org"),
    ("IRRAKIDS_STORE_DOMAIN", "https://example.org/kids-test.myshopify.com"),
])
def test_no_shared_app_or_untrusted_host_fallback(managed, client, monkeypatch, field, value):
    monkeypatch.setenv(field, value)
    assert client.get(STATUS).status_code == 503
    assert not managed
