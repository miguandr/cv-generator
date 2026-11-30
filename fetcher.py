#!/usr/bin/env python3
"""
Job posting fetcher — URL → clean job description text.
Tries simple HTTP first, falls back to Playwright for JS-rendered pages
(Greenhouse, Lever, Ashby, Workday, Personio).

Public API:
  fetch_job_description(url) -> str
"""

import argparse
import sys

import requests
from bs4 import BeautifulSoup

# ATS platforms that require a real browser to render job content
_JS_HEAVY_DOMAINS = (
    "greenhouse.io",
    "lever.co",
    "ashbyhq.com",
    "workday.com",
    "personio.de",
    "jobs.ashbyhq.com",
)

_REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )
}


def _is_js_heavy(url: str) -> bool:
    """Return True if the URL belongs to a known JS-heavy ATS platform."""
    return any(domain in url for domain in _JS_HEAVY_DOMAINS)


def _parse_html(html: str) -> str:
    """
    Extract readable text from raw HTML.

    We remove noise elements first (scripts, styles, nav), then try
    progressively broader selectors to find the job content area.
    Falls back to the full <body> if nothing specific matches.
    """
    soup = BeautifulSoup(html, "html.parser")

    # Remove elements that never contain job content
    for tag in soup(["script", "style", "nav", "footer", "header"]):
        tag.decompose()

    # Try to find the main content area — more specific first
    # CSS attribute selectors (*= means "contains") are cleaner than lambdas here
    candidates = [
        soup.find("main"),
        soup.find("article"),
        soup.select_one('[class*="job"],[class*="description"],[class*="posting"],[class*="content"]'),
        soup.select_one('[id*="job"],[id*="description"],[id*="content"]'),
        soup.find("body"),
    ]

    for element in candidates:
        if element:
            text = element.get_text(separator="\n", strip=True)
            if len(text) >= 200:
                return text

    return soup.get_text(separator="\n", strip=True)


def _fetch_with_requests(url: str) -> str:
    """
    Strategy 1: simple HTTP GET + BeautifulSoup.

    Returns empty string if the result looks like a JS-rendered shell
    (less than 200 chars after cleanup), signaling the caller to try Playwright.
    """
    response = requests.get(url, headers=_REQUEST_HEADERS, timeout=15)
    response.raise_for_status()
    text = _parse_html(response.text)
    return text if len(text) >= 200 else ""


def _fetch_with_playwright(url: str) -> str:
    """
    Strategy 2: headless Chromium via Playwright.

    Playwright is imported lazily so the module still loads even if
    playwright isn't installed (useful if someone just uses --text mode).
    We wait for networkidle to let JS finish rendering, then add a small
    buffer for any late-loading content.
    """
    # Lazy import — playwright is optional at import time
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise ValueError(
            "Playwright is not installed. Run: .venv/bin/pip install playwright && "
            ".venv/bin/playwright install chromium"
        )

    print("  Falling back to Playwright (headless browser)...")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(url, wait_until="networkidle", timeout=30_000)
        # Small buffer for late-rendering content (animations, lazy loads)
        page.wait_for_timeout(2_000)
        html = page.content()
        browser.close()

    return _parse_html(html)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def fetch_job_description(url: str) -> str:
    """
    Fetch a job posting URL and return the clean description text.

    Automatically detects JS-heavy ATS platforms and uses Playwright for those.
    For all other sites, tries a plain HTTP request first and only falls back
    to Playwright if the result looks empty or JS-rendered.

    Raises ValueError if content cannot be extracted.
    """
    print(f"Fetching job description from: {url}")

    if _is_js_heavy(url):
        # Skip the HTTP attempt entirely for known JS-heavy platforms
        print("  Detected JS-heavy ATS — using Playwright directly...")
        text = _fetch_with_playwright(url)
    else:
        text = _fetch_with_requests(url)
        if not text:
            # HTTP gave us a JS shell — try the browser
            text = _fetch_with_playwright(url)

    if not text or len(text) < 100:
        raise ValueError(
            f"Could not extract job description from {url}. "
            "The page may require login or have an unusual layout."
        )

    print(f"  Extracted {len(text):,} characters.")
    return text


# ---------------------------------------------------------------------------
# Standalone entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Fetch a job description from a URL or print raw text"
    )
    parser.add_argument("url", nargs="?", help="URL to fetch")
    parser.add_argument("--text", help="Use raw text directly (for pipeline testing)")
    args = parser.parse_args()

    if args.text:
        # Pass-through mode — useful to test the rest of the pipeline
        print(args.text)
        sys.exit(0)

    if not args.url:
        parser.print_help()
        sys.exit(1)

    try:
        result = fetch_job_description(args.url)
        print("\n" + "─" * 60)
        print(result[:2000])
        if len(result) > 2000:
            print(f"\n... ({len(result) - 2000:,} more characters)")
    except (ValueError, requests.RequestException) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
