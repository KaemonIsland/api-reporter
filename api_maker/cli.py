"""CLI interface for API Maker."""

from __future__ import annotations

import asyncio
import json
import sys

import click
from rich.console import Console
from rich.live import Live
from rich.table import Table
from rich.panel import Panel
from rich.text import Text

from api_maker.capture import capture_requests, interactive_capture
from api_maker.crawler import crawl_and_capture, CrawlConfig, CrawlStats
from api_maker.analyzer import analyze_exchanges
from api_maker.reporter import save_report, to_markdown, to_openapi, to_json
from api_maker.viewer import serve_viewer, export_html

console = Console()


@click.group()
@click.version_option(version="0.1.0")
def cli():
    """API Maker - Reverse engineer API calls from websites.

    Discover undocumented API endpoints by capturing and analyzing
    network traffic from any website.
    """
    pass


@cli.command()
@click.argument("url")
@click.option("-o", "--output", default="api_report", help="Output file path (without extension).")
@click.option("-f", "--format", "fmt", type=click.Choice(["all", "json", "openapi", "markdown"]), default="all", help="Output format.")
@click.option("--headless/--no-headless", default=True, help="Run browser in headless mode.")
@click.option("--wait", default=5, type=int, help="Seconds to wait for async requests after page load.")
@click.option("--scroll/--no-scroll", default=True, help="Scroll the page to trigger lazy-loaded content.")
@click.option("--max-scrolls", default=10, type=int, help="Maximum number of scroll actions.")
@click.option("--click-around/--no-click-around", default=False, help="Click internal links to discover more endpoints.")
@click.option("--include-third-party/--first-party-only", default=False, help="Include third-party API calls.")
@click.option("--include-all/--api-only", default=False, help="Include non-API requests in analysis.")
@click.option("--extra-url", multiple=True, help="Additional URLs on the site to visit (can be repeated).")
@click.option("--browser", type=click.Choice(["chromium", "firefox", "webkit"]), default="chromium", help="Browser engine to use.")
def scan(url, output, fmt, headless, wait, scroll, max_scrolls, click_around,
         include_third_party, include_all, extra_url, browser):
    """Scan a website to discover API endpoints.

    Launches a browser, navigates to the URL, captures network traffic,
    and generates API documentation.

    Example:
        api-maker scan https://edhrec.com
        api-maker scan https://edhrec.com/commanders --click-around
        api-maker scan https://edhrec.com -o edhrec_api -f markdown
    """
    console.print(Panel.fit(
        f"[bold cyan]API Maker[/] - Scanning [bold]{url}[/]",
        border_style="cyan",
    ))

    # Capture
    with console.status("[bold green]Launching browser and capturing requests..."):
        exchanges = asyncio.run(capture_requests(
            url,
            headless=headless,
            wait_time=wait,
            scroll=scroll,
            max_scrolls=max_scrolls,
            click_around=click_around,
            extra_urls=list(extra_url) if extra_url else None,
            browser_type=browser,
        ))

    console.print(f"[green]✓[/] Captured [bold]{len(exchanges)}[/] network exchanges")

    # Analyze
    with console.status("[bold green]Analyzing captured traffic..."):
        api = analyze_exchanges(
            exchanges,
            url,
            include_non_api=include_all,
            first_party_only=not include_third_party,
        )

    console.print(f"[green]✓[/] Identified [bold]{api.api_requests_identified}[/] API requests")
    console.print(f"[green]✓[/] Discovered [bold]{len(api.endpoints)}[/] unique endpoints")

    # Display summary table
    if api.endpoints:
        _print_endpoints_table(api)

    # Save reports
    saved = save_report(api, output, fmt)
    console.print()
    for path in saved:
        console.print(f"[green]✓[/] Saved: [bold]{path}[/]")

    # Also export HTML viewer
    html_path = export_html(to_json(api), f"{output}.html")
    console.print(f"[green]✓[/] Saved: [bold]{html_path}[/]")

    console.print(Panel.fit(
        f"[bold green]Done![/] Found {len(api.endpoints)} endpoints.\n"
        f"[dim]Run [bold]api-maker view {output}.json[/bold] to open the interactive viewer.[/]",
        border_style="green",
    ))


