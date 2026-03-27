"""Data models for captured API requests and analyzed endpoints."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlparse


@dataclass
class CapturedRequest:
    """A single captured network request."""

    method: str
    url: str
    headers: dict[str, str] = field(default_factory=dict)
    query_params: dict[str, list[str]] = field(default_factory=dict)
    body: str | None = None
    content_type: str | None = None
    timestamp: float = 0.0

    @property
    def parsed_url(self):
        return urlparse(self.url)

    @property
    def path(self) -> str:
        return self.parsed_url.path

    @property
    def host(self) -> str:
        return self.parsed_url.hostname or ""

    @property
    def base_url(self) -> str:
        p = self.parsed_url
        return f"{p.scheme}://{p.netloc}"

    @property
    def parsed_body(self) -> Any:
        """Try to parse the body as JSON."""
        if not self.body:
            return None
        try:
            return json.loads(self.body)
        except (json.JSONDecodeError, TypeError):
            return None


@dataclass
class CapturedResponse:
    """A single captured network response."""

    status: int
    headers: dict[str, str] = field(default_factory=dict)
    body: str | None = None
    content_type: str | None = None

    @property
    def parsed_body(self) -> Any:
        """Try to parse the body as JSON."""
        if not self.body:
            return None
        try:
            return json.loads(self.body)
        except (json.JSONDecodeError, TypeError):
            return None


@dataclass
class CapturedExchange:
    """A request-response pair."""

    request: CapturedRequest
    response: CapturedResponse

    @property
    def is_api_call(self) -> bool:
        """Heuristic: is this likely an API call?"""
        ct = self.response.content_type or ""
        req_ct = self.request.content_type or ""

        # JSON responses are almost certainly API calls
        if "json" in ct:
            return True

        # GraphQL
        if "graphql" in self.request.url.lower():
            return True

        # XHR with JSON request body
        if "json" in req_ct:
            return True

        # Common API path patterns
        path = self.request.path.lower()
        api_indicators = ["/api/", "/v1/", "/v2/", "/v3/", "/graphql", "/rest/", "/data/"]
        if any(indicator in path for indicator in api_indicators):
            return True

        return False

    @property
    def fingerprint(self) -> str:
        """Generate a fingerprint for deduplication."""
        return hashlib.sha256(
            f"{self.request.method}:{self.request.path}".encode()
        ).hexdigest()[:12]


@dataclass
class QueryParameter:
    """A discovered query parameter."""

    name: str
    example_values: list[str] = field(default_factory=list)
    required: bool = False
    inferred_type: str = "string"


@dataclass
class BodyField:
    """A discovered field in a request/response body."""

    name: str
    inferred_type: str = "string"
    example_value: Any = None
    nested_fields: list[BodyField] = field(default_factory=list)


@dataclass
class DiscoveredEndpoint:
    """An API endpoint that has been discovered and analyzed."""

    method: str
    path_pattern: str
    base_url: str
    query_params: list[QueryParameter] = field(default_factory=list)
    request_body_fields: list[BodyField] = field(default_factory=list)
    response_body_fields: list[BodyField] = field(default_factory=list)
    example_paths: list[str] = field(default_factory=list)
    response_status_codes: list[int] = field(default_factory=list)
    request_content_type: str | None = None
    response_content_type: str | None = None
    call_count: int = 0
    example_response: Any = None
    example_request_body: Any = None
    description: str = ""

    @property
    def full_url(self) -> str:
        return f"{self.base_url}{self.path_pattern}"


@dataclass
class DiscoveredAPI:
    """The full set of discovered API endpoints for a site."""

    target_url: str
    base_urls: list[str] = field(default_factory=list)
    endpoints: list[DiscoveredEndpoint] = field(default_factory=list)
    total_requests_captured: int = 0
    api_requests_identified: int = 0

    def summary(self) -> str:
        lines = [
            f"API Discovery Results for: {self.target_url}",
            f"Total requests captured: {self.total_requests_captured}",
            f"API requests identified: {self.api_requests_identified}",
            f"Unique endpoints found: {len(self.endpoints)}",
            f"Base URLs: {', '.join(self.base_urls)}",
            "",
            "Endpoints:",
        ]
        for ep in sorted(self.endpoints, key=lambda e: e.path_pattern):
            lines.append(f"  {ep.method:6s} {ep.full_url}")
            if ep.query_params:
                params = ", ".join(p.name for p in ep.query_params)
                lines.append(f"         Query params: {params}")
        return "\n".join(lines)
