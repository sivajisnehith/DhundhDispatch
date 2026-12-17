"""AWS Lambda entry point behind an API Gateway HTTP API (payload format 2.0).

Routes: GET /hubs, POST /plan, POST /replay. Errors use RFC 9457 problem+json.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from .api import hubs_response, parse_trip_request, plan_response
from .http_client import UpstreamError
from .planner import IST, PlanError
from .service import plan_live, plan_replay

MAX_BODY_BYTES = 8 * 1024

log = logging.getLogger("dhundh")
log.setLevel(os.environ.get("LOG_LEVEL", "INFO"))


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    request_id = getattr(context, "aws_request_id", None) or str(uuid.uuid4())
    route_key = event.get("routeKey", "")
    try:
        handler = _ROUTES.get(route_key)
        if handler is None:
            return _problem(404, "Not found", f"no route {route_key!r}", request_id)
        body = handler(event)
        return _json(200, body)
    except PlanError as exc:  # includes RequestError: the caller can fix it
        log.info(json.dumps({"event": "bad_request", "route": route_key, "detail": str(exc), "requestId": request_id}))
        return _problem(400, "Cannot plan this trip", str(exc), request_id)
    except UpstreamError as exc:
        log.warning(json.dumps({"event": "upstream_error", "route": route_key, "detail": str(exc),
                                "requestId": request_id}))
        return _problem(502, "A data service is unavailable",
                        "The route or weather service did not respond. Try again in a minute.", request_id)
    except Exception:  # last-resort boundary: log the bug, return a generic 500
        log.exception("unhandled error requestId=%s route=%s", request_id, route_key)
        return _problem(500, "Internal error", "Something went wrong on our side.", request_id)


def _get_hubs(event: dict[str, Any]) -> dict[str, Any]:
    return hubs_response()


def _post_plan(event: dict[str, Any]) -> dict[str, Any]:
    req = parse_trip_request(_body(event))
    return plan_response(plan_live(req, now=datetime.now(IST)))


def _post_replay(event: dict[str, Any]) -> dict[str, Any]:
    req = parse_trip_request(_body(event))
    return plan_response(plan_replay(req, today=datetime.now(timezone.utc).date()))


_ROUTES: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "GET /hubs": _get_hubs,
    "POST /plan": _post_plan,
    "POST /replay": _post_replay,
}


def _body(event: dict[str, Any]) -> Any:
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    if len(raw.encode("utf-8")) > MAX_BODY_BYTES:
        raise PlanError("request body too large")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        raise PlanError("request body must be valid JSON") from None


def _json(status: int, body: dict[str, Any], content_type: str = "application/json") -> dict[str, Any]:
    return {"statusCode": status, "headers": {"Content-Type": content_type}, "body": json.dumps(body)}


def _problem(status: int, title: str, detail: str, request_id: str) -> dict[str, Any]:
    return _json(status, {"type": "about:blank", "title": title, "status": status, "detail": detail,
                          "instance": request_id}, content_type="application/problem+json")
