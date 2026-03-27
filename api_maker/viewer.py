"""Web-based API viewer — serves an interactive UI for discovered API reports."""

from __future__ import annotations

import html
import json
import os
from http.server import HTTPServer, SimpleHTTPRequestHandler
from typing import Any

_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>API Maker — {{TARGET_URL}}</title>
<style>
  :root {
    --bg: #0d1117; --surface: #161b22; --border: #30363d;
    --text: #e6edf3; --text-muted: #8b949e; --accent: #58a6ff;
    --green: #3fb950; --orange: #d29922; --red: #f85149;
    --purple: #bc8cff; --cyan: #39d2c0;
    --method-get: #3fb950; --method-post: #58a6ff;
    --method-put: #d29922; --method-patch: #d29922;
    --method-delete: #f85149; --method-head: #bc8cff;
    --method-options: #8b949e;
  }
  *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif;
         background: var(--bg); color: var(--text); line-height: 1.6; }
  a { color: var(--accent); text-decoration: none; }
  a:hover { text-decoration: underline; }

  /* Layout */
  .app { display: flex; min-height: 100vh; }
  .sidebar { width: 320px; min-width: 320px; background: var(--surface);
             border-right: 1px solid var(--border); overflow-y: auto;
             position: sticky; top: 0; height: 100vh; }
  .main { flex: 1; padding: 32px 48px; max-width: 960px; overflow-y: auto; }

  /* Sidebar */
  .sidebar-header { padding: 24px 20px 16px; border-bottom: 1px solid var(--border); }
  .sidebar-header h1 { font-size: 18px; font-weight: 600; display: flex; align-items: center; gap: 8px; }
  .sidebar-header h1 .icon { font-size: 22px; }
  .sidebar-header .target { font-size: 13px; color: var(--text-muted);
                            word-break: break-all; margin-top: 4px; }
  .stats { display: flex; gap: 12px; padding: 12px 20px; border-bottom: 1px solid var(--border);
           font-size: 12px; color: var(--text-muted); }
  .stats .stat-val { font-weight: 600; color: var(--text); font-size: 14px; display: block; }
  .sidebar-search { padding: 12px 20px; border-bottom: 1px solid var(--border); }
  .sidebar-search input { width: 100%; padding: 8px 12px; border-radius: 6px;
           border: 1px solid var(--border); background: var(--bg); color: var(--text);
           font-size: 14px; outline: none; }
  .sidebar-search input:focus { border-color: var(--accent); }
  .endpoint-list { list-style: none; }
  .endpoint-list li { border-bottom: 1px solid var(--border); }
  .endpoint-list li a { display: flex; align-items: center; gap: 10px;
           padding: 12px 20px; font-size: 14px; transition: background .15s; }
  .endpoint-list li a:hover, .endpoint-list li a.active {
           background: rgba(88,166,255,.08); text-decoration: none; }
  .method-badge { font-size: 11px; font-weight: 700; padding: 2px 8px;
           border-radius: 4px; text-transform: uppercase; min-width: 56px;
           text-align: center; letter-spacing: .5px; }
  .method-GET .method-badge    { background: rgba(63,185,80,.15); color: var(--method-get); }
  .method-POST .method-badge   { background: rgba(88,166,255,.15); color: var(--method-post); }
  .method-PUT .method-badge    { background: rgba(210,153,34,.15); color: var(--method-put); }
  .method-PATCH .method-badge  { background: rgba(210,153,34,.15); color: var(--method-patch); }
  .method-DELETE .method-badge { background: rgba(248,81,73,.15); color: var(--method-delete); }
  .ep-path { color: var(--text); font-family: 'SF Mono', SFMono-Regular, Consolas, monospace;
             font-size: 13px; word-break: break-all; }

  /* Main content */
  .welcome { text-align: center; padding: 80px 20px; color: var(--text-muted); }
  .welcome h2 { font-size: 24px; margin-bottom: 8px; color: var(--text); }
  .endpoint-detail { display: none; }
  .endpoint-detail.active { display: block; }
  .ep-header { margin-bottom: 32px; }
  .ep-header .top-line { display: flex; align-items: center; gap: 12px; margin-bottom: 8px; }
  .ep-header .method-badge-lg { font-size: 14px; font-weight: 700; padding: 6px 14px;
           border-radius: 6px; text-transform: uppercase; }
  .method-GET .method-badge-lg    { background: rgba(63,185,80,.15); color: var(--method-get); }
  .method-POST .method-badge-lg   { background: rgba(88,166,255,.15); color: var(--method-post); }
  .method-PUT .method-badge-lg    { background: rgba(210,153,34,.15); color: var(--method-put); }
  .method-PATCH .method-badge-lg  { background: rgba(210,153,34,.15); color: var(--method-patch); }
  .method-DELETE .method-badge-lg { background: rgba(248,81,73,.15); color: var(--method-delete); }
  .ep-header .path-lg { font-family: 'SF Mono', SFMono-Regular, Consolas, monospace;
          font-size: 20px; font-weight: 600; }
  .ep-header .full-url { font-size: 14px; color: var(--text-muted);
          font-family: monospace; margin-top: 6px; }
  .ep-meta { display: flex; gap: 24px; margin-top: 12px; font-size: 13px; color: var(--text-muted); }
  .ep-meta strong { color: var(--text); }

  /* Sections */
  .section { margin-bottom: 32px; }
  .section-title { font-size: 16px; font-weight: 600; margin-bottom: 12px;
           padding-bottom: 8px; border-bottom: 1px solid var(--border);
           display: flex; align-items: center; gap: 8px; }
  .section-title .sec-icon { font-size: 18px; }

  /* Tables */
  .param-table { width: 100%; border-collapse: collapse; font-size: 14px; }
  .param-table th { text-align: left; padding: 8px 12px; background: var(--surface);
           border: 1px solid var(--border); font-weight: 600; font-size: 12px;
           text-transform: uppercase; letter-spacing: .5px; color: var(--text-muted); }
  .param-table td { padding: 8px 12px; border: 1px solid var(--border); vertical-align: top; }
  .param-table tr:hover td { background: rgba(88,166,255,.04); }
  .type-tag { font-size: 12px; font-weight: 500; padding: 2px 8px; border-radius: 4px;
           font-family: monospace; }
  .type-string  { background: rgba(63,185,80,.12); color: var(--green); }
  .type-integer { background: rgba(88,166,255,.12); color: var(--accent); }
  .type-number  { background: rgba(88,166,255,.12); color: var(--accent); }
  .type-boolean { background: rgba(188,140,255,.12); color: var(--purple); }
  .type-array   { background: rgba(210,153,34,.12); color: var(--orange); }
  .type-object  { background: rgba(57,210,192,.12); color: var(--cyan); }
  .example-val  { font-family: monospace; font-size: 13px; color: var(--text-muted);
           word-break: break-all; }
  .required-yes { color: var(--red); font-weight: 600; font-size: 12px; }
  .required-no  { color: var(--text-muted); font-size: 12px; }
  .nested-indicator { color: var(--text-muted); font-size: 12px; cursor: pointer;
           user-select: none; }
  .nested-indicator:hover { color: var(--accent); }
  .nested-fields { margin-left: 24px; border-left: 2px solid var(--border); padding-left: 0;
           margin-top: 4px; margin-bottom: 4px; }

  /* Code blocks */
  .code-block { position: relative; margin: 0; }
  .code-block pre { background: var(--surface); border: 1px solid var(--border);
           border-radius: 8px; padding: 16px 20px; overflow-x: auto; font-size: 13px;
           line-height: 1.5; font-family: 'SF Mono', SFMono-Regular, Consolas, monospace; }
  .code-block .copy-btn { position: absolute; top: 8px; right: 8px; padding: 4px 10px;
           font-size: 12px; border-radius: 4px; border: 1px solid var(--border);
           background: var(--bg); color: var(--text-muted); cursor: pointer;
           transition: all .15s; }
  .code-block .copy-btn:hover { color: var(--text); border-color: var(--text-muted); }
  .code-block .copy-btn.copied { color: var(--green); border-color: var(--green); }

  /* Example paths */
  .example-paths { list-style: none; }
  .example-paths li { font-family: monospace; font-size: 13px; padding: 4px 0;
           color: var(--text-muted); display: flex; align-items: center; gap: 8px; }
  .example-paths li::before { content: '→'; color: var(--border); }
  .example-paths .try-btn { font-size: 11px; padding: 2px 8px; border-radius: 4px;
           border: 1px solid var(--border); background: transparent; color: var(--accent);
           cursor: pointer; }
  .example-paths .try-btn:hover { background: rgba(88,166,255,.1); }

  /* Status codes */
  .status-badge { display: inline-block; font-size: 13px; font-weight: 600;
           padding: 2px 10px; border-radius: 4px; font-family: monospace; margin-right: 6px; }
  .status-2xx { background: rgba(63,185,80,.15); color: var(--green); }
  .status-3xx { background: rgba(210,153,34,.15); color: var(--orange); }
  .status-4xx { background: rgba(248,81,73,.15); color: var(--red); }
  .status-5xx { background: rgba(248,81,73,.25); color: var(--red); }

  /* Try it */
  .try-section { background: var(--surface); border: 1px solid var(--border);
           border-radius: 8px; padding: 20px; }
  .try-section .url-bar { display: flex; gap: 8px; margin-bottom: 12px; }
  .try-section .url-bar input { flex: 1; padding: 8px 12px; border-radius: 6px;
           border: 1px solid var(--border); background: var(--bg); color: var(--text);
           font-family: monospace; font-size: 13px; }
  .try-section .url-bar button { padding: 8px 20px; border-radius: 6px; border: none;
           background: var(--accent); color: #fff; font-weight: 600; cursor: pointer;
           font-size: 14px; }
  .try-section .url-bar button:hover { opacity: .9; }
  .try-response { margin-top: 12px; }
  .try-response .try-status { font-size: 13px; margin-bottom: 8px; }

  /* Scrollbar */
  ::-webkit-scrollbar { width: 8px; height: 8px; }
  ::-webkit-scrollbar-track { background: transparent; }
  ::-webkit-scrollbar-thumb { background: var(--border); border-radius: 4px; }
  ::-webkit-scrollbar-thumb:hover { background: var(--text-muted); }

  /* Syntax highlighting for JSON */
  .json-key { color: var(--accent); }
  .json-string { color: var(--green); }
  .json-number { color: var(--purple); }
  .json-bool { color: var(--orange); }
  .json-null { color: var(--text-muted); }

  @media (max-width: 900px) {
    .app { flex-direction: column; }
    .sidebar { width: 100%; min-width: 0; height: auto; position: static;
               max-height: 50vh; }
    .main { padding: 20px; }
  }
