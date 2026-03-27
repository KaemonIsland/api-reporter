"""
Respectful site crawler for API discovery.

Crawls a website by following links within the same domain, capturing all
network traffic to discover API endpoints. Designed to be polite:

- Respects robots.txt
- Configurable rate limiting (delay between page loads)
- Max page cap to prevent runaway crawls
- URL deduplication and normalization
- Prioritizes diverse path patterns over redundant pages
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import urljoin, urlparse, urlunparse, parse_qs, urlencode
from urllib.robotparser import RobotFileParser

from playwright.async_api import async_playwright, Page, Request, Response

from api_maker.models import CapturedExchange, CapturedRequest, CapturedResponse
from api_maker.capture import _should_capture, _scroll_page, _parse_query_params, MAX_BODY_SIZE


# Extensions that are never useful to crawl
SKIP_EXTENSIONS = {
    ".css", ".js", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico",
    ".woff", ".woff2", ".ttf", ".eot", ".map", ".webp", ".avif",
    ".mp4", ".webm", ".ogg", ".mp3", ".wav", ".pdf", ".zip",
    ".gz", ".tar", ".rar", ".7z", ".exe", ".dmg", ".apk",
    ".xml", ".rss", ".atom",
}

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

# Used for robots.txt checks — identifies us honestly for site operators
BOT_USER_AGENT = "api-maker-crawler/0.1 (respectful API discovery bot)"


@dataclass
class CrawlStats:
    """Live statistics for the crawl."""
    pages_visited: int = 0
    pages_queued: int = 0
    pages_skipped_robots: int = 0
    pages_skipped_duplicate: int = 0
    pages_failed: int = 0
    exchanges_captured: int = 0
    api_exchanges_captured: int = 0
    start_time: float = field(default_factory=time.time)

    @property
    def elapsed(self) -> float:
        return time.time() - self.start_time

    @property
    def pages_per_minute(self) -> float:
        elapsed = self.elapsed
        if elapsed == 0:
            return 0
        return (self.pages_visited / elapsed) * 60


@dataclass
class CrawlConfig:
    """Configuration for the crawler."""
    max_pages: int = 50
    max_depth: int = 4
    delay: float = 1.5          # seconds between page loads
    page_timeout: int = 20000   # ms to wait for page load
    wait_after_load: float = 2  # seconds to wait for async requests
    scroll: bool = True
    max_scrolls: int = 3
    scroll_pause: float = 0.5
    respect_robots: bool = True
    headless: bool = True
    browser_type: str = "chromium"
    include_subdomains: bool = True
    url_pattern: str | None = None   # regex to filter which URLs to crawl
    exclude_pattern: str | None = None  # regex to exclude URLs


def _normalize_url(url: str) -> str:
    """Normalize a URL for deduplication."""
    parsed = urlparse(url)

    # Remove fragment
    normalized = parsed._replace(fragment="")

    # Sort query parameters for consistent comparison
    if normalized.query:
        params = parse_qs(normalized.query, keep_blank_values=True)
        sorted_query = urlencode(sorted(params.items()), doseq=True)
        normalized = normalized._replace(query=sorted_query)

    # Remove trailing slash for consistency (except root)
    path = normalized.path
    if path != "/" and path.endswith("/"):
        normalized = normalized._replace(path=path.rstrip("/"))

    return urlunparse(normalized)


def _url_fingerprint(url: str) -> str:
    """Generate a short fingerprint for a URL."""
    return hashlib.sha256(_normalize_url(url).encode()).hexdigest()[:16]


def _extract_domain(hostname: str) -> str:
    """Extract the registrable domain (e.g., edhrec.com from json.edhrec.com)."""
    parts = hostname.split(".")
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return hostname


def _is_same_site(url: str, target_domain: str, include_subdomains: bool) -> bool:
    """Check if a URL belongs to the same site."""
    parsed = urlparse(url)
    host = parsed.hostname or ""
    if include_subdomains:
        return _extract_domain(host) == target_domain
    return host == target_domain or _extract_domain(host) == target_domain


def _should_crawl_url(url: str, config: CrawlConfig) -> bool:
    """Check if a URL should be added to the crawl queue."""
    parsed = urlparse(url)

    # Only HTTP/HTTPS
    if parsed.scheme not in ("http", "https"):
        return False

    # Skip file extensions we don't care about
    path_lower = parsed.path.lower()
    for ext in SKIP_EXTENSIONS:
        if path_lower.endswith(ext):
            return False

    # Skip common non-content paths
    skip_paths = ["/wp-admin", "/wp-login", "/login", "/logout", "/signup",
                  "/register", "/admin", "/cart", "/checkout", "/account"]
    for sp in skip_paths:
        if path_lower.startswith(sp):
            return False

    # Apply include pattern
    if config.url_pattern:
        if not re.search(config.url_pattern, url, re.IGNORECASE):
            return False

    # Apply exclude pattern
    if config.exclude_pattern:
        if re.search(config.exclude_pattern, url, re.IGNORECASE):
            return False

    return True


def _path_pattern(url: str) -> str:
    """
    Extract a structural pattern from a URL path for diversity scoring.
    e.g., /cards/sol-ring -> /cards/*, /sets/khm -> /sets/*
    """
    parsed = urlparse(url)
    segments = [s for s in parsed.path.strip("/").split("/") if s]
    if not segments:
        return "/"
    # Keep first 2 segments as the pattern, wildcard the rest
    if len(segments) <= 2:
        return "/" + "/".join(segments)
    return "/" + "/".join(segments[:2]) + "/*"


def _fetch_robots_txt(domain: str, scheme: str = "https") -> RobotFileParser | None:
    """Fetch and parse robots.txt for a domain."""
    import urllib.request
    import urllib.error

    rp = RobotFileParser()
    robots_url = f"{scheme}://{domain}/robots.txt"
    rp.set_url(robots_url)

    try:
        # Use a short timeout for robots.txt
        req = urllib.request.Request(robots_url, headers={"User-Agent": BOT_USER_AGENT})
        with urllib.request.urlopen(req, timeout=10) as response:
            body = response.read().decode("utf-8", errors="replace")
            rp.parse(body.splitlines())
        return rp
    except (urllib.error.URLError, urllib.error.HTTPError, OSError):
        # If robots.txt can't be fetched, assume everything is allowed
        return None


def _robots_allows(rp: RobotFileParser | None, url: str) -> bool:
    """Check if robots.txt allows crawling a URL."""
    if rp is None:
        return True
    return rp.can_fetch("*", url)


def _get_crawl_delay(rp: RobotFileParser | None) -> float | None:
    """Get the crawl-delay from robots.txt if specified."""
    if rp is None:
        return None
    try:
        delay = rp.crawl_delay("*")
        if delay is not None:
            return float(delay)
    except Exception:
        pass
    return None


async def crawl_and_capture(
    target_url: str,
    config: CrawlConfig | None = None,
    on_exchange: Callable[[CapturedExchange], None] | None = None,
    on_page: Callable[[str, CrawlStats], None] | None = None,
) -> tuple[list[CapturedExchange], CrawlStats]:
    """
    Crawl a website following links and capture all network exchanges.

    Args:
        target_url: Starting URL.
        config: Crawl configuration (uses defaults if None).
        on_exchange: Callback for each captured exchange.
        on_page: Callback when visiting each page, receives (url, stats).

    Returns:
        Tuple of (exchanges list, crawl stats).
    """
    if config is None:
        config = CrawlConfig()

    stats = CrawlStats()
    exchanges: list[CapturedExchange] = []
    pending_requests: dict[str, CapturedRequest] = {}

    # Parse target to get domain info
    target_parsed = urlparse(target_url)
    target_domain = _extract_domain(target_parsed.hostname or "")
    target_host = target_parsed.hostname or ""
    scheme = target_parsed.scheme or "https"

    # Fetch robots.txt
    robots: RobotFileParser | None = None
    if config.respect_robots:
        print(f"[*] Fetching robots.txt for {target_host}...")
        robots = await asyncio.get_event_loop().run_in_executor(
            None, _fetch_robots_txt, target_host, scheme
        )
        if robots:
            print("[*] robots.txt loaded — will respect crawl rules.")
            # Check if robots.txt specifies a crawl delay
            robots_delay = _get_crawl_delay(robots)
            if robots_delay is not None and robots_delay > config.delay:
                print(f"[*] robots.txt requests {robots_delay}s crawl delay — respecting it.")
                config.delay = robots_delay
        else:
            print("[*] No robots.txt found (or unreachable) — crawling freely.")

    # URL tracking
    visited: set[str] = set()           # fingerprints of visited URLs
    queued_fps: set[str] = set()        # fingerprints of queued URLs
    pattern_counts: dict[str, int] = defaultdict(int)  # count pages per path pattern

    # Priority queue: (priority, depth, url)
    # Lower priority = visited first. We prioritize diverse path patterns.
    queue: list[tuple[int, int, str]] = []

    def enqueue(url: str, depth: int):
        """Add a URL to the crawl queue with priority scoring."""
        normalized = _normalize_url(url)
        fp = _url_fingerprint(normalized)

        if fp in visited or fp in queued_fps:
            stats.pages_skipped_duplicate += 1
            return

        if not _is_same_site(normalized, target_domain, config.include_subdomains):
            return

        if not _should_crawl_url(normalized, config):
            return

        if config.respect_robots and not _robots_allows(robots, normalized):
            stats.pages_skipped_robots += 1
            return

        if depth > config.max_depth:
            return

        # Priority: prefer diverse patterns, lower depth
        pattern = _path_pattern(normalized)
        seen_count = pattern_counts.get(pattern, 0)
        # Score: depth * 10 + pattern_repetition * 5
        # This ensures we explore broadly before going deep into one section
        priority = depth * 10 + seen_count * 5

        queued_fps.add(fp)
        queue.append((priority, depth, normalized))
        queue.sort(key=lambda x: x[0])
        stats.pages_queued = len(queue)

    # Set up response/request handlers (shared across pages)
    def make_handlers(page_exchanges, page_pending):
        async def handle_request(request: Request):
            if not _should_capture(request.url, request.resource_type):
                return
            try:
                post_data = request.post_data
            except Exception:
                post_data = None

            captured = CapturedRequest(
                method=request.method,
                url=request.url,
                headers=dict(request.headers),
                query_params=_parse_query_params(request.url),
                body=post_data,
                content_type=request.headers.get("content-type"),
                timestamp=time.time(),
            )
            key = f"{request.method}:{request.url}"
            page_pending[key] = captured

        async def handle_response(response: Response):
            key = f"{response.request.method}:{response.request.url}"
            captured_req = page_pending.pop(key, None)
            if captured_req is None:
                return

            body = None
            content_type = response.headers.get("content-type", "")
            try:
                if "json" in content_type or "text" in content_type or "xml" in content_type:
                    raw = await response.body()
                    if len(raw) <= MAX_BODY_SIZE:
                        body = raw.decode("utf-8", errors="replace")
            except Exception:
                pass

            captured_resp = CapturedResponse(
                status=response.status,
                headers=dict(response.headers),
                body=body,
                content_type=content_type,
            )

            exchange = CapturedExchange(request=captured_req, response=captured_resp)
            page_exchanges.append(exchange)
            exchanges.append(exchange)

            stats.exchanges_captured += 1
            if exchange.is_api_call:
                stats.api_exchanges_captured += 1

            if on_exchange:
                on_exchange(exchange)

        return handle_request, handle_response

    # Seed the queue
    enqueue(target_url, 0)

    async with async_playwright() as pw:
        launcher = getattr(pw, config.browser_type)
        browser = await launcher.launch(headless=config.headless)
        context = await browser.new_context(
            user_agent=USER_AGENT,
            viewport={"width": 1920, "height": 1080},
        )
        page = await context.new_page()

        page_exchanges: list[CapturedExchange] = []
        page_pending: dict[str, CapturedRequest] = {}
        handle_request, handle_response = make_handlers(page_exchanges, page_pending)
        page.on("request", handle_request)
        page.on("response", handle_response)

        last_request_time = 0.0

        while queue and stats.pages_visited < config.max_pages:
            # Pop highest priority URL
            _, depth, url = queue.pop(0)

            fp = _url_fingerprint(url)
            if fp in visited:
                continue
            visited.add(fp)

            # Rate limiting — wait between requests
            elapsed_since_last = time.time() - last_request_time
            if elapsed_since_last < config.delay:
                wait = config.delay - elapsed_since_last
                await asyncio.sleep(wait)

            # Visit the page
            if on_page:
                on_page(url, stats)

            page_exchanges.clear()
            page_pending.clear()

            try:
                await page.goto(url, wait_until="domcontentloaded",
                                timeout=config.page_timeout)
                last_request_time = time.time()
                stats.pages_visited += 1

                # Update pattern counts
                pattern = _path_pattern(url)
                pattern_counts[pattern] += 1

                # Wait for async requests
                await asyncio.sleep(config.wait_after_load)

                # Scroll to trigger lazy content
                if config.scroll:
                    await _scroll_page(page, max_scrolls=config.max_scrolls,
                                       pause=config.scroll_pause)

                # Extract links from the page
                try:
                    found_links = await page.evaluate("""
                        () => {
                            const links = Array.from(document.querySelectorAll('a[href]'));
                            return links
                                .map(a => a.href)
                                .filter(href => href.startsWith('http'))
                                .filter((v, i, a) => a.indexOf(v) === i);
                        }
                    """)
                    for link in found_links:
                        enqueue(link, depth + 1)
                except Exception:
                    pass

            except Exception as e:
                stats.pages_failed += 1
                last_request_time = time.time()

        await browser.close()

    stats.pages_queued = len(queue)
    return exchanges, stats
