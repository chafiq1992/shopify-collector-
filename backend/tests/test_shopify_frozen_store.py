"""A store Shopify has frozen must fail at once, not after a minute of retries."""

import asyncio
from contextlib import asynccontextmanager

import httpx
import pytest
from fastapi import HTTPException

from backend.app import main


@pytest.mark.parametrize("status, calls", [(402, 1), (500, 7)])
def test_only_a_frozen_store_is_not_retried(monkeypatch, status, calls):
    seen = []

    def answer(request):
        seen.append(request)
        return httpx.Response(status, json={"errors": "Unavailable Shop"})

    @asynccontextmanager
    async def client():
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as mocked:
            yield mocked

    async def settings(store):
        return "frozen.myshopify.com", "token", ""

    async def no_wait(seconds):
        return None

    monkeypatch.setattr(main, "_shared_shopify_http_client", client)
    monkeypatch.setattr(main, "resolve_store_settings_effective", settings)
    monkeypatch.setattr(main.asyncio, "sleep", no_wait)

    with pytest.raises(HTTPException) as failure:
        asyncio.run(main.shopify_graphql("{ shop { name } }", None, store="frozen"))

    assert len(seen) == calls
    # Callers read the status and this text to tell a refusal from a timeout.
    assert failure.value.status_code == 502
    assert f"error '{status}" in failure.value.detail
