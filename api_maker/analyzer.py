"""Analyze captured network exchanges to discover and classify API endpoints."""

from __future__ import annotations

import re
from collections import defaultdict
from urllib.parse import urlparse

from api_maker.models import (
    BodyField,
    CapturedExchange,
    DiscoveredAPI,
    DiscoveredEndpoint,
    QueryParameter,
)


# Patterns that look like dynamic path segments (IDs, UUIDs, slugs, etc.)
ID_PATTERNS = [
    (re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I), "uuid"),
    (re.compile(r"^\d+$"), "integer_id"),
    (re.compile(r"^[0-9a-f]{24}$", re.I), "mongo_id"),
    (re.compile(r"^[0-9a-f]{32,64}$", re.I), "hash_id"),
    (re.compile(r"^[A-Za-z0-9_-]{20,}$"), "token_id"),
]


def analyze_exchanges(
    exchanges: list[CapturedExchange],
    target_url: str,
    *,
    include_non_api: bool = False,
    first_party_only: bool = True,
) -> DiscoveredAPI:
    """
    Analyze captured exchanges to discover API endpoints.

    Args:
        exchanges: List of captured request-response exchanges.
        target_url: The original target URL (used to determine first-party).
        include_non_api: Include requests that don't look like API calls.
        first_party_only: Only include requests to the same domain.

    Returns:
        A DiscoveredAPI object with all discovered endpoints.
    """
    target_host = urlparse(target_url).hostname or ""
    target_domain = _extract_domain(target_host)

    # Filter exchanges
    api_exchanges = []
    for ex in exchanges:
        if first_party_only:
            req_domain = _extract_domain(ex.request.host)
            if req_domain != target_domain:
                continue
        if not include_non_api and not ex.is_api_call:
            continue
        api_exchanges.append(ex)

    # Two-pass grouping:
    # Pass 1: Replace obvious IDs with placeholders
    # Pass 2: Detect slug-like varying segments across similar paths
    SEP = "|||"  # separator that won't appear in URLs

    # Pass 1: Group by path with IDs normalized
    pre_grouped: dict[str, list[CapturedExchange]] = defaultdict(list)
    for ex in api_exchanges:
        pattern = _normalize_path(ex.request.path)
        key = f"{ex.request.method}{SEP}{ex.request.base_url}{SEP}{pattern}"
        pre_grouped[key].append(ex)

    # Pass 2: Merge groups that share the same structure but differ in one slug segment
    grouped = _merge_slug_groups(pre_grouped, SEP)

    # Build discovered endpoints
    endpoints = []
    base_urls = set()

    for key, group in grouped.items():
        parts = key.split(SEP, 2)
        method, base_url, pattern = parts[0], parts[1], parts[2]
        base_urls.add(base_url)

        # Analyze query parameters across all instances
        query_params = _analyze_query_params(group)

        # Analyze request bodies
        request_body_fields = _analyze_body_fields(
            [ex.request.parsed_body for ex in group if ex.request.parsed_body is not None]
        )

        # Analyze response bodies
        response_body_fields = _analyze_body_fields(
            [ex.response.parsed_body for ex in group if ex.response.parsed_body is not None]
        )

        # Collect example data
        example_paths = list({ex.request.path for ex in group})[:5]
        status_codes = sorted({ex.response.status for ex in group})

        # Pick the best example response (prefer 200, prefer one with body)
        example_response = None
        example_request_body = None
        for ex in group:
            if ex.response.status == 200 and ex.response.parsed_body:
                example_response = _truncate_example(ex.response.parsed_body)
                break
        if example_response is None:
            for ex in group:
                if ex.response.parsed_body:
                    example_response = _truncate_example(ex.response.parsed_body)
                    break

        for ex in group:
            if ex.request.parsed_body:
                example_request_body = _truncate_example(ex.request.parsed_body)
                break

        ep = DiscoveredEndpoint(
            method=method,
            path_pattern=pattern,
            base_url=base_url,
            query_params=query_params,
            request_body_fields=request_body_fields,
            response_body_fields=response_body_fields,
            example_paths=example_paths,
            response_status_codes=status_codes,
            request_content_type=group[0].request.content_type,
            response_content_type=group[0].response.content_type,
            call_count=len(group),
            example_response=example_response,
            example_request_body=example_request_body,
        )
        endpoints.append(ep)

    return DiscoveredAPI(
        target_url=target_url,
        base_urls=sorted(base_urls),
        endpoints=sorted(endpoints, key=lambda e: (e.path_pattern, e.method)),
        total_requests_captured=len(exchanges),
        api_requests_identified=len(api_exchanges),
    )