</style>
</head>
<body>
<div class="app">
  <nav class="sidebar">
    <div class="sidebar-header">
      <h1><span class="icon">⚡</span> API Maker</h1>
      <div class="target">{{TARGET_URL}}</div>
    </div>
    <div class="stats">
      <div><span class="stat-val">{{ENDPOINT_COUNT}}</span> endpoints</div>
      <div><span class="stat-val">{{API_REQUESTS}}</span> API calls</div>
      <div><span class="stat-val">{{TOTAL_REQUESTS}}</span> total</div>
    </div>
    <div class="sidebar-search">
      <input type="text" id="search" placeholder="Search endpoints..." autocomplete="off">
    </div>
    <ul class="endpoint-list" id="endpointList">
      {{SIDEBAR_ITEMS}}
    </ul>
  </nav>
  <main class="main" id="mainContent">
    <div class="welcome" id="welcomeScreen">
      <h2>Select an endpoint</h2>
      <p>Choose an endpoint from the sidebar to view its details,<br>
         parameters, request/response schema, and examples.</p>
    </div>
    {{ENDPOINT_DETAILS}}
  </main>
</div>

<script>
const API_DATA = {{API_JSON}};

// Navigation
document.querySelectorAll('.endpoint-list a').forEach(link => {
  link.addEventListener('click', e => {
    e.preventDefault();
    const id = link.getAttribute('data-ep');
    showEndpoint(id);
    history.replaceState(null, '', '#' + id);
  });
});

