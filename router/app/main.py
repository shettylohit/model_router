import json
import os
import time
import uuid

import httpx
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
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
    create_conversation,
    list_conversations,
    get_conversation,
    get_conversation_messages,
    rename_conversation,
    delete_conversation,
    save_message,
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




# ============================================================
# Conversation API
# ============================================================

@app.post("/v1/conversations")
async def create_chat(
    payload: dict | None = None,
    authorization: str | None = Header(default=None),
):
    verify_auth(authorization)

    payload = payload or {}
    title = payload.get("title", "New chat")

    try:
        conversation = create_conversation(title)
        return {
            "id": str(conversation["id"]),
            "title": conversation["title"],
            "created_at": conversation["created_at"],
            "updated_at": conversation["updated_at"],
            "last_message_at": conversation["last_message_at"],
        }
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Could not create conversation",
        )


@app.get("/v1/conversations")
async def get_chats(
    limit: int = 100,
    authorization: str | None = Header(default=None),
):
    verify_auth(authorization)

    try:
        conversations = list_conversations(limit)
        return {
            "conversations": [
                {
                    **row,
                    "id": str(row["id"]),
                }
                for row in conversations
            ]
        }
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Could not list conversations",
        )


@app.get("/v1/conversations/{conversation_id}")
async def get_chat(
    conversation_id: str,
    authorization: str | None = Header(default=None),
):
    verify_auth(authorization)

    try:
        conversation = get_conversation(conversation_id)

        if not conversation:
            raise HTTPException(
                status_code=404,
                detail="Conversation not found",
            )

        messages = get_conversation_messages(conversation_id)

        return {
            "conversation": {
                **conversation,
                "id": str(conversation["id"]),
            },
            "messages": [
                {
                    **message,
                    "id": str(message["id"]),
                    "conversation_id": str(message["conversation_id"]),
                    "request_id": (
                        str(message["request_id"])
                        if message["request_id"] else None
                    ),
                }
                for message in messages
            ],
        }
    except HTTPException:
        raise
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Invalid conversation ID",
        )
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Could not retrieve conversation",
        )


@app.patch("/v1/conversations/{conversation_id}")
async def update_chat(
    conversation_id: str,
    payload: dict,
    authorization: str | None = Header(default=None),
):
    verify_auth(authorization)

    try:
        conversation = rename_conversation(
            conversation_id,
            payload.get("title"),
        )

        if not conversation:
            raise HTTPException(
                status_code=404,
                detail="Conversation not found",
            )

        return {
            "id": str(conversation["id"]),
            "title": conversation["title"],
            "updated_at": conversation["updated_at"],
        }
    except HTTPException:
        raise
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Could not rename conversation",
        )


@app.delete("/v1/conversations/{conversation_id}")
async def remove_chat(
    conversation_id: str,
    authorization: str | None = Header(default=None),
):
    verify_auth(authorization)

    try:
        deleted = delete_conversation(conversation_id)

        if not deleted:
            raise HTTPException(
                status_code=404,
                detail="Conversation not found",
            )

        return {
            "deleted": True,
            "conversation_id": conversation_id,
        }
    except HTTPException:
        raise
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Invalid conversation ID",
        )
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Could not delete conversation",
        )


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


