"""Generate reports and documentation from discovered APIs."""

from __future__ import annotations

import json
from typing import Any

from api_maker.models import BodyField, DiscoveredAPI, DiscoveredEndpoint, QueryParameter


def to_openapi(api: DiscoveredAPI) -> dict:
    """Generate an OpenAPI 3.0 specification from discovered API."""
    spec: dict[str, Any] = {
        "openapi": "3.0.3",
        "info": {
            "title": f"Discovered API - {api.target_url}",
            "description": (
                f"Auto-discovered API endpoints from {api.target_url}.\n\n"
                f"Total requests captured: {api.total_requests_captured}\n"
                f"API requests identified: {api.api_requests_identified}\n"
                f"Unique endpoints: {len(api.endpoints)}"
            ),
            "version": "discovered-1.0.0",
        },
        "servers": [{"url": base} for base in api.base_urls],
        "paths": {},
    }

    for ep in api.endpoints:
        path = ep.path_pattern
        # Convert {integer_id} etc to OpenAPI style {id}
        import re
        path_openapi = re.sub(r"\{(\w+)_?id\}", r"{\1Id}", path)
        path_openapi = re.sub(r"\{uuid\}", "{id}", path_openapi)

        if path_openapi not in spec["paths"]:
            spec["paths"][path_openapi] = {}

        operation: dict[str, Any] = {
            "summary": f"{ep.method} {ep.path_pattern}",
            "description": f"Discovered endpoint (called {ep.call_count} time(s))",
            "responses": {},
        }

        # Add parameters
        parameters = []

        # Path parameters
        for match in re.finditer(r"\{(\w+)\}", path_openapi):
            param_name = match.group(1)
            parameters.append({
                "name": param_name,
                "in": "path",
                "required": True,
                "schema": {"type": "string"},
                "description": "Dynamic path segment (auto-detected)",
            })

        # Query parameters
        for qp in ep.query_params:
            param = {
                "name": qp.name,
                "in": "query",
                "required": qp.required,
                "schema": {"type": qp.inferred_type},
            }
            if qp.example_values:
                param["example"] = qp.example_values[0]
                if len(qp.example_values) > 1:
                    param["description"] = f"Example values: {', '.join(qp.example_values[:5])}"
            parameters.append(param)

        if parameters:
            operation["parameters"] = parameters

        # Request body
        if ep.request_body_fields:
            schema = _fields_to_schema(ep.request_body_fields)
            operation["requestBody"] = {
                "content": {
                    ep.request_content_type or "application/json": {
                        "schema": schema,
                    }
                }
            }
            if ep.example_request_body:
                operation["requestBody"]["content"][
                    ep.request_content_type or "application/json"
                ]["example"] = ep.example_request_body

        # Responses
        for status in ep.response_status_codes:
            resp: dict[str, Any] = {"description": f"HTTP {status}"}
            if ep.response_body_fields and status < 400:
                schema = _fields_to_schema(ep.response_body_fields)
                resp["content"] = {
                    ep.response_content_type or "application/json": {
                        "schema": schema,
                    }
                }
                if ep.example_response:
                    resp["content"][ep.response_content_type or "application/json"][
                        "example"
                    ] = ep.example_response
            operation["responses"][str(status)] = resp

        if not operation["responses"]:
            operation["responses"]["200"] = {"description": "OK"}

        spec["paths"][path_openapi][ep.method.lower()] = operation

    return spec


def to_markdown(api: DiscoveredAPI) -> str:
    """Generate a Markdown documentation from discovered API."""
    lines = [
        f"# Discovered API: {api.target_url}",
        "",
        f"- **Total requests captured:** {api.total_requests_captured}",
        f"- **API requests identified:** {api.api_requests_identified}",
        f"- **Unique endpoints:** {len(api.endpoints)}",
        f"- **Base URLs:** {', '.join(api.base_urls)}",
        "",
        "---",
        "",
        "## Endpoints",
        "",
    ]

    # Group endpoints by base path
    for i, ep in enumerate(api.endpoints, 1):
        lines.append(f"### {i}. `{ep.method} {ep.path_pattern}`")
        lines.append("")
        lines.append(f"**Full URL:** `{ep.full_url}`")
        lines.append(f"**Called:** {ep.call_count} time(s)")
        lines.append(f"**Status codes:** {', '.join(str(s) for s in ep.response_status_codes)}")
        lines.append("")

        if ep.example_paths and ep.example_paths[0] != ep.path_pattern:
            lines.append("**Example paths:**")
            for path in ep.example_paths:
                lines.append(f"- `{path}`")
            lines.append("")

        if ep.query_params:
            lines.append("**Query Parameters:**")
            lines.append("")
            lines.append("| Name | Type | Required | Example |")
            lines.append("|------|------|----------|---------|")
            for qp in ep.query_params:
                example = qp.example_values[0] if qp.example_values else ""
                lines.append(f"| `{qp.name}` | {qp.inferred_type} | {'Yes' if qp.required else 'No'} | `{example}` |")
            lines.append("")

        if ep.request_body_fields:
            lines.append("**Request Body Fields:**")
            lines.append("")
            _render_fields_table(lines, ep.request_body_fields)
            lines.append("")

        if ep.example_request_body:
            lines.append("**Example Request Body:**")
            lines.append("```json")
            lines.append(json.dumps(ep.example_request_body, indent=2))
            lines.append("```")
            lines.append("")

        if ep.response_body_fields:
            lines.append("**Response Body Fields:**")
            lines.append("")
            _render_fields_table(lines, ep.response_body_fields)
            lines.append("")

        if ep.example_response:
            lines.append("**Example Response:**")
            lines.append("```json")
            lines.append(json.dumps(ep.example_response, indent=2))
            lines.append("```")
            lines.append("")

        lines.append("---")
        lines.append("")

    return "\n".join(lines)


