"""Fetch listings from the Kula board format.

A Kula careers page, `careers.kula.ai/<account>`, is a Next.js page whose
server-rendered React payload (`self.__next_f.push`) carries every listed job
with its offices, date and whole text. Kula's own API needs an account's
token, so the page's payload is the public data.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from urllib.parse import urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import (
    Board,
    iso_posted_timestamp,
    paced_get,
    posting_from_listing,
    raise_for_board,
    url_segments,
)
from core.fetching.posting import JobPosting

KULA_HOST = "careers.kula.ai"
KULA_BOARD = re.compile(r"/([a-z0-9][a-z0-9_-]*)/?", re.IGNORECASE)
_FLIGHT_CHUNK = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')
_FLIGHT_ROW = re.compile(rb"([0-9a-f]*):")
# A payload value naming another row: "$24" is row 24.
_ROW_REFERENCE = re.compile(r"\$([0-9a-f]+)")


def read_kula(url: str, company: str) -> list[JobPosting]:
    """GET https://careers.kula.ai/{account}

    One page whose React payload lists every job on the careers page, each
    job's text a row of its own the job names ("$24"). It states no total:
    the list matched the page's rendered job links on Alaffia Health (18)
    and Alaan (35) on 2026-12-14. An account Kula does not have answers 404.
    """
    found = KULA_BOARD.fullmatch(urlparse(url).path)
    if not found:
        raise ValueError(f"not a Kula careers page: {url}")
    account = found.group(1).lower()
    resp = paced_get(url)
    raise_for_board(resp)
    rows = flight_rows(resp.text)
    jobs = next((j for j in _job_lists(rows) if j is not None), None)
    if jobs is None:
        raise ValueError(f"no Kula job list on {url}")
    seen: dict[str, JobPosting] = {}
    for job in jobs:
        posting = _kula_posting(job, rows, account, company)
        if posting:
            seen[posting.url] = posting
    return list(seen.values())


def flight_rows(page: str) -> dict[str, str]:
    """The rows of a Next.js page's React payload, by id.

    The page pushes the payload in string chunks that split rows anywhere.
    A row is `<id>:<JSON>` to the end of its line, or `<id>:T<hex length>,`
    and that many UTF-8 bytes of text with no line end.
    """
    payload = "".join(json.loads(chunk) for chunk in _FLIGHT_CHUNK.findall(page)).encode()
    rows: dict[str, str] = {}
    pos = 0
    while pos < len(payload):
        head = _FLIGHT_ROW.match(payload, pos)
        if not head:
            end = payload.find(b"\n", pos)
            pos = len(payload) if end < 0 else end + 1
            continue
        pos = head.end()
        if payload[pos : pos + 1] == b"T":
            comma = payload.index(b",", pos)
            size = int(payload[pos + 1 : comma], 16)
            rows[head.group(1).decode()] = payload[comma + 1 : comma + 1 + size].decode()
            pos = comma + 1 + size
        else:
            end = payload.find(b"\n", pos)
            end = len(payload) if end < 0 else end
            rows[head.group(1).decode()] = payload[pos:end].decode()
            pos = end + 1
    return rows


def _job_lists(rows: dict[str, str]) -> Iterator[list[dict] | None]:
    for text in rows.values():
        if '"jobs":' not in text:
            continue
        try:
            yield _find_jobs(json.loads(text))
        except ValueError:
            continue


def _find_jobs(node: object) -> list[dict] | None:
    if isinstance(node, dict):
        jobs = node.get("jobs")
        if isinstance(jobs, list) and all(isinstance(j, dict) and "ats_job" in j for j in jobs):
            return jobs
        children = list(node.values())
    elif isinstance(node, list):
        children = node
    else:
        return None
    for child in children:
        found = _find_jobs(child)
        if found is not None:
            return found
    return None


def _kula_posting(job: dict, rows: dict[str, str], account: str, company: str) -> JobPosting | None:
    ats_job = job.get("ats_job") or {}
    offices = ats_job.get("offices") or []
    places = [o.get("location") or o.get("name") or "" for o in offices]
    remote = ats_job.get("workplace") == "remote" or any(o.get("remote") for o in offices)
    places = [*dict.fromkeys(p for p in places if p), *(["Remote"] if remote else [])]
    reference = _ROW_REFERENCE.fullmatch(str(ats_job.get("job_description") or ""))
    body = clean_html(rows.get(reference.group(1), "")) if reference else ""
    title = job.get("title")
    return posting_from_listing(
        company,
        title,
        places,
        f"https://{KULA_HOST}/{account}/{job['id']}" if job.get("id") else None,
        iso_posted_timestamp(job.get("launch_at")),
        raw={
            **{k: v for k, v in job.items() if k != "ats_job"},
            "ats_job": {k: v for k, v in ats_job.items() if k != "job_description"},
        },
        description=join_posting_sections(title, "; ".join(places), body) if body else "",
    )


def kula_board_of(url: str) -> tuple[Board, ...]:
    """The careers page of the Kula account a URL is on: the page or one of
    its jobs."""
    parsed = urlparse(url)
    if parsed.netloc.lower() != KULA_HOST:
        return ()
    segments = url_segments(parsed.path)
    if not segments or not KULA_BOARD.fullmatch(f"/{segments[0]}"):
        return ()
    account = segments[0].lower()
    return (Board(f"https://{KULA_HOST}/{account}", account),)