def _merge_slug_groups(
    pre_grouped: dict[str, list[CapturedExchange]], sep: str
) -> dict[str, list[CapturedExchange]]:
    """
    Merge groups that share the same path structure but differ in slug-like
    segments. E.g., /cards/sol-ring and /cards/lightning-bolt
    get merged into /cards/{slug}.
    """
    parsed_keys: list[tuple[str, str, str, list[str]]] = []
    for key in pre_grouped:
        method, base_url, pattern = key.split(sep, 2)
        segments = pattern.strip("/").split("/") if pattern.strip("/") else []
        parsed_keys.append((key, method, base_url, segments))

    # Group by method, base_url, and segment count
    by_structure: dict[str, list[tuple[str, list[str]]]] = defaultdict(list)
    for key, method, base_url, segments in parsed_keys:
        struct_key = f"{method}{sep}{base_url}{sep}{len(segments)}"
        by_structure[struct_key].append((key, segments))

    merged: dict[str, list[CapturedExchange]] = {}

    for struct_key, entries in by_structure.items():
        if len(entries) <= 1:
            for key, _ in entries:
                merged[key] = pre_grouped[key]
            continue

        method, base_url, seg_count_str = struct_key.split(sep, 2)
        seg_count = int(seg_count_str)
        if seg_count == 0:
            for key, _ in entries:
                merged[key] = pre_grouped[key]
            continue

        # For each segment position, count unique values
        all_segs = [segs for _, segs in entries]
        position_values: list[set[str]] = [set() for _ in range(seg_count)]
        for segs in all_segs:
            for i, seg in enumerate(segs):
                position_values[i].add(seg)

        # A position is "varying" if it has many unique values compared
        # to the total number of entries AND the static positions have
        # at most a few values. Also, already-placeholder segments aren't "varying".
        # Strategy: find positions where most entries share the SAME value.
        # Positions where entries DON'T share the same value are slug positions.

        # Build a signature per entry using only the "static-looking" positions
        # A position is static if it has few unique values (≤ threshold)
        threshold = max(2, len(entries) // 3)
        static_positions = []
        varying_positions = []
        for i in range(seg_count):
            vals = position_values[i]
            all_placeholder = all(v.startswith("{") for v in vals)
            if len(vals) <= threshold or all_placeholder:
                static_positions.append(i)
            else:
                varying_positions.append(i)

        if not varying_positions:
            # No varying positions — keep all as-is
            for key, _ in entries:
                merged[key] = pre_grouped[key]
            continue

        if not static_positions:
            # ALL positions vary — don't merge (too aggressive)
            for key, _ in entries:
                merged[key] = pre_grouped[key]
            continue

        # Sub-group by the static segment values
        sub_groups: dict[str, list[tuple[str, list[str]]]] = defaultdict(list)
        for key, segs in entries:
            static_sig = "|".join(segs[i] for i in static_positions)
            sub_groups[static_sig].append((key, segs))

        for static_sig, sg_entries in sub_groups.items():
            if len(sg_entries) <= 1:
                # Only one path with this static pattern — keep as-is
                for key, _ in sg_entries:
                    merged[key] = pre_grouped[key]
                continue

            # Merge: replace varying positions with {slug}
            merged_segments = list(sg_entries[0][1])
            for i in varying_positions:
                merged_segments[i] = "{slug}"
            merged_pattern = "/" + "/".join(merged_segments)
            merged_key = f"{method}{sep}{base_url}{sep}{merged_pattern}"

            if merged_key not in merged:
                merged[merged_key] = []
            for key, _ in sg_entries:
                merged[merged_key].extend(pre_grouped[key])

    return merged


def _extract_domain(hostname: str) -> str:
    """Extract the registrable domain from a hostname."""
    parts = hostname.split(".")
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return hostname


def _normalize_path(path: str) -> str:
    """
    Normalize a URL path by replacing dynamic segments with placeholders.

    e.g., /api/cards/12345 -> /api/cards/{id}
          /api/users/abc-def-123/posts -> /api/users/{id}/posts
    """
    segments = path.strip("/").split("/")
    normalized = []
    for segment in segments:
        if not segment:
            continue
        detected = False
        for pattern, name in ID_PATTERNS:
            if pattern.match(segment):
                normalized.append(f"{{{name}}}")
                detected = True
                break
        if not detected:
            normalized.append(segment)
    return "/" + "/".join(normalized)


def _analyze_query_params(exchanges: list[CapturedExchange]) -> list[QueryParameter]:
    """Analyze query parameters across multiple instances of the same endpoint."""
    param_values: dict[str, list[str]] = defaultdict(list)
    param_counts: dict[str, int] = defaultdict(int)
    total = len(exchanges)

    for ex in exchanges:
        seen_in_this_request = set()
        for name, values in ex.request.query_params.items():
            param_counts[name] += 1
            seen_in_this_request.add(name)
            for v in values:
                if v not in param_values[name]:
                    param_values[name].append(v)

    params = []
    for name, values in param_values.items():
        # If a param appears in all requests, it's likely required
        required = param_counts[name] == total and total > 1
        inferred_type = _infer_type_from_values(values)
        params.append(QueryParameter(
            name=name,
            example_values=values[:5],
            required=required,
            inferred_type=inferred_type,
        ))

    return sorted(params, key=lambda p: p.name)


def _analyze_body_fields(bodies: list) -> list[BodyField]:
    """Analyze JSON body fields across multiple request/response instances."""
    if not bodies:
        return []

    # Handle both dict and list bodies
    # If body is a list, analyze the items
    samples = []
    for body in bodies:
        if isinstance(body, list) and body:
            samples.append(body[0] if isinstance(body[0], dict) else {})
        elif isinstance(body, dict):
            samples.append(body)

    if not samples:
        return []

    return _extract_fields_from_dicts(samples)


def _extract_fields_from_dicts(dicts: list[dict], max_depth: int = 3) -> list[BodyField]:
    """Extract and merge field information from multiple dict samples."""
    if max_depth <= 0 or not dicts:
        return []

    field_info: dict[str, list] = defaultdict(list)

    for d in dicts:
        if not isinstance(d, dict):
            continue
        for key, value in d.items():
            field_info[key].append(value)

    fields = []
    for name, values in sorted(field_info.items()):
        inferred_type = _infer_type_from_values(values)
        example = values[0] if values else None

        # Recurse into nested objects
        nested = []
        nested_dicts = [v for v in values if isinstance(v, dict)]
        if nested_dicts:
            nested = _extract_fields_from_dicts(nested_dicts, max_depth - 1)

        # If it's a list of objects, recurse into the objects
        for v in values:
            if isinstance(v, list) and v and isinstance(v[0], dict):
                nested = _extract_fields_from_dicts(v[:3], max_depth - 1)
                break

        # Truncate large example values
        if isinstance(example, (dict, list)):
            example = f"<{inferred_type}>"

        fields.append(BodyField(
            name=name,
            inferred_type=inferred_type,
            example_value=example,
            nested_fields=nested,
        ))

    return fields


def _infer_type_from_values(values: list) -> str:
    """Infer the JSON schema type from a list of example values."""
    types = set()
    for v in values:
        if v is None:
            types.add("null")
        elif isinstance(v, bool):
            types.add("boolean")
        elif isinstance(v, int):
            types.add("integer")
        elif isinstance(v, float):
            types.add("number")
        elif isinstance(v, str):
            types.add("string")
        elif isinstance(v, list):
            types.add("array")
        elif isinstance(v, dict):
            types.add("object")

    types.discard("null")

    if not types:
        return "string"
    if len(types) == 1:
        return types.pop()
    if types == {"integer", "number"}:
        return "number"
    return "string"


def _truncate_example(data, max_items: int = 3, max_depth: int = 3):
    """Truncate a JSON example for readable display."""
    if max_depth <= 0:
        return "..."

    if isinstance(data, dict):
        items = list(data.items())[:max_items * 2]
        return {k: _truncate_example(v, max_items, max_depth - 1) for k, v in items}
    elif isinstance(data, list):
        if not data:
            return []
        return [_truncate_example(data[0], max_items, max_depth - 1)]
    elif isinstance(data, str) and len(data) > 200:
        return data[:200] + "..."
    return data
