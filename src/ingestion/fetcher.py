from __future__ import annotations

import logging
from typing import Any, AsyncGenerator

from src.config import get_settings
from src.ingestion.client import fetch_feed, fetch_xml
from src.ingestion.parser import parse_atom_feed, parse_data_xml

log = logging.getLogger(__name__)
settings = get_settings()
BASE = settings.LEGISLATION_BASE_URL


def _list_feed_url(leg_type: str, page: int) -> str:
    return f"{BASE}/{leg_type}/data.feed?results-count={settings.MAX_RESULTS_PER_PAGE}&page={page}"


def _incremental_feed_url(leg_type: str) -> str:
    return f"{BASE}/{leg_type}/data.feed?results-count={settings.MAX_RESULTS_PER_PAGE}&page=1"


async def iter_full_legislation(leg_type: str) -> AsyncGenerator[dict[str, Any], None]:
    for page in range(1, settings.MAX_PAGES_PER_RUN + 1):
        url = _list_feed_url(leg_type, page)
        log.info("Fetching %s page %d …", leg_type, page)

        try:
            feed_xml = await fetch_feed(url)
        except Exception as exc:
            log.warning("Failed to fetch feed %s: %s", url, exc)
            break

        entries = parse_atom_feed(feed_xml)
        if not entries:
            break

        for entry in entries:
            yield await _enrich_entry(entry)

        # I stop early when the page isn't full — no more records exist
        if len(entries) < settings.MAX_RESULTS_PER_PAGE:
            break


async def iter_incremental_legislation(leg_type: str) -> AsyncGenerator[dict[str, Any], None]:
    log.info("Incremental fetch for %s …", leg_type)
    try:
        feed_xml = await fetch_feed(_incremental_feed_url(leg_type))
    except Exception as exc:
        log.warning("Failed incremental feed for %s: %s", leg_type, exc)
        return

    for entry in parse_atom_feed(feed_xml):
        yield await _enrich_entry(entry)


async def _enrich_entry(entry: dict[str, Any]) -> dict[str, Any]:
    identifier   = entry.get("identifier", "")
    data_xml_url = entry.get("data_xml_url", "")

    if not data_xml_url:
        return {**entry, "sections": [], "raw_xml": "", "content_hash": ""}

    try:
        xml_text = await fetch_xml(data_xml_url)
    except Exception as exc:
        log.warning("Could not fetch data.xml for %s: %s", identifier, exc)
        xml_text = ""

    parsed   = parse_data_xml(xml_text, identifier)
    metadata = parsed.get("metadata", {})
    merged   = {**entry}

    for key in ("title", "status", "enacted_date", "last_updated",
                "in_force_from", "section_count", "has_schedules", "versions_available"):
        if metadata.get(key) is not None:
            merged[key] = metadata[key]

    merged["sections"]          = parsed.get("sections", [])
    merged["raw_xml"]           = parsed.get("raw_xml", "")
    merged["content_hash"]      = parsed.get("content_hash", "")
    merged["available_formats"] = ["html", "xml", "rdf", "akn"]
    return merged