@cli.command()
@click.argument("url")
@click.option("-o", "--output", default="api_report", help="Output file path (without extension).")
@click.option("-f", "--format", "fmt", type=click.Choice(["all", "json", "openapi", "markdown"]), default="all", help="Output format.")
@click.option("--include-third-party/--first-party-only", default=False, help="Include third-party API calls.")
@click.option("--browser", type=click.Choice(["chromium", "firefox", "webkit"]), default="chromium", help="Browser engine to use.")
def interactive(url, output, fmt, include_third_party, browser):
    """Interactively browse a website while capturing API calls.

    Opens a visible browser window for you to browse manually.
    All API calls are captured in the background.
    Close the browser or press Ctrl+C to stop and generate the report.

    Example:
        api-maker interactive https://edhrec.com
    """
    console.print(Panel.fit(
        f"[bold cyan]API Maker[/] - Interactive mode for [bold]{url}[/]",
        border_style="cyan",
    ))
    console.print("[yellow]A browser will open. Browse the site to capture API calls.[/]")
    console.print("[yellow]Close the browser or press Ctrl+C to stop.[/]")
    console.print()

    api_count = {"count": 0}

    def on_exchange(ex):
        if ex.is_api_call:
            api_count["count"] += 1
            console.print(
                f"  [dim]{ex.request.method:6s}[/] [cyan]{ex.request.path}[/] "
                f"[dim]→ {ex.response.status}[/]"
            )

    exchanges = asyncio.run(interactive_capture(
        url,
        browser_type=browser,
        on_exchange=on_exchange,
    ))

    # Analyze
    api = analyze_exchanges(
        exchanges,
        url,
        first_party_only=not include_third_party,
    )

    console.print(f"\n[green]✓[/] Discovered [bold]{len(api.endpoints)}[/] unique endpoints")

    if api.endpoints:
        _print_endpoints_table(api)

    saved = save_report(api, output, fmt)
    console.print()
    for path in saved:
        console.print(f"[green]✓[/] Saved: [bold]{path}[/]")


@cli.command()
@click.argument("report_file", type=click.Path(exists=True))
@click.option("-f", "--format", "fmt", type=click.Choice(["json", "openapi", "markdown"]), default=None, help="Convert to another format.")
@click.option("-o", "--output", default=None, help="Output file path.")
def show(report_file, fmt, output):
    """Display or convert an existing API report.

    Example:
        api-maker show api_report.json
        api-maker show api_report.json -f markdown -o docs.md
    """
    with open(report_file) as f:
        data = json.load(f)

    # Reconstruct the DiscoveredAPI from JSON
    from api_maker.models import DiscoveredAPI, DiscoveredEndpoint, QueryParameter, BodyField

    endpoints = []
    for ep_data in data.get("endpoints", []):
        qps = [
            QueryParameter(
                name=qp["name"],
                example_values=qp.get("example_values", []),
                required=qp.get("required", False),
                inferred_type=qp.get("type", "string"),
            )
            for qp in ep_data.get("query_params", [])
        ]

        endpoints.append(DiscoveredEndpoint(
            method=ep_data["method"],
            path_pattern=ep_data["path_pattern"],
            base_url=ep_data["base_url"],
            query_params=qps,
            example_paths=ep_data.get("example_paths", []),
            response_status_codes=ep_data.get("response_status_codes", []),
            call_count=ep_data.get("call_count", 0),
            example_response=ep_data.get("example_response"),
            example_request_body=ep_data.get("example_request_body"),
        ))

    api = DiscoveredAPI(
        target_url=data["target_url"],
        base_urls=data.get("base_urls", []),
        endpoints=endpoints,
        total_requests_captured=data.get("total_requests_captured", 0),
        api_requests_identified=data.get("api_requests_identified", 0),
    )

    if fmt and output:
        saved = save_report(api, output, fmt)
        for path in saved:
            console.print(f"[green]✓[/] Saved: [bold]{path}[/]")
    elif fmt == "markdown":
        console.print(to_markdown(api))
    elif fmt == "openapi":
        console.print_json(json.dumps(to_openapi(api), indent=2))
    else:
        _print_endpoints_table(api)


