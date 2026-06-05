from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timezone
from typing import Any

from dateutil import parser as dateutil_parser
from lxml import etree

log = logging.getLogger(__name__)

NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "leg":  "http://www.legislation.gov.uk/namespaces/legislation",
    "dc":   "http://purl.org/dc/elements/1.1/",
    "dct":  "http://purl.org/dc/terms/",
    "rdf":  "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "ukm":  "http://www.legislation.gov.uk/namespaces/metadata",
}


def _text(el: etree._Element | None, xpath: str, ns: dict | None = None) -> str | None:
    if el is None:
        return None
    try:
        result = el.xpath(xpath, namespaces=ns or NS)
        if result:
            val = result[0]
            return val.strip() if isinstance(val, str) else getattr(val, "text", None)
    except Exception:
        pass
    return None


def _parse_date(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = dateutil_parser.parse(raw)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError):
        return None


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _extract_identifier_from_url(url: str) -> str | None:
    match = re.search(
        r"/(ukpga|uksi|ukla|asp|asc|mwa|ukppa|apni|nisi|nia|ukcm)/(\d{4})/([^/\s]+)", url
    )
    return f"{match.group(1)}/{match.group(2)}/{match.group(3)}" if match else None


def parse_atom_feed(xml_text: str) -> list[dict[str, Any]]:
    if not xml_text:
        return []
    try:
        root = etree.fromstring(xml_text.encode("utf-8"))
    except etree.XMLSyntaxError as exc:
        log.warning("Failed to parse Atom feed: %s", exc)
        return []

    entries = root.findall("atom:entry", NS) or root.findall(".//item")
    results = []
    for entry in entries:
        try:
            record = _parse_feed_entry(entry)
            if record:
                results.append(record)
        except Exception as exc:
            log.debug("Skipping malformed entry: %s", exc)
    return results


def _parse_feed_entry(entry: etree._Element) -> dict[str, Any] | None:
    raw_id = _text(entry, "atom:id/text()", NS) or _text(entry, "dc:identifier/text()", NS) or ""

    # I check alternate link first, then fall back to any atom:link
    link_el = entry.find("atom:link[@rel='alternate']", NS)
    if link_el is None:
        link_el = entry.find("atom:link", NS)
    link_href = link_el.get("href", "") if link_el is not None else ""

    identifier = _extract_identifier_from_url(raw_id or link_href)
    if not identifier:
        return None

    parts    = identifier.split("/")
    leg_type = parts[0] if parts else None
    year_str = parts[1] if len(parts) > 1 else None
    number   = parts[2] if len(parts) > 2 else None

    title = _text(entry, "atom:title/text()", NS) or _text(entry, "title/text()") or "Untitled"

    updated_raw = (
        _text(entry, "atom:updated/text()", NS)
        or _text(entry, "updated/text()")
        or _text(entry, "pubDate/text()")
    )

    # I prefer the @Value attribute used by the ukm: namespace
    status = (
        _text(entry, "ukm:DocumentMainType/@Value", NS)
        or _text(entry, "leg:status/text()", NS)
        or _text(entry, "ukm:DocumentMainType/text()", NS)
    )

    description = (
        _text(entry, "atom:summary/text()", NS)
        or _text(entry, "atom:content/text()", NS)
        or _text(entry, "description/text()")
    )

    base        = "https://www.legislation.gov.uk"
    doc_url     = link_href or f"{base}/{identifier}"
    data_xml_url = f"{base}/{identifier}/data.xml"

    return {
        "identifier":        identifier,
        "legislation_type":  leg_type,
        "year":              int(year_str) if year_str and year_str.isdigit() else None,
        "number":            number,
        "title":             title.strip(),
        "status":            status,
        "description":       description,
        "last_updated":      _parse_date(updated_raw),
        "document_url":      doc_url,
        "data_xml_url":      data_xml_url,
        "available_formats": ["html", "xml"],
    }