function showEndpoint(id) {
  document.getElementById('welcomeScreen').style.display = 'none';
  document.querySelectorAll('.endpoint-detail').forEach(d => d.classList.remove('active'));
  document.querySelectorAll('.endpoint-list a').forEach(a => a.classList.remove('active'));
  const detail = document.getElementById('ep-' + id);
  const link = document.querySelector('[data-ep="' + id + '"]');
  if (detail) detail.classList.add('active');
  if (link) link.classList.add('active');
}

// Deep link
if (location.hash) {
  const id = location.hash.slice(1);
  showEndpoint(id);
}

// Search
document.getElementById('search').addEventListener('input', e => {
  const q = e.target.value.toLowerCase();
  document.querySelectorAll('.endpoint-list li').forEach(li => {
    const text = li.textContent.toLowerCase();
    li.style.display = text.includes(q) ? '' : 'none';
  });
});

// Copy buttons
document.querySelectorAll('.copy-btn').forEach(btn => {
  btn.addEventListener('click', () => {
    const pre = btn.parentElement.querySelector('pre');
    navigator.clipboard.writeText(pre.textContent).then(() => {
      btn.textContent = 'Copied!';
      btn.classList.add('copied');
      setTimeout(() => { btn.textContent = 'Copy'; btn.classList.remove('copied'); }, 1500);
    });
  });
});

