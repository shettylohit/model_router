import json
import os
import time
import uuid

import httpx
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path

from app.routing import AVAILABLE_MODELS, classify_request, get_route
from app.token_budget import get_completion_budget, TokenBudgetError
from app.dashboard import (
    get_dashboard_overview,
    get_allocation_details,
)

from app.database import (
    record_attempt,
    get_model_usage,
    get_model_allocations,
    get_routing_activity,
    reserve_quota,
    release_reservation,
    finalize_reservation,
)


app = FastAPI(
    title="AI Model Router",
    version="1.3.0",
)

STATIC_DIR = Path(__file__).parent / "static"

app.mount(
    "/static",
    StaticFiles(directory=STATIC_DIR),
    name="static",
)


@app.get("/", include_in_schema=False)
async def dashboard_home():
    return FileResponse(STATIC_DIR / "index.html")

LITELLM_URL = os.getenv(
    "LITELLM_URL",
    "http://litellm:4000",
).rstrip("/")

LITELLM_KEY = os.getenv("LITELLM_MASTER_KEY")
ROUTER_API_KEY = os.getenv("ROUTER_API_KEY")
TIMEOUT = float(os.getenv("MODEL_TIMEOUT", "180"))

MIN_REMAINING_PERCENT = float(
    os.getenv("MIN_REMAINING_PERCENT", "5")
)

DEFAULT_MAX_COMPLETION_TOKENS = int(
    os.getenv("DEFAULT_MAX_COMPLETION_TOKENS", "2048")
)

MAX_SAME_MODEL_RETRIES = int(
    os.getenv("MAX_SAME_MODEL_RETRIES", "1")
)

RETRY_TOKEN_MULTIPLIER = int(
    os.getenv("RETRY_TOKEN_MULTIPLIER", "2")
)

MAX_RETRY_COMPLETION_TOKENS = int(
    os.getenv("MAX_RETRY_COMPLETION_TOKENS", "8192")
)


@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "service": "ai-model-router",
    }


def verify_auth(authorization):
    if not ROUTER_API_KEY:
        raise HTTPException(
            status_code=500,
            detail="Router API key is not configured",
        )

    supplied = (
        authorization.replace("Bearer ", "", 1)
        if authorization and authorization.startswith("Bearer ")
        else ""
    )

    if supplied != ROUTER_API_KEY:
        raise HTTPException(
            status_code=401,
            detail="Invalid router API key",
        )


@app.get("/v1/models")
async def models(authorization: str | None = Header(default=None)):
    verify_auth(authorization)

    return {
        "object": "list",
        "data": [
            {"id": "auto", "object": "model", "owned_by": "ai-router"}
        ] + [
            {"id": model, "object": "model", "owned_by": "kodekloud"}
            for model in AVAILABLE_MODELS
        ],
    }


@app.get("/admin/dashboard")
async def dashboard(
    authorization: str | None = Header(default=None),
):
    verify_auth(authorization)

    try:
        return get_dashboard_overview()
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Could not retrieve dashboard overview",
        )


@app.get("/admin/allocation-details")
async def allocation_details(
    authorization: str | None = Header(default=None),
):
    verify_auth(authorization)

    try:
        return {
            "total": len(get_allocation_details()),
            "allocations": get_allocation_details(),
        }
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Could not retrieve allocation details",
        )


@app.get("/admin/usage")
async def usage(authorization: str | None = Header(default=None)):
    verify_auth(authorization)

    try:
        return {"models": get_model_usage()}
    except Exception as error:
        raise HTTPException(status_code=500, detail=str(error))

@app.get("/admin/routing-activity")
async def routing_activity(
    authorization: str | None = Header(default=None),
):
    verify_auth(authorization)

    try:
        records = get_routing_activity(limit=100)

        return {
            "total": len(records),
            "activities": [
                {
                    "request_id": str(row["request_id"]),
                    "attempt_number": row["attempt_number"],
                    "model": row["model"],
                    "status": row["status"],
                    "error_message": row["error_message"],
                    "created_at": row["created_at"].isoformat(),
                }
                for row in records
            ],
        }

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail="Could not retrieve routing activity",
        )
@app.get("/admin/allocations")
async def allocations(
    authorization: str | None = Header(default=None),
):
    verify_auth(authorization)

    try:
        return {
            "accounting_note": (
                "Remaining tokens are estimates based on API usage. "
                "They are not live KodeKloud balance readings."
            ),
            "reserve_percent": MIN_REMAINING_PERCENT,
            "allocations": get_model_allocations(),
        }
    except Exception as error:
        raise HTTPException(status_code=500, detail=str(error))