def to_json(api: DiscoveredAPI) -> dict:
    """Export discovered API as a JSON-serializable dictionary."""
    return {
        "target_url": api.target_url,
        "base_urls": api.base_urls,
        "total_requests_captured": api.total_requests_captured,
        "api_requests_identified": api.api_requests_identified,
        "endpoints": [
            {
                "method": ep.method,
                "path_pattern": ep.path_pattern,
                "base_url": ep.base_url,
                "full_url": ep.full_url,
                "call_count": ep.call_count,
                "response_status_codes": ep.response_status_codes,
                "query_params": [
                    {
                        "name": qp.name,
                        "type": qp.inferred_type,
                        "required": qp.required,
                        "example_values": qp.example_values,
                    }
                    for qp in ep.query_params
                ],
                "request_body_fields": _fields_to_list(ep.request_body_fields),
                "response_body_fields": _fields_to_list(ep.response_body_fields),
                "example_paths": ep.example_paths,
                "example_response": ep.example_response,
                "example_request_body": ep.example_request_body,
            }
            for ep in api.endpoints
        ],
    }


def save_report(api: DiscoveredAPI, output_path: str, fmt: str = "all"):
    """Save API report to file(s)."""
    import os

    base, _ = os.path.splitext(output_path)

    saved_files = []

    if fmt in ("all", "json"):
        path = f"{base}.json"
        with open(path, "w") as f:
            json.dump(to_json(api), f, indent=2)
        saved_files.append(path)

    if fmt in ("all", "openapi"):
        path = f"{base}.openapi.json"
        with open(path, "w") as f:
            json.dump(to_openapi(api), f, indent=2)
        saved_files.append(path)

    if fmt in ("all", "markdown", "md"):
        path = f"{base}.md"
        with open(path, "w") as f:
            f.write(to_markdown(api))
        saved_files.append(path)

    return saved_files


def _fields_to_schema(fields: list[BodyField]) -> dict:
    """Convert BodyFields to an OpenAPI schema object."""
    properties = {}
    for f in fields:
        prop: dict[str, Any] = {"type": f.inferred_type}
        if f.example_value is not None and not isinstance(f.example_value, str) or (
            isinstance(f.example_value, str) and not f.example_value.startswith("<")
        ):
            prop["example"] = f.example_value
        if f.nested_fields:
            if f.inferred_type == "array":
                prop["items"] = _fields_to_schema(f.nested_fields)
            else:
                prop.update(_fields_to_schema(f.nested_fields))
        properties[f.name] = prop

    return {"type": "object", "properties": properties}


def _fields_to_list(fields: list[BodyField]) -> list[dict]:
    """Convert BodyFields to a JSON-serializable list."""
    return [
        {
            "name": f.name,
            "type": f.inferred_type,
            "example": f.example_value,
            "nested": _fields_to_list(f.nested_fields) if f.nested_fields else [],
        }
        for f in fields
    ]


def _render_fields_table(lines: list[str], fields: list[BodyField], indent: str = ""):
    """Render fields as a Markdown table."""
    lines.append(f"{indent}| Field | Type | Example |")
    lines.append(f"{indent}|-------|------|---------|")
    for f in fields:
        example = str(f.example_value)[:50] if f.example_value else ""
        lines.append(f"{indent}| `{f.name}` | {f.inferred_type} | `{example}` |")
    # Render nested fields
    for f in fields:
        if f.nested_fields:
            lines.append(f"")
            lines.append(f"{indent}**`{f.name}` nested fields:**")
            lines.append("")
            _render_fields_table(lines, f.nested_fields, indent + "  ")
