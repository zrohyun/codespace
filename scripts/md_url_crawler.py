#!/usr/bin/env python3
import argparse
import json
import logging
import re
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from trafilatura import extract, extract_metadata

URL_REGEX = re.compile(r"https?://[^\s)\]}>\"']+")
TRAILING_PUNCTUATION = ".,;:)]}>\"'"

DEFAULT_MAX_RETRIES = 4
DEFAULT_TIMEOUT = 30


@contextmanager
def sqlite_connection(db_path: Path) -> Iterable[sqlite3.Connection]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        yield conn
        conn.commit()
    finally:
        conn.close()


def setup_logger(log_file: Path) -> logging.Logger:
    logger = logging.getLogger("md_url_crawler")
    logger.setLevel(logging.INFO)

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")

    file_handler = logging.FileHandler(log_file)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    return logger


def extract_urls(text: str) -> list[str]:
    urls = []
    seen = set()
    for match in URL_REGEX.findall(text):
        cleaned = match.rstrip(TRAILING_PUNCTUATION)
        if cleaned and cleaned not in seen:
            urls.append(cleaned)
            seen.add(cleaned)
    return urls


def html_to_markdown(html: str) -> str:
    content = extract(
        html,
        output_format="markdown",
        include_comments=False,
        include_tables=True,
    )
    if content:
        return content

    soup = BeautifulSoup(html, "html.parser")
    return soup.get_text("\n", strip=True)


def build_session(max_retries: int) -> requests.Session:
    retry = Retry(
        total=max_retries,
        backoff_factor=0.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session = requests.Session()
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def init_db(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS url_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT NOT NULL,
            source_md TEXT,
            status TEXT NOT NULL,
            error TEXT,
            title TEXT,
            content TEXT,
            fetched_at TEXT,
            attempts INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_url_source_md
        ON url_results(url, source_md);
        """
    )


def upsert_result(conn: sqlite3.Connection, entry: dict, attempt_count: int) -> None:
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO url_results (
            url,
            source_md,
            status,
            error,
            title,
            content,
            fetched_at,
            attempts,
            created_at,
            updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(url, source_md)
        DO UPDATE SET
            status=excluded.status,
            error=excluded.error,
            title=excluded.title,
            content=excluded.content,
            fetched_at=excluded.fetched_at,
            attempts=excluded.attempts,
            updated_at=excluded.updated_at;
        """,
        (
            entry["url"],
            entry.get("source_md"),
            entry["status"],
            entry.get("error"),
            entry.get("title"),
            entry.get("content"),
            entry.get("fetched_at"),
            attempt_count,
            now,
            now,
        ),
    )


def fetch_url(
    session: requests.Session,
    url: str,
    timeout: int,
    logger: logging.Logger,
) -> dict:
    fetched_at = datetime.now(timezone.utc).isoformat()
    try:
        response = session.get(
            url,
            timeout=timeout,
            headers={
                "User-Agent": (
                    "md-url-crawler/1.0 (+https://example.com) "
                    "requests"
                )
            },
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        logger.warning("Failed to fetch %s: %s", url, exc)
        return {
            "url": url,
            "status": "fail",
            "error": str(exc),
            "title": None,
            "content": None,
            "fetched_at": fetched_at,
        }

    html = response.text
    metadata = extract_metadata(html)
    title = metadata.title if metadata else None

    if not title:
        soup = BeautifulSoup(html, "html.parser")
        title_tag = soup.find("title")
        title = title_tag.get_text(strip=True) if title_tag else None

    content = html_to_markdown(html)

    return {
        "url": url,
        "status": "ok",
        "error": None,
        "title": title,
        "content": content,
        "fetched_at": fetched_at,
    }


def load_failed_urls(
    conn: sqlite3.Connection,
    max_retries: int,
    logger: logging.Logger,
) -> list[dict]:
    rows = conn.execute(
        """
        SELECT url, source_md, attempts
        FROM url_results
        WHERE status = 'fail' AND attempts < ?
        ORDER BY updated_at ASC;
        """,
        (max_retries,),
    ).fetchall()
    logger.info("Found %d failed URLs to retry", len(rows))
    return [
        {"url": row[0], "source_md": row[1], "attempts": row[2]} for row in rows
    ]


def process_markdown_file(
    path: Path,
    input_dir: Path,
    done_dir: Path,
    output_dir: Path,
    timeout: int,
    session: requests.Session,
    conn: sqlite3.Connection,
    logger: logging.Logger,
) -> None:
    logger.info("Processing %s", path)
    text = path.read_text(encoding="utf-8")
    urls = extract_urls(text)
    logger.info("Found %d URLs in %s", len(urls), path)

    results = []
    for url in urls:
        entry = fetch_url(session, url, timeout, logger)
        entry["source_md"] = str(path.relative_to(input_dir))
        results.append(entry)
        upsert_result(conn, entry, attempt_count=1)

    if results:
        relative_path = path.relative_to(input_dir)
        output_path = output_dir / relative_path
        output_path = output_path.with_suffix(".jsonl")
        output_path.parent.mkdir(parents=True, exist_ok=True)

        with output_path.open("w", encoding="utf-8") as handle:
            for entry in results:
                handle.write(json.dumps(entry, ensure_ascii=False))
                handle.write("\n")

    destination = done_dir / path.relative_to(input_dir)
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(path), destination)
    logger.info("Moved %s to %s", path, destination)


def retry_failed_urls(
    session: requests.Session,
    conn: sqlite3.Connection,
    timeout: int,
    max_retries: int,
    logger: logging.Logger,
) -> None:
    failed_entries = load_failed_urls(conn, max_retries, logger)
    for entry in failed_entries:
        url = entry["url"]
        attempt = entry["attempts"] + 1
        result = fetch_url(session, url, timeout, logger)
        result["source_md"] = entry["source_md"]
        upsert_result(conn, result, attempt_count=attempt)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Parse URLs from Markdown files and store content.")
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path("md_inbox"),
        help="Directory containing Markdown files.",
    )
    parser.add_argument(
        "--done-dir",
        type=Path,
        default=Path("md_done"),
        help="Directory to move processed Markdown files.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("outputs"),
        help="Directory to store extracted URL content.",
    )
    parser.add_argument(
        "--log-file",
        type=Path,
        default=Path("logs/md_url_crawler.log"),
        help="Log file path.",
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=Path("outputs/url_results.sqlite"),
        help="SQLite database path.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT,
        help="Timeout for HTTP requests in seconds.",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=DEFAULT_MAX_RETRIES,
        help="Maximum retry attempts for failed URLs.",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    args.log_file.parent.mkdir(parents=True, exist_ok=True)
    logger = setup_logger(args.log_file)

    input_dir = args.input_dir
    done_dir = args.done_dir
    output_dir = args.output_dir

    if args.max_retries < 1:
        logger.warning("max-retries must be >= 1; defaulting to 1")
        args.max_retries = 1

    session = build_session(args.max_retries)

    with sqlite_connection(args.db_path) as conn:
        init_db(conn)
        retry_failed_urls(session, conn, args.timeout, args.max_retries, logger)

        if not input_dir.exists():
            logger.warning("Input directory %s does not exist", input_dir)
            return 0

        markdown_files = sorted(input_dir.rglob("*.md"))
        if not markdown_files:
            logger.info("No markdown files found in %s", input_dir)
            return 0

        for path in markdown_files:
            process_markdown_file(
                path,
                input_dir=input_dir,
                done_dir=done_dir,
                output_dir=output_dir,
                timeout=args.timeout,
                session=session,
                conn=conn,
                logger=logger,
            )

    logger.info("Processing complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
