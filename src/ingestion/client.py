from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential, before_sleep_log

from src.config import get_settings

log = logging.getLogger(__name__)
settings = get_settings()

# I keep a single shared client so connections are pooled across requests
_client: httpx.AsyncClient | None = None


def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            base_url=settings.LEGISLATION_BASE_URL,
            timeout=httpx.Timeout(settings.REQUEST_TIMEOUT),
            headers={"User-Agent": "LegislationIntelligencePlatform/1.0", "Accept-Encoding": "gzip, deflate"},
            follow_redirects=True,
            http2=True,
        )
    return _client


async def close_client() -> None:
    global _client
    if _client and not _client.is_closed:
        await _client.aclose()
        _client = None


_RETRYABLE = (httpx.ConnectError, httpx.ReadTimeout, httpx.ConnectTimeout, httpx.RemoteProtocolError)


def _make_retry():
    return retry(
        retry=retry_if_exception_type(_RETRYABLE),
        stop=stop_after_attempt(settings.MAX_RETRIES),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        before_sleep=before_sleep_log(log, logging.WARNING),
        reraise=True,
    )


@_make_retry()
async def fetch_feed(path: str, params: dict[str, Any] | None = None) -> str:
    client = _get_client()
    response = await client.get(path, params=params, headers={"Accept": "application/atom+xml, text/xml, */*"})
    response.raise_for_status()
    await asyncio.sleep(settings.RATE_LIMIT_DELAY)
    return response.text


@_make_retry()
async def fetch_xml(url: str) -> str:
    client = _get_client()
    response = await client.get(url, headers={"Accept": "application/xml, text/xml, */*"})
    if response.status_code in (404, 410):
        return ""
    response.raise_for_status()
    await asyncio.sleep(settings.RATE_LIMIT_DELAY)
    return response.text


@_make_retry()
async def fetch_html(url: str) -> str:
    client = _get_client()
    response = await client.get(url, headers={"Accept": "text/html, */*"})
    if response.status_code in (404, 410):
        return ""
    response.raise_for_status()
    await asyncio.sleep(settings.RATE_LIMIT_DELAY)
    return response.text
