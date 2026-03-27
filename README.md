# API Maker

Reverse engineer API calls from any website. Discover undocumented API endpoints by capturing and analyzing real network traffic.

## How It Works

1. **Capture** — Launches a real browser (via Playwright) and navigates to a target website, capturing all network requests
2. **Analyze** — Filters API calls from static resources, groups requests by endpoint pattern, detects dynamic path segments (IDs, UUIDs), and infers parameter types
3. **Report** — Generates documentation in multiple formats: OpenAPI 3.0 spec, Markdown docs, and/or JSON

## Installation

```bash
# Install dependencies
pip install -e .

# Install browser engines (one-time)
playwright install chromium
```

## Quick Start

```bash
# Quick scan — prints endpoints to terminal
api-maker quick https://edhrec.com

# Full scan — generates report files
api-maker scan https://edhrec.com

# Scan with extra pages to discover more endpoints
api-maker scan https://edhrec.com \
  --extra-url https://edhrec.com/commanders \
  --extra-url https://edhrec.com/sets \
  --click-around

# Interactive mode — browse manually while capturing
api-maker interactive https://edhrec.com
```

## Commands

### `scan`

Automated scan of a website. Navigates to the URL, scrolls, and optionally clicks around.

```bash
api-maker scan <URL> [OPTIONS]

Options:
  -o, --output TEXT          Output file path (without extension)  [default: api_report]
  -f, --format [all|json|openapi|markdown]  Output format  [default: all]
  --headless/--no-headless   Run browser in headless mode  [default: headless]
  --wait INTEGER             Seconds to wait for async requests  [default: 5]
  --scroll/--no-scroll       Scroll page for lazy content  [default: scroll]
  --max-scrolls INTEGER      Maximum scroll actions  [default: 10]
  --click-around             Click internal links to find more endpoints
  --include-third-party      Include third-party API calls
  --include-all              Include non-API requests
  --extra-url TEXT           Additional URLs to visit (repeatable)
  --browser [chromium|firefox|webkit]  Browser engine  [default: chromium]
```

### `interactive`

Opens a visible browser for manual browsing. All API calls are captured in the background.

```bash
api-maker interactive <URL> [OPTIONS]
```

### `quick`

Fast scan that prints results to stdout without saving files.

```bash
api-maker quick <URL>
```

### `show`

View or convert existing report files.

```bash
api-maker show api_report.json
api-maker show api_report.json -f markdown -o docs.md
```

## Output Formats

### JSON (`api_report.json`)
Raw discovered API data — endpoints, parameters, example requests/responses.

### OpenAPI (`api_report.openapi.json`)
Standard OpenAPI 3.0 specification. Import into Swagger UI, Postman, or any OpenAPI-compatible tool.

### Markdown (`api_report.md`)
Human-readable documentation with endpoint details, parameter tables, and example payloads.

## Examples

### Discovering EDHRec's API

```bash
# Scan the main page and a few subpages
api-maker scan https://edhrec.com \
  --extra-url https://edhrec.com/commanders \
  --extra-url https://edhrec.com/cards/sol-ring \
  --extra-url https://edhrec.com/sets \
  -o edhrec_api \
  --click-around

# Or browse manually for more control
api-maker interactive https://edhrec.com -o edhrec_api
```

### Discovering Any Site's API

```bash
# Twitter/X
api-maker scan https://x.com --wait 10 --include-third-party

# Reddit  
api-maker scan https://old.reddit.com/r/programming \
  --extra-url https://old.reddit.com/r/programming/comments \
  -o reddit_api
```

## Architecture

```
api_maker/
├── models.py      # Data models (CapturedExchange, DiscoveredEndpoint, etc.)
├── capture.py     # Playwright-based network capture engine
├── analyzer.py    # Traffic analysis, endpoint grouping, pattern detection
├── reporter.py    # Report generation (OpenAPI, Markdown, JSON)
└── cli.py         # Click-based CLI interface
```

## How API Detection Works

The tool uses several heuristics to distinguish API calls from regular page resources:

- **Content-Type matching** — JSON responses are flagged as API calls
- **URL pattern matching** — Paths containing `/api/`, `/v1/`, `/graphql/`, etc.
- **Request body analysis** — Requests with JSON bodies are likely API calls
- **Resource type filtering** — Images, fonts, stylesheets, scripts are excluded

Dynamic path segments are detected and normalized:
- `/api/cards/12345` → `/api/cards/{integer_id}`  
- `/api/users/550e8400-e29b-41d4-a716-446655440000/posts` → `/api/users/{uuid}/posts`