async def open_streaming_model(client, model, payload):
    """Open and validate an upstream SSE response before sending headers."""
    request_payload = dict(payload)
    request_payload["model"] = model
    request_payload["stream"] = True
    request_payload["stream_options"] = {"include_usage": True}

    completion_budget = int(
        request_payload.get("max_completion_tokens")
        or request_payload.get("max_tokens")
        or DEFAULT_MAX_COMPLETION_TOKENS
    )
    if request_payload.get("max_completion_tokens") is not None:
        request_payload["max_completion_tokens"] = completion_budget
    else:
        request_payload["max_tokens"] = completion_budget

    request = client.build_request(
        "POST",
        f"{LITELLM_URL}/v1/chat/completions",
        json=request_payload,
        headers={
            "Authorization": f"Bearer {LITELLM_KEY}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        },
    )
    response = await client.send(request, stream=True)
    if response.status_code < 200 or response.status_code >= 300:
        body = (await response.aread()).decode("utf-8", errors="replace")
        status = response.status_code
        await response.aclose()
        raise RuntimeError(f"Upstream returned HTTP {status}: {body[:500]}")
    return response


def _record_stream_attempt(request_id, model, attempt_number, status, error=None):
    try:
        record_attempt(request_id, model, attempt_number, status, error)
    except Exception as db_error:
        print(f"Streaming attempt recording error: {db_error}", flush=True)


async def stream_chat_completion(
    *, payload, request_id, conversation_id, candidates, task, mode,
    classification, completion_budget, client_specified_budget,
):
    """Stream a model response and retry completed truncations on that model."""
    attempts = []
    attempt_number = 0

    for model in candidates:
        attempt_number += 1
        current_budget = completion_budget
        retry_count = 0

        attempt_payload = dict(payload)
        if attempt_payload.get("max_completion_tokens") is not None:
            attempt_payload["max_completion_tokens"] = current_budget
        else:
            attempt_payload["max_tokens"] = current_budget

        reserved_tokens = estimate_reservation_tokens(
            attempt_payload, current_budget
        )

        try:
            reservation = reserve_quota(
                request_id, model, reserved_tokens, MIN_REMAINING_PERCENT
            )
        except Exception as error:
            reservation = None
            reason = f"Could not reserve quota: {error}"
        else:
            reason = "Insufficient available quota or no linked allocation"

        if not reservation:
            attempts.append({
                "model": model,
                "status": "skipped",
                "reason": reason,
            })
            _record_stream_attempt(
                request_id, model, attempt_number, "skipped", reason[:300]
            )
            continue

        client = httpx.AsyncClient(timeout=TIMEOUT)
        started = time.perf_counter()

        try:
            upstream = await open_streaming_model(
                client, model, attempt_payload
            )
        except Exception as error:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            try:
                finalize_reservation(
                    reservation["reservation_id"], request_id, model, task,
                    {}, None, elapsed_ms, status="failed",
                )
            except Exception as db_error:
                await client.aclose()
                raise HTTPException(
                    status_code=500,
                    detail=(
                        "Streaming failure could not be accounted for: "
                        f"{db_error}"
                    ),
                )

            attempts.append({
                "model": model,
                "status": "failed",
                "error": str(error)[:300],
            })
            _record_stream_attempt(
                request_id, model, attempt_number, "failed", str(error)[:300]
            )
            await client.aclose()
            continue

        headers = {
            "X-Router-Request-ID": request_id,
            **(
                {"X-Router-Conversation-ID": str(conversation_id)}
                if conversation_id else {}
            ),
            "X-Router-Completion-Budget": str(completion_budget),
            "X-Router-Attempt-Count": str(attempt_number),
            "X-Router-Same-Model-Retries": "0",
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

        async def event_generator():
            nonlocal upstream, client, reservation, started
            nonlocal attempt_number, current_budget, retry_count

            pending_reset_event = None

            while True:
                # Capture resources belonging to this attempt. A retry may
                # replace upstream/client before the finally block executes.
                attempt_upstream = upstream
                attempt_client = client

                usage_data = {}
                reported_cost = None
                assistant_parts = []
                finish_reason = None
                saw_done = False
                provider_error = None
                accounting_done = False

                def settle(status):
                    nonlocal accounting_done
                    if accounting_done:
                        return

                    elapsed_ms = int((time.perf_counter() - started) * 1000)
                    finalize_reservation(
                        reservation["reservation_id"],
                        request_id,
                        model,
                        task,
                        usage_data,
                        reported_cost,
                        elapsed_ms,
                        status=status,
                    )
                    accounting_done = True

                final_status = "interrupted"

                try:
                    # Emit reset under the new attempt's cleanup handler.
                    if pending_reset_event is not None:
                        yield f"data: {json.dumps(pending_reset_event)}\n\n"
                        pending_reset_event = None

                    async for line in upstream.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue

                        raw = line[5:].strip()

                        if raw == "[DONE]":
                            saw_done = True
                            break

                        try:
                            chunk = json.loads(raw)
                        except json.JSONDecodeError:
                            continue

                        if chunk.get("usage"):
                            usage_data = chunk["usage"]

                        if chunk.get("error"):
                            provider_error = str(chunk["error"])[:500]

                        choices = chunk.get("choices") or []
                        if choices:
                            choice = choices[0]
                            if choice.get("finish_reason") is not None:
                                finish_reason = choice["finish_reason"]

                            delta = choice.get("delta") or {}
                            content = delta.get("content")
                            if isinstance(content, str):
                                assistant_parts.append(content)

                        yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"

                    complete = (
                        saw_done
                        and finish_reason in ("stop", "length")
                        and not provider_error
                    )

                    if complete and finish_reason == "length":
                        final_status = "truncated"
                    elif complete:
                        final_status = "success"
                    else:
                        final_status = "interrupted"

                    try:
                        settle(final_status)
                    except Exception as db_error:
                        print(
                            f"CRITICAL: streaming accounting failed "
                            f"({request_id}): {db_error}",
                            flush=True,
                        )
                        error_chunk = {
                            "error": {
                                "message": (
                                    "The response could not be accounted for. "
                                    "Further model calls were stopped."
                                ),
                                "type": "stream_accounting_error",
                                "request_id": request_id,
                            }
                        }
                        yield f"data: {json.dumps(error_chunk)}\n\n"
                        return

                    _record_stream_attempt(
                        request_id,
                        model,
                        attempt_number,
                        final_status,
                        provider_error or (
                            None if complete
                            else "Upstream stream ended before completion"
                        ),
                    )

                    if final_status == "truncated":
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
                            retry_payload = dict(payload)
                            if retry_payload.get("max_completion_tokens") is not None:
                                retry_payload["max_completion_tokens"] = next_budget
                            else:
                                retry_payload["max_tokens"] = next_budget

                            retry_reserved_tokens = estimate_reservation_tokens(
                                retry_payload, next_budget
                            )

                            try:
                                retry_reservation = reserve_quota(
                                    request_id,
                                    model,
                                    retry_reserved_tokens,
                                    MIN_REMAINING_PERCENT,
                                )
                            except Exception as error:
                                retry_reservation = None
                                retry_reason = str(error)
                            else:
                                retry_reason = (
                                    "Insufficient available quota for retry"
                                )

                            if retry_reservation:
                                retry_client = httpx.AsyncClient(timeout=TIMEOUT)
                                retry_started = time.perf_counter()

                                try:
                                    retry_upstream = await open_streaming_model(
                                        retry_client, model, retry_payload
                                    )
                                except Exception as error:
                                    elapsed_ms = int(
                                        (time.perf_counter() - retry_started)
                                        * 1000
                                    )
                                    try:
                                        finalize_reservation(
                                            retry_reservation["reservation_id"],
                                            request_id,
                                            model,
                                            task,
                                            {},
                                            None,
                                            elapsed_ms,
                                            status="failed",
                                        )
                                    except Exception as db_error:
                                        print(
                                            "CRITICAL: retry reservation "
                                            f"accounting failed: {db_error}",
                                            flush=True,
                                        )
                                        error_type = "stream_accounting_error"
                                        error_message = (
                                            "The retry could not be accounted "
                                            "for safely."
                                        )
                                    else:
                                        error_type = "stream_retry_failed"
                                        error_message = (
                                            "The retry stream could not start: "
                                            f"{str(error)[:250]}"
                                        )

                                    _record_stream_attempt(
                                        request_id,
                                        model,
                                        attempt_number + 1,
                                        "failed",
                                        str(error)[:300],
                                    )
                                    await retry_client.aclose()

                                    error_chunk = {
                                        "error": {
                                            "message": error_message,
                                            "type": error_type,
                                            "request_id": request_id,
                                        }
                                    }
                                    yield f"data: {json.dumps(error_chunk)}\n\n"
                                    return

                                # The next iteration emits reset under the
                                # retry attempt's cleanup handler.
                                retry_count += 1
                                attempt_number += 1
                                current_budget = next_budget
                                reservation = retry_reservation
                                client = retry_client
                                upstream = retry_upstream
                                started = retry_started

                                pending_reset_event = {
                                    "type": "stream_reset",
                                    "attempt": attempt_number,
                                    "retry": retry_count,
                                    "completion_budget": current_budget,
                                    "model": model,
                                }
                                continue

                            print(
                                f"Streaming retry skipped for {model}: "
                                f"{retry_reason}",
                                flush=True,
                            )

                        error_chunk = {
                            "error": {
                                "message": (
                                    "The model response reached its token "
                                    "limit and no further retry was available."
                                ),
                                "type": "stream_truncated",
                                "request_id": request_id,
                            }
                        }
                        yield f"data: {json.dumps(error_chunk)}\n\n"
                        yield "data: [DONE]\n\n"
                        return

                    if final_status == "success":
                        if conversation_id and assistant_parts:
                            try:
                                save_message(
                                    conversation_id=conversation_id,
                                    role="assistant",
                                    content="".join(assistant_parts),
                                    model=model,
                                    request_id=request_id,
                                    metadata={
                                        "task": task,
                                        "mode": mode,
                                        "intent": classification["intent"],
                                    },
                                )
                            except Exception as db_error:
                                print(
                                    "CRITICAL: streamed assistant message "
                                    f"could not be saved: {db_error}",
                                    flush=True,
                                )

                        yield "data: [DONE]\n\n"
                        return

                    if provider_error:
                        error_chunk = {
                            "error": {
                                "message": provider_error,
                                "type": "upstream_stream_error",
                                "request_id": request_id,
                            }
                        }
                    else:
                        error_chunk = {
                            "error": {
                                "message": (
                                    "The upstream stream ended before completion."
                                ),
                                "type": "stream_interrupted",
                                "request_id": request_id,
                            }
                        }

                    yield f"data: {json.dumps(error_chunk)}\n\n"
                    return

                except GeneratorExit:
                    raise
                except Exception as error:
                    print(
                        f"Streaming execution error ({request_id}): {error}",
                        flush=True,
                    )
                    try:
                        settle("interrupted")
                    except Exception as db_error:
                        print(
                            "CRITICAL: interrupted stream accounting failed: "
                            f"{db_error}",
                            flush=True,
                        )

                    _record_stream_attempt(
                        request_id,
                        model,
                        attempt_number,
                        "interrupted",
                        str(error)[:300],
                    )
                    error_chunk = {
                        "error": {
                            "message": "The stream was interrupted.",
                            "type": "stream_interrupted",
                            "request_id": request_id,
                        }
                    }
                    yield f"data: {json.dumps(error_chunk)}\n\n"
                    return
                finally:
                    if not accounting_done:
                        try:
                            settle("interrupted")
                            _record_stream_attempt(
                                request_id,
                                model,
                                attempt_number,
                                "interrupted",
                                "Client disconnected or stream cancelled",
                            )
                        except Exception as db_error:
                            print(
                                "CRITICAL: streaming cleanup accounting "
                                f"failed: {db_error}",
                                flush=True,
                            )

                    await attempt_upstream.aclose()
                    await attempt_client.aclose()

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                **headers,
                "Cache-Control": "no-cache, no-transform",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    raise HTTPException(
        status_code=502,
        detail={
            "message": "No eligible model could establish a streaming connection",
            "request_id": request_id,
            "task": task,
            "attempts": attempts,
        },
    )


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

    streaming_requested = bool(payload.get("stream", False))

    # Keep conversation metadata out of the provider request.
    payload = dict(payload)
    conversation_id = payload.pop("conversation_id", None)

    messages = payload.get("messages")

    if not isinstance(messages, list) or not messages:
        raise HTTPException(
            status_code=400,
            detail="A non-empty messages array is required",
        )

    new_user_message = None

    if conversation_id:
        try:
            conversation = get_conversation(conversation_id)
            if not conversation:
                raise HTTPException(
                    status_code=404,
                    detail="Conversation not found",
                )

            new_user_message = messages[-1]

            if (
                not isinstance(new_user_message, dict)
                or new_user_message.get("role") != "user"
            ):
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "For conversation requests, the final message "
                        "must be a new user message."
                    ),
                )

            # Preserve request-level system instructions, then rebuild
            # the conversation from trusted server-side history.
            system_messages = [
                message
                for message in messages[:-1]
                if isinstance(message, dict)
                and message.get("role") == "system"
            ]

            stored_messages = get_conversation_messages(
                conversation_id,
                limit=2000,
            )

            history = [
                {
                    "role": row["role"],
                    "content": row["content"],
                }
                for row in stored_messages
                if row["role"] in ("user", "assistant", "system")
            ]

            messages = system_messages + history + [new_user_message]
            payload["messages"] = messages

        except HTTPException:
            raise
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="Invalid conversation ID",
            )
        except Exception:
            raise HTTPException(
                status_code=500,
                detail="Could not load conversation history",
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

    # Persist the new user message once, before model attempts.
    # Retries and fallback models must not duplicate this message.
    if conversation_id:
        try:
            user_content = new_user_message.get("content", "")
            if not isinstance(user_content, str):
                user_content = json.dumps(
                    user_content,
                    ensure_ascii=False,
                    default=str,
                )

            save_message(
                conversation_id=conversation_id,
                role="user",
                content=user_content,
                request_id=request_id,
                metadata={"source": "chat_api"},
            )
        except Exception:
            raise HTTPException(
                status_code=500,
                detail="Could not save user message",
            )

    if streaming_requested:
        return await stream_chat_completion(
            payload=payload,
            request_id=request_id,
            conversation_id=conversation_id,
            candidates=candidates,
            task=task,
            mode=mode,
            classification=classification,
            completion_budget=completion_budget,
            client_specified_budget=client_specified_budget,
        )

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

                    # Save the assistant response only after successful
                    # provider execution and quota finalization.
                    if conversation_id:
                        try:
                            assistant_content = (
                                data["choices"][0]["message"]["content"]
                            )

                            save_message(
                                conversation_id=conversation_id,
                                role="assistant",
                                content=assistant_content,
                                model=model,
                                request_id=request_id,
                                metadata={
                                    "task": task,
                                    "mode": mode,
                                    "intent": classification["intent"],
                                },
                            )
                        except Exception as db_error:
                            # Do not discard a successful, already-accounted
                            # model response because chat-history storage failed.
                            print(
                                "CRITICAL: Assistant response succeeded "
                                f"but could not be saved: {db_error}",
                                flush=True,
                            )

                    response_headers = {
                        "X-Router-Request-ID": request_id,
                        **(
                            {"X-Router-Conversation-ID": str(conversation_id)}
                            if conversation_id else {}
                        ),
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