def parse_data_xml(xml_text: str, identifier: str) -> dict[str, Any]:
    empty = {"metadata": {}, "sections": [], "raw_xml": xml_text, "content_hash": _sha256(xml_text) if xml_text else ""}
    if not xml_text:
        return empty
    try:
        root = etree.fromstring(xml_text.encode("utf-8"))
    except etree.XMLSyntaxError as exc:
        log.warning("Malformed data.xml for %s: %s", identifier, exc)
        return empty

    return {
        "metadata":     _extract_metadata(root),
        "sections":     _extract_sections(root),
        "raw_xml":      xml_text,
        "content_hash": _sha256(xml_text),
    }


def _extract_metadata(root: etree._Element) -> dict[str, Any]:
    def t(xpath: str) -> str | None:
        return _text(root, xpath, NS)

    title = (
        t(".//ukm:Title/text()") or t(".//leg:Title/text()")
        or t(".//dc:title/text()") or t(".//*[local-name()='Title']/text()")
    )
    enacted_raw     = t(".//ukm:EnactmentDate/@Date") or t(".//*[local-name()='EnactmentDate']/@Date")
    last_updated_raw = t(".//ukm:LastModified/@Date") or t(".//dct:modified/text()")
    in_force_raw    = t(".//ukm:InForce/@Date") or t(".//*[local-name()='InForce']/@Date")
    status          = t(".//ukm:DocumentStatus/text()") or t(".//*[local-name()='DocumentStatus']/text()")

    body_sections = root.xpath(".//*[local-name()='Section' or local-name()='P1']", namespaces=NS)
    schedules     = root.xpath(".//*[local-name()='Schedule' or local-name()='Sch']", namespaces=NS)
    version_links = root.xpath(".//ukm:AlternativeVersions/ukm:Version | .//*[local-name()='Version']", namespaces=NS)

    return {
        "title":              title,
        "status":             status,
        "enacted_date":       _parse_date(enacted_raw),
        "last_updated":       _parse_date(last_updated_raw),
        "in_force_from":      _parse_date(in_force_raw),
        "section_count":      len(body_sections),
        "has_schedules":      len(schedules) > 0,
        "versions_available": len(version_links) or 1,
    }


def _extract_sections(root: etree._Element) -> list[dict[str, Any]]:
    chunks = []
    order  = 0

    def _plain_text(el: etree._Element) -> str:
        parts = []
        if el.text:
            parts.append(el.text.strip())
        for child in el:
            t = _plain_text(child)
            if t:
                parts.append(t)
            if child.tail:
                parts.append(child.tail.strip())
        return " ".join(p for p in parts if p)

    def _section_type(tag: str) -> str:
        tag = tag.lower()
        if "schedule" in tag or tag in ("sch",):
            return "schedule"
        if "part" in tag:
            return "part"
        if "chapter" in tag:
            return "chapter"
        return "section"

    SECTION_TAGS = {"section", "p1", "schedule", "sch", "part", "chapter", "crossheading", "p1group"}

    for el in root.iter():
        local = etree.QName(el.tag).localname.lower() if el.tag else ""
        if local not in SECTION_TAGS:
            continue

        section_ref = el.get("id") or el.get("IdURI") or el.get("DocumentURI") or ""

        # I use xpath here because local-name() is not supported by find()
        number_els = el.xpath(".//*[@class='LegNo']") or el.xpath(".//*[local-name()='Number']")
        title_els  = el.xpath(".//*[local-name()='Title']") or el.xpath(".//*[local-name()='Heading']")

        number_el = number_els[0] if number_els else None
        title_el  = title_els[0]  if title_els  else None

        number  = (number_el.text or "").strip() if number_el is not None else ""
        title   = (title_el.text  or "").strip() if title_el  is not None else ""
        content = _plain_text(el)

        if len(content) < 20:
            continue

        chunks.append({
            "section_ref":    section_ref,
            "section_number": number,
            "section_title":  title,
            "section_type":   _section_type(local),
            "content":        content[:10_000],
            "order_index":    order,
        })
        order += 1

    return chunks
