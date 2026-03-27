"""Network capture engine using Playwright to intercept browser requests."""

from __future__ import annotations

import asyncio
import time
from typing import Callable

from playwright.async_api import async_playwright, Page, BrowserContext, Request, Response

from api_maker.models import CapturedExchange, CapturedRequest, CapturedResponse


# Resource types to ignore (not API calls)
IGNORED_RESOURCE_TYPES = {
    "stylesheet",
    "image",
    "media",
    "font",
    "manifest",
    "other",
}

# File extensions to ignore
IGNORED_EXTENSIONS = {
    ".css", ".js", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico",
    ".woff", ".woff2", ".ttf", ".eot", ".map", ".webp", ".avif",
    ".mp4", ".webm", ".ogg", ".mp3", ".wav",
}

# Max response body size to capture (5MB)
MAX_BODY_SIZE = 5 * 1024 * 1024


def _should_capture(url: str, resource_type: str) -> bool:
    """Determine if a request should be captured."""
    if resource_type in IGNORED_RESOURCE_TYPES:
        return False
    lower_url = url.lower()
    for ext in IGNORED_EXTENSIONS:
        if ext in lower_url.split("?")[0]:
            return False
    # Ignore data URIs and browser internals
    if lower_url.startswith("data:") or lower_url.startswith("chrome"):
        return False
    return True