// Toggle nested fields
document.querySelectorAll('.nested-indicator').forEach(tog => {
  tog.addEventListener('click', () => {
    const target = tog.nextElementSibling;
    if (target && target.classList.contains('nested-fields')) {
      const visible = target.style.display !== 'none';
      target.style.display = visible ? 'none' : '';
      tog.textContent = visible ? '▶ show nested fields' : '▼ hide nested fields';
    }
  });
});

// Try-it functionality
document.querySelectorAll('.try-send-btn').forEach(btn => {
  btn.addEventListener('click', async () => {
    const section = btn.closest('.try-section');
    const urlInput = section.querySelector('.try-url');
    const respArea = section.querySelector('.try-response-body');
    const statusEl = section.querySelector('.try-status');
    const url = urlInput.value;
    if (!url) return;
    statusEl.textContent = 'Loading...';
    respArea.textContent = '';
    try {
      const resp = await fetch(url);
      statusEl.innerHTML = 'Status: <span class="status-badge status-' +
        (resp.status < 300 ? '2xx' : resp.status < 400 ? '3xx' : resp.status < 500 ? '4xx' : '5xx') +
        '">' + resp.status + '</span>';
      const text = await resp.text();
      try {
        const json = JSON.parse(text);
        respArea.innerHTML = syntaxHighlight(JSON.stringify(json, null, 2));
      } catch { respArea.textContent = text; }
    } catch (err) {
      statusEl.textContent = 'Error: ' + err.message;
      respArea.textContent = 'Request failed. This may be due to CORS restrictions.\n'
        + 'Try opening the URL directly in your browser.';
    }
  });
});

// Try buttons in example paths
document.querySelectorAll('.try-btn').forEach(btn => {
  btn.addEventListener('click', () => {
    const url = btn.getAttribute('data-url');
    const section = btn.closest('.endpoint-detail').querySelector('.try-url');
    if (section) section.value = url;
  });
});