@cli.command()
@click.argument("url")
@click.option("--extra-url", multiple=True, help="Additional URLs to visit.")
@click.option("--wait", default=3, type=int, help="Wait time per page.")
@click.option("--browser", type=click.Choice(["chromium", "firefox", "webkit"]), default="chromium")
def quick(url, extra_url, wait, browser):
    """Quick scan — prints discovered endpoints to stdout.

    A fast, no-file-output scan that just shows what it finds.

    Example:
        api-maker quick https://edhrec.com
    """
    exchanges = asyncio.run(capture_requests(
        url,
        headless=True,
        wait_time=wait,
        scroll=True,
        max_scrolls=5,
        extra_urls=list(extra_url) if extra_url else None,
        browser_type=browser,
    ))

    api = analyze_exchanges(exchanges, url)

    if not api.endpoints:
        console.print("[yellow]No API endpoints discovered.[/]")
        return

    _print_endpoints_table(api)


@cli.command()
@click.argument("report_file", type=click.Path(exists=True))
@click.option("-p", "--port", default=8877, type=int, help="Port for the local server.")
@click.option("--no-open", is_flag=True, help="Don't open browser automatically.")
def view(report_file, port, no_open):
    """Open an interactive API viewer in your browser.

    Launches a local web server with a visual UI showing all discovered
    endpoints, their parameters, request/response schemas, and examples.

    Example:
        api-maker view api_report.json
        api-maker view api_report.json -p 9000
    """
    with open(report_file) as f:
        data = json.load(f)

    console.print(Panel.fit(
        f"[bold cyan]API Maker[/] — Viewer for [bold]{data.get('target_url', report_file)}[/]",
        border_style="cyan",
    ))
    console.print(f"[green]✓[/] Loaded {len(data.get('endpoints', []))} endpoints from [bold]{report_file}[/]")
    console.print(f"[green]✓[/] Starting viewer at [bold]http://127.0.0.1:{port}[/]")
    console.print("[dim]Press Ctrl+C to stop.[/]")

    serve_viewer(data, port=port, open_browser=not no_open)


@cli.command(name="export-html")
@click.argument("report_file", type=click.Path(exists=True))
@click.option("-o", "--output", default=None, help="Output HTML file path.")
def export_html_cmd(report_file, output):
    """Export a standalone HTML viewer file.

    Creates a single self-contained HTML file you can open in any browser
    or share with others — no server needed.

    Example:
        api-maker export-html api_report.json
        api-maker export-html api_report.json -o my_api_docs.html
    """
    import os

    with open(report_file) as f:
        data = json.load(f)

    if output is None:
        base, _ = os.path.splitext(report_file)
        output = f"{base}.html"

    path = export_html(data, output)
    console.print(f"[green]✓[/] Exported viewer to [bold]{path}[/]")
    console.print(f"[dim]Open in your browser: file://{os.path.abspath(path)}[/]")


