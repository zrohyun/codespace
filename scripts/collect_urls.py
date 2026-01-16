#!/usr/bin/env python3
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Iterable

import requests
from bs4 import BeautifulSoup
from markdownify import markdownify as md
from readability import Document

URL_PATTERN = re.compile(r"https?://[^\s)\]}>\"']+")


def configure_logging(log_path: Path) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.FileHandler(log_path), logging.StreamHandler(sys.stdout)],
    )


def collect_markdown_files(source_dir: Path, processed_dir: Path) -> Iterable[Path]:
    for path in source_dir.rglob("*.md"):
        if processed_dir in path.parents:
            continue
        yield path


def extract_urls(text: str) -> list[str]:
    urls = URL_PATTERN.findall(text)
    cleaned: list[str] = []
    for url in urls:
        cleaned_url = url.rstrip(".,;:!?)\"]}'")
        cleaned.append(cleaned_url)
    return list(dict.fromkeys(cleaned))


def fetch_url(url: str, timeout: int = 20) -> tuple[str, str]:
    headers = {"User-Agent": "codespace-url-crawler/1.0"}
    response = requests.get(url, headers=headers, timeout=timeout)
    response.raise_for_status()
    html = response.text
    doc = Document(html)
    title = doc.short_title() or ""
    content_html = doc.summary(html_partial=True)
    content_md = md(content_html).strip()
    if not title:
        soup = BeautifulSoup(html, "html.parser")
        if soup.title and soup.title.string:
            title = soup.title.string.strip()
    if not content_md:
        soup = BeautifulSoup(html, "html.parser")
        content_md = soup.get_text(separator="\n").strip()
    return title, content_md


def write_results(
    output_dir: Path,
    source_file: Path,
    rows: list[dict[str, str]],
    source_dir: Path,
) -> None:
    relative = source_file.relative_to(source_dir)
    output_path = output_dir / relative.with_suffix(".jsonl")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    logging.info("Saved %s URL entries to %s", len(rows), output_path)


def move_to_processed(
    source_file: Path, source_dir: Path, processed_dir: Path
) -> None:
    destination = processed_dir / source_file.relative_to(source_dir)
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source_file), str(destination))
    logging.info("Moved %s to %s", source_file, destination)


def main() -> int:
    source_dir = Path(os.getenv("SOURCE_DIR", "content")).resolve()
    processed_dir = Path(os.getenv("PROCESSED_DIR", "processed")).resolve()
    output_dir = Path(os.getenv("OUTPUT_DIR", "output")).resolve()
    log_path = Path(os.getenv("LOG_FILE", "artifacts/url_crawl.log")).resolve()
    configure_logging(log_path)

    if not source_dir.exists():
        logging.error("Source directory does not exist: %s", source_dir)
        return 1

    markdown_files = list(collect_markdown_files(source_dir, processed_dir))
    if not markdown_files:
        logging.info("No markdown files found in %s", source_dir)
        return 0

    for md_file in markdown_files:
        logging.info("Processing %s", md_file)
        text = md_file.read_text(encoding="utf-8")
        urls = extract_urls(text)
        results: list[dict[str, str]] = []
        for url in urls:
            try:
                title, content = fetch_url(url)
                results.append(
                    {
                        "url": url,
                        "title": title,
                        "content": content,
                        "source_file": str(md_file.relative_to(source_dir)),
                        "fetched_at": dt.datetime.utcnow().isoformat() + "Z",
                    }
                )
                logging.info("Fetched %s (%s chars)", url, len(content))
            except Exception as exc:
                logging.warning("Failed to fetch %s: %s", url, exc)
        write_results(output_dir, md_file, results, source_dir)
        move_to_processed(md_file, source_dir, processed_dir)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