def estimate_reservation_tokens(payload, completion_budget):
    """
    Estimate prompt tokens plus the exact completion budget
    that will be sent to the model.
    """
    messages = payload.get("messages", [])
    prompt_text = json.dumps(messages, ensure_ascii=False, default=str)

    estimated_prompt_tokens = max(1, (len(prompt_text) + 3) // 4)

    return estimated_prompt_tokens + int(completion_budget)


class ModelTruncatedError(Exception):
    """Raised when a model response is truncated by its token limit."""

    def __init__(self, response_data):
        super().__init__("Model response was truncated")
        self.response_data = response_data


async def call_model(client, model, payload):
    request_payload = dict(payload)
    request_payload["model"] = model
    request_payload["stream"] = False

    # Enforce the same completion budget used by quota reservation.
    completion_budget = (
        request_payload.get("max_completion_tokens")
        or request_payload.get("max_tokens")
        or DEFAULT_MAX_COMPLETION_TOKENS
    )

    completion_budget = int(completion_budget)

    # Preserve the client's existing token-limit parameter when supplied.
    if request_payload.get("max_completion_tokens"):
        request_payload["max_completion_tokens"] = completion_budget
    else:
        request_payload["max_tokens"] = completion_budget

    response = await client.post(
        f"{LITELLM_URL}/v1/chat/completions",
        json=request_payload,
        headers={
            "Authorization": f"Bearer {LITELLM_KEY}",
            "Content-Type": "application/json",
        },
    )

    response.raise_for_status()
    data = response.json()

    choices = data.get("choices", [])

    if not choices:
        raise ValueError("Model returned no choices")

    choice = choices[0]

    # Detect truncation before validating content. A truncated response
    # may contain partial content or no content at all.
    if choice.get("finish_reason") == "length":
        raise ModelTruncatedError(data)

    content = (choice.get("message") or {}).get("content")

    if not isinstance(content, str) or not content.strip():
        raise ValueError("Model returned empty content")

    if choice.get("finish_reason") not in ("stop", None):
        raise ValueError(
            f"Unexpected finish reason: {choice.get('finish_reason')}"
        )

    return data


@app.post("/v1/chat/completions")
async def chat_completions(
    payload: dict,
    authorization: str | None = Header(default=None),
):
    verify_auth(authorization)

    if not LITELLM_KEY:
        raise HTTPException(
            status_code=500,
            detail="LiteLLM key is not configured",
        )

    if payload.get("stream", False):
        raise HTTPException(
            status_code=400,
            detail="Streaming is not supported yet",
        )

    messages = payload.get("messages")

    if not isinstance(messages, list) or not messages:
        raise HTTPException(
            status_code=400,
            detail="A non-empty messages array is required",
        )

    request_id = str(uuid.uuid4())
    requested_model = payload.get("model", "auto")

    if requested_model in (None, "", "auto"):
        classification = classify_request(messages)
        task = classification["task"]
        route = get_route(task)
        candidates = [route["primary"]] + route["fallback"]
        mode = "automatic"

    elif requested_model in AVAILABLE_MODELS:
        task = "manual"
        classification = {
            "task": "manual",
            "intent": "manual_model_selection",
            "domain": "manual",
            "complexity": "unknown",
            "reasoning": "unknown",
            "context_size": "unknown",
            "classifier": "manual",
        }
        candidates = [requested_model]
        mode = "manual"

    else:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported model: {requested_model}",
        )

    # Preserve whether the client explicitly selected a token limit.
    client_specified_budget = (
        payload.get("max_completion_tokens") is not None
        or payload.get("max_tokens") is not None
    )

    # Determine the completion budget after classification.
    try:
        completion_budget = get_completion_budget(
            payload,
            classification,
        )
    except TokenBudgetError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        )

    # Ensure quota reservation and provider request use the same budget.
    payload = dict(payload)

    if payload.get("max_completion_tokens") is not None:
        payload["max_completion_tokens"] = completion_budget
    else:
        payload["max_tokens"] = completion_budget

    reservation_tokens = estimate_reservation_tokens(
        payload,
        completion_budget,
    )

    attempts = []
    attempt_number = 0

    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        for model in candidates:
            retry_count = 0
            current_budget = completion_budget

            while True:
                attempt_number += 1

                # Build the exact payload and reservation for this attempt.
                attempt_payload = dict(payload)

                if attempt_payload.get("max_completion_tokens") is not None:
                    attempt_payload["max_completion_tokens"] = current_budget
                else:
                    attempt_payload["max_tokens"] = current_budget

                attempt_reservation_tokens = estimate_reservation_tokens(
                    attempt_payload,
                    current_budget,
                )

                reservation = None

                try:
                    reservation = reserve_quota(
                        request_id,
                        model,
                        attempt_reservation_tokens,
                        MIN_REMAINING_PERCENT,
                    )
                except Exception as quota_error:
                    reason = f"Could not reserve quota: {quota_error}"
                else:
                    reason = (
                        "Insufficient available quota or no linked allocation"
                    )

                if not reservation:
                    attempts.append({
                        "model": model,
                        "status": "skipped",
                        "attempt": attempt_number,
                        "completion_budget": current_budget,
                        "reason": reason,
                    })

                    try:
                        record_attempt(
                            request_id,
                            model,
                            attempt_number,
                            "skipped",
                            reason[:300],
                        )
                    except Exception as db_error:
                        print(
                            f"Database recording error: {db_error}",
                            flush=True,
                        )

                    # Do not retry a model when quota cannot be reserved.
                    break

                call_started = time.perf_counter()

                try:
                    data = await call_model(
                        client,
                        model,
                        attempt_payload,
                    )

                    elapsed = time.perf_counter() - call_started
                    usage_data = data.get("usage") or {}
                    cost = data.get("cost")

                    try:
                        accounting = finalize_reservation(
                            reservation["reservation_id"],
                            request_id,
                            model,
                            task,
                            usage_data,
                            cost,
                            int(elapsed * 1000),
                        )
                        print(
                            f"Quota accounting completed: {accounting}",
                            flush=True,
                        )
                    except Exception as db_error:
                        print(
                            "CRITICAL: Model succeeded but quota "
                            f"finalization failed. Reservation "
                            f"{reservation['reservation_id']} remains active: "
                            f"{db_error}",
                            flush=True,
                        )

                    try:
                        record_attempt(
                            request_id,
                            model,
                            attempt_number,
                            "success",
                        )
                    except Exception as db_error:
                        print(
                            f"Attempt recording error: {db_error}",
                            flush=True,
                        )

                    response_headers = {
                        "X-Router-Request-ID": request_id,
                        "X-Router-Completion-Budget": str(current_budget),
                        "X-Router-Attempt-Count": str(attempt_number),
                        "X-Router-Same-Model-Retries": str(retry_count),
                        "X-Router-Task": task,
                        "X-Router-Model": model,
                        "X-Router-Mode": mode,
                        "X-Router-Intent": classification["intent"],
                        "X-Router-Domain": classification["domain"],
                        "X-Router-Complexity": classification["complexity"],
                        "X-Router-Reasoning": classification["reasoning"],
                        "X-Router-Context-Size": classification["context_size"],
                        "X-Router-Classifier": classification["classifier"],
                    }

                    return JSONResponse(
                        content=data,
                        headers=response_headers,
                    )

                except ModelTruncatedError as error:
                    elapsed = time.perf_counter() - call_started
                    data = error.response_data
                    usage_data = data.get("usage") or {}
                    cost = data.get("cost")

                    try:
                        accounting = finalize_reservation(
                            reservation["reservation_id"],
                            request_id,
                            model,
                            task,
                            usage_data,
                            cost,
                            int(elapsed * 1000),
                            status="truncated",
                        )
                        print(
                            f"Truncated response accounted: {accounting}",
                            flush=True,
                        )
                    except Exception as db_error:
                        print(
                            "CRITICAL: Truncated response accounting failed. "
                            f"Reservation {reservation['reservation_id']} "
                            f"remains unresolved: {db_error}",
                            flush=True,
                        )

                        raise HTTPException(
                            status_code=500,
                            detail=(
                                "Truncated model response could not be "
                                "accounted for. Further model calls stopped "
                                "to protect quota accounting."
                            ),
                        )

                    reason = "Model response was truncated"

                    attempts.append({
                        "model": model,
                        "status": "truncated",
                        "attempt": attempt_number,
                        "completion_budget": current_budget,
                        "usage": usage_data,
                    })

                    try:
                        record_attempt(
                            request_id,
                            model,
                            attempt_number,
                            "truncated",
                            reason,
                        )
                    except Exception as db_error:
                        print(
                            f"Attempt recording error: {db_error}",
                            flush=True,
                        )

                    # Retry only automatically budgeted requests.
                    next_budget = min(
                        current_budget * RETRY_TOKEN_MULTIPLIER,
                        MAX_RETRY_COMPLETION_TOKENS,
                    )

                    can_retry = (
                        not client_specified_budget
                        and retry_count < MAX_SAME_MODEL_RETRIES
                        and next_budget > current_budget
                    )

                    if can_retry:
                        retry_count += 1
                        current_budget = next_budget

                        print(
                            f"Retrying {model} with completion budget "
                            f"{current_budget}",
                            flush=True,
                        )
                        continue

                    # Retry exhausted or client explicitly set the limit.
                    break

                except Exception as error:
                    try:
                        released = release_reservation(
                            reservation["reservation_id"]
                        )

                        if not released:
                            print(
                                "Warning: reservation was not released: "
                                f"{reservation['reservation_id']}",
                                flush=True,
                            )
                    except Exception as db_error:
                        print(
                            "CRITICAL: Could not release reservation "
                            f"{reservation['reservation_id']}: {db_error}",
                            flush=True,
                        )

                    attempts.append({
                        "model": model,
                        "status": "failed",
                        "attempt": attempt_number,
                        "completion_budget": current_budget,
                        "error": str(error)[:300],
                    })

                    try:
                        record_attempt(
                            request_id,
                            model,
                            attempt_number,
                            "failed",
                            str(error)[:300],
                        )
                    except Exception as db_error:
                        print(
                            f"Database recording error: {db_error}",
                            flush=True,
                        )

                    # Ordinary API errors do not trigger same-model retries.
                    break

    raise HTTPException(
        status_code=502,
        detail={
            "message": "No eligible model succeeded",
            "request_id": request_id,
            "task": task,
            "attempts": attempts,
        },
    )