@cli.command()
@click.argument("url")
@click.option("-o", "--output", default="api_report", help="Output file path (without extension).")
@click.option("-f", "--format", "fmt", type=click.Choice(["all", "json", "openapi", "markdown"]), default="all", help="Output format.")
@click.option("--max-pages", default=50, type=int, help="Maximum number of pages to crawl.")
@click.option("--max-depth", default=4, type=int, help="Maximum link-following depth.")
@click.option("--delay", default=1.5, type=float, help="Seconds to wait between page loads (politeness).")
@click.option("--headless/--no-headless", default=True, help="Run browser in headless mode.")
@click.option("--wait", default=2, type=float, help="Seconds to wait for async requests after page load.")
@click.option("--scroll/--no-scroll", default=True, help="Scroll pages to trigger lazy content.")
@click.option("--include-third-party/--first-party-only", default=False, help="Include third-party API calls.")
@click.option("--include-all/--api-only", default=False, help="Include non-API requests in analysis.")
@click.option("--no-robots", is_flag=True, help="Ignore robots.txt (not recommended).")
@click.option("--include-subdomains/--same-host", default=True, help="Follow links to subdomains.")
@click.option("--url-pattern", default=None, help="Regex: only crawl URLs matching this pattern.")
@click.option("--exclude-pattern", default=None, help="Regex: skip URLs matching this pattern.")
@click.option("--browser", type=click.Choice(["chromium", "firefox", "webkit"]), default="chromium", help="Browser engine to use.")
def crawl(url, output, fmt, max_pages, max_depth, delay, headless, wait, scroll,
          include_third_party, include_all, no_robots, include_subdomains,
          url_pattern, exclude_pattern, browser):
    """Crawl a website to discover all API endpoints.

    Follows links within the site, capturing network traffic on each page.
    Respects robots.txt and rate limits to avoid overloading the server.

    Example:
        api-maker crawl https://edhrec.com
        api-maker crawl https://edhrec.com --max-pages 100 --delay 2
        api-maker crawl https://edhrec.com --exclude-pattern "/articles/"
    """
    console.print(Panel.fit(
        f"[bold cyan]API Maker[/] — Crawling [bold]{url}[/]\n"
        f"[dim]Max {max_pages} pages · {delay}s delay · Depth {max_depth}[/]",
        border_style="cyan",
    ))

    config = CrawlConfig(
        max_pages=max_pages,
        max_depth=max_depth,
        delay=delay,
        headless=headless,
        wait_after_load=wait,
        scroll=scroll,
        respect_robots=not no_robots,
        include_subdomains=include_subdomains,
        url_pattern=url_pattern,
        exclude_pattern=exclude_pattern,
        browser_type=browser,
    )

    api_count = {"count": 0}

    def on_exchange(ex):
        if ex.is_api_call:
            api_count["count"] += 1

    def on_page(page_url, stats: CrawlStats):
        truncated = page_url if len(page_url) <= 80 else page_url[:77] + "..."
        console.print(
            f"  [dim][{stats.pages_visited + 1}/{max_pages}][/] "
            f"[cyan]{truncated}[/] "
            f"[dim]({stats.api_exchanges_captured} API calls so far)[/]"
        )

    exchanges, stats = asyncio.run(crawl_and_capture(
        url, config=config,
        on_exchange=on_exchange,
        on_page=on_page,
    ))

    console.print()
    console.print(f"[green]✓[/] Crawled [bold]{stats.pages_visited}[/] pages in {stats.elapsed:.1f}s ({stats.pages_per_minute:.1f} pages/min)")
    console.print(f"[green]✓[/] Captured [bold]{stats.exchanges_captured}[/] network exchanges ({stats.api_exchanges_captured} API calls)")
    if stats.pages_skipped_robots:
        console.print(f"[yellow]![/] Skipped {stats.pages_skipped_robots} URLs blocked by robots.txt")
    if stats.pages_failed:
        console.print(f"[yellow]![/] {stats.pages_failed} pages failed to load")

    # Analyze
    with console.status("[bold green]Analyzing captured traffic..."):
        api = analyze_exchanges(
            exchanges,
            url,
            include_non_api=include_all,
            first_party_only=not include_third_party,
        )

    console.print(f"[green]✓[/] Discovered [bold]{len(api.endpoints)}[/] unique endpoints")

    if api.endpoints:
        _print_endpoints_table(api)

    # Save reports
    saved = save_report(api, output, fmt)
    console.print()
    for path in saved:
        console.print(f"[green]✓[/] Saved: [bold]{path}[/]")

    # Also export HTML viewer
    html_path = export_html(to_json(api), f"{output}.html")
    console.print(f"[green]✓[/] Saved: [bold]{html_path}[/]")

    console.print(Panel.fit(
        f"[bold green]Done![/] Found {len(api.endpoints)} endpoints across {stats.pages_visited} pages.\n"
        f"[dim]Run [bold]api-maker view {output}.json[/bold] to open the interactive viewer.[/]",
        border_style="green",
    ))


def _print_endpoints_table(api):
    """Print a rich table of discovered endpoints."""
    table = Table(title="Discovered API Endpoints", show_lines=True)
    table.add_column("#", style="dim", width=4)
    table.add_column("Method", style="bold cyan", width=8)
    table.add_column("Path", style="bold")
    table.add_column("Params", style="green")
    table.add_column("Status", style="yellow")
    table.add_column("Calls", style="dim", justify="right")

    for i, ep in enumerate(api.endpoints, 1):
        params = ", ".join(p.name for p in ep.query_params) or "-"
        statuses = ", ".join(str(s) for s in ep.response_status_codes) or "-"
        table.add_row(
            str(i),
            ep.method,
            ep.path_pattern,
            params,
            statuses,
            str(ep.call_count),
        )

    console.print()
    console.print(table)
    console.print()


def main():
    cli()


if __name__ == "__main__":
    main()