async def capture_requests(
    target_url: str,
    *,
    headless: bool = True,
    wait_time: int = 5,
    scroll: bool = True,
    scroll_pause: float = 1.0,
    max_scrolls: int = 10,
    click_around: bool = False,
    interaction_callback: Callable[[Page], None] | None = None,
    extra_urls: list[str] | None = None,
    browser_type: str = "chromium",
    on_exchange: Callable[[CapturedExchange], None] | None = None,
) -> list[CapturedExchange]:
    """
    Launch a browser, navigate to the target URL, and capture all network exchanges.

    Args:
        target_url: The URL to visit.
        headless: Run browser in headless mode.
        wait_time: Seconds to wait after page load for async requests.
        scroll: Whether to scroll down the page to trigger lazy-loaded content.
        scroll_pause: Seconds to wait between scrolls.
        max_scrolls: Maximum number of scroll actions.
        click_around: Whether to click navigable links on the page.
        interaction_callback: Optional async callback for custom page interaction.
        extra_urls: Additional URLs on the same site to visit.
        browser_type: "chromium", "firefox", or "webkit".
        on_exchange: Optional callback called for each captured exchange.

    Returns:
        List of captured request-response exchanges.
    """
    exchanges: list[CapturedExchange] = []
    pending_requests: dict[str, CapturedRequest] = {}

    async with async_playwright() as pw:
        launcher = getattr(pw, browser_type)
        browser = await launcher.launch(headless=headless)
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1920, "height": 1080},
        )

        page = await context.new_page()

        # Set up request interception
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
            # Key by URL + method to handle concurrent requests
            key = f"{request.method}:{request.url}"
            pending_requests[key] = captured

        async def handle_response(response: Response):
            key = f"{response.request.method}:{response.request.url}"
            captured_req = pending_requests.pop(key, None)
            if captured_req is None:
                return

            # Try to capture response body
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
            exchanges.append(exchange)

            if on_exchange:
                on_exchange(exchange)

        page.on("request", handle_request)
        page.on("response", handle_response)

        # Navigate to target
        print(f"[*] Navigating to {target_url}...")
        try:
            await page.goto(target_url, wait_until="networkidle", timeout=30000)
        except Exception:
            # Fallback — some sites never reach networkidle
            await page.goto(target_url, wait_until="domcontentloaded", timeout=30000)

        # Wait for additional async requests
        print(f"[*] Waiting {wait_time}s for async requests...")
        await asyncio.sleep(wait_time)

        # Scroll to trigger lazy-loaded content
        if scroll:
            await _scroll_page(page, max_scrolls=max_scrolls, pause=scroll_pause)

        # Click around to discover more endpoints
        if click_around:
            await _click_navigation_links(page)

        # Visit additional URLs
        if extra_urls:
            for url in extra_urls:
                print(f"[*] Navigating to {url}...")
                try:
                    await page.goto(url, wait_until="networkidle", timeout=30000)
                except Exception:
                    try:
                        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                    except Exception as e:
                        print(f"[!] Failed to navigate to {url}: {e}")
                        continue
                await asyncio.sleep(wait_time)
                if scroll:
                    await _scroll_page(page, max_scrolls=max_scrolls // 2, pause=scroll_pause)

        # Custom interaction
        if interaction_callback:
            await interaction_callback(page)
            await asyncio.sleep(wait_time)

        await browser.close()

    print(f"[*] Captured {len(exchanges)} total network exchanges.")
    return exchanges


async def interactive_capture(
    target_url: str,
    *,
    browser_type: str = "chromium",
    on_exchange: Callable[[CapturedExchange], None] | None = None,
) -> list[CapturedExchange]:
    """
    Launch a visible browser for manual interaction.
    The user browses the site manually, and we capture everything.
    Press Ctrl+C in the terminal to stop capturing.
    """
    exchanges: list[CapturedExchange] = []
    pending_requests: dict[str, CapturedRequest] = {}

    async with async_playwright() as pw:
        launcher = getattr(pw, browser_type)
        browser = await launcher.launch(headless=False)
        context = await browser.new_context(
            viewport={"width": 1920, "height": 1080},
        )
        page = await context.new_page()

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
            pending_requests[f"{request.method}:{request.url}"] = captured

        async def handle_response(response: Response):
            key = f"{response.request.method}:{response.request.url}"
            captured_req = pending_requests.pop(key, None)
            if captured_req is None:
                return
            body = None
            content_type = response.headers.get("content-type", "")
            try:
                if "json" in content_type or "text" in content_type:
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
            exchanges.append(exchange)
            if on_exchange:
                on_exchange(exchange)

        page.on("request", handle_request)
        page.on("response", handle_response)

        await page.goto(target_url, wait_until="domcontentloaded", timeout=30000)

        print(f"\n[*] Browser is open at {target_url}")
        print("[*] Browse the site to capture API calls.")
        print("[*] Press Ctrl+C when done.\n")

        try:
            while True:
                await asyncio.sleep(1)
                # Check if browser is still open
                if not browser.is_connected():
                    break
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass

        try:
            await browser.close()
        except Exception:
            pass

    print(f"\n[*] Captured {len(exchanges)} total network exchanges.")
    return exchanges


async def _scroll_page(page: Page, max_scrolls: int = 10, pause: float = 1.0):
    """Scroll the page to trigger lazy-loaded content."""
    print("[*] Scrolling page...")
    previous_height = 0
    for i in range(max_scrolls):
        current_height = await page.evaluate("document.body.scrollHeight")
        if current_height == previous_height:
            break
        previous_height = current_height
        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await asyncio.sleep(pause)


async def _click_navigation_links(page: Page):
    """Click internal navigation links to discover more API endpoints."""
    print("[*] Clicking navigation links...")
    try:
        links = await page.evaluate("""
            () => {
                const origin = window.location.origin;
                const links = Array.from(document.querySelectorAll('a[href]'));
                return links
                    .map(a => a.href)
                    .filter(href => href.startsWith(origin))
                    .filter(href => !href.includes('#'))
                    .slice(0, 15);
            }
        """)

        visited = set()
        for link in links:
            if link in visited:
                continue
            visited.add(link)
            try:
                await page.goto(link, wait_until="networkidle", timeout=15000)
                await asyncio.sleep(1)
            except Exception:
                continue
    except Exception as e:
        print(f"[!] Error clicking links: {e}")


def _parse_query_params(url: str) -> dict[str, list[str]]:
    """Parse query parameters from a URL."""
    from urllib.parse import urlparse, parse_qs
    parsed = urlparse(url)
    return parse_qs(parsed.query)