function syntaxHighlight(json) {
  return json.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')
    .replace(/("(\\u[a-fA-F0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?)/g, function(match) {
      if (/:$/.test(match)) return '<span class="json-key">' + match + '</span>';
      return '<span class="json-string">' + match + '</span>';
    })
    .replace(/\b(-?\d+(\.\d+)?([eE][+-]?\d+)?)\b/g, '<span class="json-number">$1</span>')
    .replace(/\b(true|false)\b/g, '<span class="json-bool">$1</span>')
    .replace(/\bnull\b/g, '<span class="json-null">null</span>');
}
</script>
</body>
</html>"""


def render_html(api_data: dict) -> str:
    """Render the API viewer HTML from a JSON report dict."""
    target = html.escape(api_data.get("target_url", ""))
    endpoints = api_data.get("endpoints", [])
    base_urls = api_data.get("base_urls", [])

    # Sidebar items
    sidebar_items = []
    for i, ep in enumerate(endpoints):
        method = ep["method"]
        path = html.escape(ep["path_pattern"])
        sidebar_items.append(
            f'<li class="method-{method}">'
            f'<a href="#" data-ep="{i}">'
            f'<span class="method-badge">{method}</span>'
            f'<span class="ep-path">{path}</span>'
            f'</a></li>'
        )

    # Endpoint details
    detail_sections = []
    for i, ep in enumerate(endpoints):
        detail_sections.append(_render_endpoint_detail(i, ep, base_urls))

    page = _TEMPLATE
    page = page.replace("{{TARGET_URL}}", target)
    page = page.replace("{{ENDPOINT_COUNT}}", str(len(endpoints)))
    page = page.replace("{{API_REQUESTS}}", str(api_data.get("api_requests_identified", 0)))
    page = page.replace("{{TOTAL_REQUESTS}}", str(api_data.get("total_requests_captured", 0)))
    page = page.replace("{{SIDEBAR_ITEMS}}", "\n".join(sidebar_items))
    page = page.replace("{{ENDPOINT_DETAILS}}", "\n".join(detail_sections))
    page = page.replace("{{API_JSON}}", json.dumps(api_data))

    return page


def _render_endpoint_detail(idx: int, ep: dict, base_urls: list[str]) -> str:
    """Render a single endpoint detail panel."""
    method = ep["method"]
    path = html.escape(ep["path_pattern"])
    full_url = html.escape(ep.get("full_url", ""))
    call_count = ep.get("call_count", 0)
    statuses = ep.get("response_status_codes", [])

    parts = [f'<div class="endpoint-detail method-{method}" id="ep-{idx}">']

    # Header
    parts.append(f'''
    <div class="ep-header">
      <div class="top-line">
        <span class="method-badge-lg">{method}</span>
        <span class="path-lg">{path}</span>
      </div>
      <div class="full-url">{full_url}</div>
      <div class="ep-meta">
        <span>Called <strong>{call_count}</strong> time(s)</span>
        <span>Status: {_render_status_badges(statuses)}</span>
      </div>
    </div>''')

    # Example paths
    example_paths = ep.get("example_paths", [])
    if example_paths:
        base = ep.get("base_url", base_urls[0] if base_urls else "")
        parts.append('<div class="section">')
        parts.append('<div class="section-title"><span class="sec-icon">🔗</span> Example Paths</div>')
        parts.append('<ul class="example-paths">')
        for p in example_paths[:8]:
            full = html.escape(f"{base}{p}")
            parts.append(
                f'<li><code>{html.escape(p)}</code>'
                f' <button class="try-btn" data-url="{full}">Use</button></li>'
            )
        parts.append('</ul></div>')

    # Query parameters
    query_params = ep.get("query_params", [])
    if query_params:
        parts.append('<div class="section">')
        parts.append('<div class="section-title"><span class="sec-icon">❓</span> Query Parameters</div>')
        parts.append('<table class="param-table"><thead><tr>'
                     '<th>Name</th><th>Type</th><th>Required</th><th>Example</th>'
                     '</tr></thead><tbody>')
        for qp in query_params:
            typ = qp.get("type", "string")
            required = qp.get("required", False)
            examples = qp.get("example_values", [])
            example_str = html.escape(", ".join(str(v) for v in examples[:3]))
            parts.append(
                f'<tr><td><code>{html.escape(qp["name"])}</code></td>'
                f'<td><span class="type-tag type-{typ}">{typ}</span></td>'
                f'<td><span class="{"required-yes" if required else "required-no"}">'
                f'{"Yes" if required else "No"}</span></td>'
                f'<td class="example-val">{example_str}</td></tr>'
            )
        parts.append('</tbody></table></div>')

    # Request body
    request_fields = ep.get("request_body_fields", [])
    example_request = ep.get("example_request_body")
    if request_fields or example_request:
        parts.append('<div class="section">')
        parts.append('<div class="section-title"><span class="sec-icon">📤</span> Request Body</div>')
        if request_fields:
            parts.append(_render_fields_table(request_fields))
        if example_request:
            pretty = json.dumps(example_request, indent=2)
            highlighted = _syntax_highlight_json(pretty)
            parts.append(
                f'<div style="margin-top:12px"><strong style="font-size:13px;color:var(--text-muted)">'
                f'Example:</strong></div>'
                f'<div class="code-block"><button class="copy-btn">Copy</button>'
                f'<pre>{highlighted}</pre></div>'
            )
        parts.append('</div>')

    # Response body
    response_fields = ep.get("response_body_fields", [])
    example_response = ep.get("example_response")
    if response_fields or example_response:
        parts.append('<div class="section">')
        parts.append('<div class="section-title"><span class="sec-icon">📥</span> Response Body</div>')
        if response_fields:
            parts.append(_render_fields_table(response_fields))
        if example_response:
            pretty = json.dumps(example_response, indent=2)
            highlighted = _syntax_highlight_json(pretty)
            parts.append(
                f'<div style="margin-top:12px"><strong style="font-size:13px;color:var(--text-muted)">'
                f'Example:</strong></div>'
                f'<div class="code-block"><button class="copy-btn">Copy</button>'
                f'<pre>{highlighted}</pre></div>'
            )
        parts.append('</div>')

    # Try it section
    base = ep.get("base_url", base_urls[0] if base_urls else "")
    default_url = f"{base}{ep['path_pattern']}"
    if example_paths:
        default_url = f"{base}{example_paths[0]}"
    parts.append(f'''
    <div class="section">
      <div class="section-title"><span class="sec-icon">🚀</span> Try It</div>
      <div class="try-section">
        <div class="url-bar">
          <input type="text" class="try-url" value="{html.escape(default_url)}">
          <button class="try-send-btn">Send</button>
        </div>
        <div class="try-response">
          <div class="try-status"></div>
          <div class="code-block"><pre class="try-response-body" style="min-height:60px"></pre></div>
        </div>
      </div>
    </div>''')

    parts.append('</div>')
    return "\n".join(parts)


def _render_fields_table(fields: list[dict], depth: int = 0) -> str:
    """Render a fields list as an HTML table, with nested expansion."""
    rows = ['<table class="param-table"><thead><tr>'
            '<th>Field</th><th>Type</th><th>Example</th>'
            '</tr></thead><tbody>']

    for f in fields:
        name = html.escape(str(f.get("name", "")))
        typ = f.get("type", "string")
        example = f.get("example")
        nested = f.get("nested", [])

        example_str = ""
        if example is not None and str(example) not in ("<object>", "<array>"):
            example_str = html.escape(str(example)[:100])

        rows.append(
            f'<tr><td><code>{name}</code></td>'
            f'<td><span class="type-tag type-{typ}">{typ}</span></td>'
            f'<td class="example-val">{example_str}</td></tr>'
        )

        if nested and depth < 4:
            rows.append(
                f'<tr><td colspan="3">'
                f'<span class="nested-indicator">▶ show nested fields</span>'
                f'<div class="nested-fields" style="display:none">'
                f'{_render_fields_table(nested, depth + 1)}'
                f'</div></td></tr>'
            )

    rows.append('</tbody></table>')
    return "\n".join(rows)


def _render_status_badges(statuses: list[int]) -> str:
    badges = []
    for s in statuses:
        cls = "2xx" if s < 300 else "3xx" if s < 400 else "4xx" if s < 500 else "5xx"
        badges.append(f'<span class="status-badge status-{cls}">{s}</span>')
    return " ".join(badges)


def _syntax_highlight_json(text: str) -> str:
    """Basic JSON syntax highlighting using spans."""
    import re
    escaped = html.escape(text)
    # Keys
    escaped = re.sub(
        r'(&quot;((?:\\.|[^&])*?)&quot;)(\s*:)',
        r'<span class="json-key">\1</span>\3',
        escaped
    )
    # Strings (not keys)
    escaped = re.sub(
        r'(?<!:)(\s*)(&quot;((?:\\.|[^&])*?)&quot;)',
        lambda m: m.group(1) + '<span class="json-string">' + m.group(2) + '</span>'
        if ':' not in m.group(0)[:5] else m.group(0),
        escaped
    )
    # Numbers
    escaped = re.sub(r'\b(-?\d+\.?\d*([eE][+-]?\d+)?)\b', r'<span class="json-number">\1</span>', escaped)
    # Booleans
    escaped = re.sub(r'\b(true|false)\b', r'<span class="json-bool">\1</span>', escaped)
    # Null
    escaped = re.sub(r'\bnull\b', '<span class="json-null">null</span>', escaped)
    return escaped


def serve_viewer(api_data: dict, port: int = 8877, open_browser: bool = True):
    """Start a local HTTP server serving the API viewer."""
    page_html = render_html(api_data)

    class Handler(SimpleHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page_html.encode("utf-8"))

        def log_message(self, format, *args):
            pass  # Suppress request logs

    server = HTTPServer(("127.0.0.1", port), Handler)

    if open_browser:
        import webbrowser
        webbrowser.open(f"http://127.0.0.1:{port}")

    print(f"API Viewer running at http://127.0.0.1:{port}")
    print("Press Ctrl+C to stop.")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server.")
        server.server_close()


def export_html(api_data: dict, output_path: str):
    """Export the viewer as a standalone HTML file."""
    page_html = render_html(api_data)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(page_html)
    return output_path
