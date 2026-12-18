import os

import psycopg
from psycopg.rows import dict_row


DB_CONFIG = {
    "host": "postgres",
    "port": 5432,
    "dbname": "ai_router",
    "user": "ai_router",
    "password": os.environ["POSTGRES_PASSWORD"],
    "connect_timeout": 5,
}


def get_connection():
    return psycopg.connect(**DB_CONFIG, row_factory=dict_row)


def register_models(models):
    with get_connection() as conn:
        with conn.cursor() as cur:
            for alias, api_model_id, provider in models:
                cur.execute(
                    """
                    INSERT INTO models (alias, api_model_id, provider)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (alias)
                    DO UPDATE SET
                        api_model_id = EXCLUDED.api_model_id,
                        provider = EXCLUDED.provider
                    """,
                    (alias, api_model_id, provider),
                )


def get_model_allocation(alias):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    a.id,
                    a.allocation_name,
                    a.allocated_tokens,
                    a.consumed_tokens,
                    a.estimated_consumed_tokens,
                    GREATEST(
                        a.consumed_tokens,
                        a.estimated_consumed_tokens
                    ) AS effective_consumed_tokens,
                    GREATEST(
                        0,
                        a.allocated_tokens - GREATEST(
                            a.consumed_tokens,
                            a.estimated_consumed_tokens
                        )
                    ) AS remaining_tokens,
                    a.balance_type
                FROM model_allocations a
                JOIN models m ON m.id = a.model_id
                WHERE m.alias = %s
                ORDER BY a.created_at DESC
                LIMIT 1
                """,
                (alias,),
            )
            return cur.fetchone()


def get_model_allocations():
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    a.allocation_name,
                    m.alias,
                    a.allocated_tokens,
                    a.consumed_tokens,
                    a.estimated_consumed_tokens,
                    GREATEST(
                        a.consumed_tokens,
                        a.estimated_consumed_tokens
                    ) AS effective_consumed_tokens,
                    GREATEST(
                        0,
                        a.allocated_tokens - GREATEST(
                            a.consumed_tokens,
                            a.estimated_consumed_tokens
                        )
                    ) AS remaining_tokens,
                    a.balance_type,
                    a.last_updated_at
                FROM model_allocations a
                LEFT JOIN models m ON m.id = a.model_id
                ORDER BY a.allocation_name
                """
            )
            return cur.fetchall()


def record_usage(
    request_id,
    alias,
    task_type,
    usage,
    reported_cost,
    status,
    latency_ms,
):
    usage = usage or {}

    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    total_tokens = int(
        usage.get("total_tokens")
        or prompt_tokens + completion_tokens
    )

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM models WHERE alias = %s",
                (alias,),
            )
            model = cur.fetchone()

            cur.execute(
                """
                INSERT INTO usage_records (
                    request_id,
                    model_id,
                    task_type,
                    prompt_tokens,
                    completion_tokens,
                    total_tokens,
                    reported_cost,
                    status,
                    latency_ms,
                    quota_tokens_estimated,
                    provider_usage_confirmed
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, FALSE)
                """,
                (
                    request_id,
                    model["id"] if model else None,
                    task_type,
                    prompt_tokens,
                    completion_tokens,
                    total_tokens,
                    reported_cost,
                    status,
                    latency_ms,
                    total_tokens,
                ),
            )

            # Only update the estimate when this model has a linked allocation.
            if model and total_tokens > 0:
                cur.execute(
                    """
                    UPDATE model_allocations
                    SET
                        estimated_consumed_tokens =
                            estimated_consumed_tokens + %s,
                        last_updated_at = NOW()
                    WHERE id = (
                        SELECT a.id
                        FROM model_allocations a
                        WHERE a.model_id = %s
                        ORDER BY a.created_at DESC
                        LIMIT 1
                    )
                    """,
                    (total_tokens, model["id"]),
                )


def record_attempt(request_id, alias, attempt_number, status, error=None):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM models WHERE alias = %s",
                (alias,),
            )
            model = cur.fetchone()

            cur.execute(
                """
                INSERT INTO routing_attempts (
                    request_id,
                    model_id,
                    attempt_number,
                    status,
                    error_message
                )
                VALUES (%s, %s, %s, %s, %s)
                """,
                (
                    request_id,
                    model["id"] if model else None,
                    attempt_number,
                    status,
                    error,
                ),
            )


def get_model_usage():
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    m.alias,
                    m.api_model_id,
                    COUNT(u.id) AS request_count,
                    COALESCE(SUM(u.prompt_tokens), 0) AS prompt_tokens,
                    COALESCE(SUM(u.completion_tokens), 0) AS completion_tokens,
                    COALESCE(SUM(u.total_tokens), 0) AS total_tokens
                FROM models m
                LEFT JOIN usage_records u ON u.model_id = m.id
                GROUP BY m.id
                ORDER BY total_tokens DESC
                """
            )
            return cur.fetchall()


def reserve_quota(request_id, alias, requested_tokens, reserve_percent=5.0):
    """
    Atomically reserve tokens for a model.

    Returns the reservation details when successful,
    or None when the model has insufficient quota.
    """
    requested_tokens = int(requested_tokens)

    if requested_tokens <= 0:
        raise ValueError("requested_tokens must be greater than zero")

    with get_connection() as conn:
        with conn.cursor() as cur:
            # Lock the latest allocation so concurrent requests
            # cannot reserve the same remaining quota.
            cur.execute(
                """
                SELECT
                    m.id AS model_id,
                    a.id AS allocation_id,
                    a.allocated_tokens,
                    GREATEST(
                        a.consumed_tokens,
                        a.estimated_consumed_tokens
                    ) AS effective_consumed_tokens
                FROM models m
                JOIN model_allocations a ON a.model_id = m.id
                WHERE m.alias = %s
                ORDER BY a.created_at DESC
                LIMIT 1
                FOR UPDATE OF a
                """,
                (alias,),
            )
            allocation = cur.fetchone()

            if not allocation:
                return None

            cur.execute(
                """
                SELECT COALESCE(SUM(reserved_tokens), 0) AS active_reserved
                FROM quota_reservations
                WHERE allocation_id = %s
                  AND status = 'reserved'
                """,
                (allocation["allocation_id"],),
            )
            active_reserved = cur.fetchone()["active_reserved"]

            allocated = allocation["allocated_tokens"]
            consumed = allocation["effective_consumed_tokens"]

            safety_reserve = int(allocated * reserve_percent / 100)

            available = (
                allocated
                - consumed
                - active_reserved
                - safety_reserve
            )

            if available < requested_tokens:
                return None

            cur.execute(
                """
                INSERT INTO quota_reservations (
                    request_id,
                    model_id,
                    allocation_id,
                    reserved_tokens
                )
                VALUES (%s, %s, %s, %s)
                RETURNING id
                """,
                (
                    request_id,
                    allocation["model_id"],
                    allocation["allocation_id"],
                    requested_tokens,
                ),
            )

            reservation = cur.fetchone()

            return {
                "reservation_id": reservation["id"],
                "model_id": allocation["model_id"],
                "allocation_id": allocation["allocation_id"],
                "reserved_tokens": requested_tokens,
                "available_before_reservation": available,
            }


def release_reservation(reservation_id):
    """Release a reservation after a failed model request."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE quota_reservations
                SET status = 'released',
                    completed_at = NOW()
                WHERE id = %s
                  AND status = 'reserved'
                RETURNING id
                """,
                (reservation_id,),
            )
            return cur.fetchone() is not None


def commit_reservation(reservation_id, actual_tokens):
    """
    Finalize a successful reservation.

    Actual token usage is recorded separately by record_usage().
    """
    actual_tokens = max(0, int(actual_tokens))

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE quota_reservations
                SET status = 'committed',
                    actual_tokens = %s,
                    completed_at = NOW()
                WHERE id = %s
                  AND status = 'reserved'
                RETURNING id
                """,
                (actual_tokens, reservation_id),
            )
            return cur.fetchone() is not None


def finalize_reservation(
    reservation_id,
    request_id,
    alias,
    task_type,
    usage,
    reported_cost,
    latency_ms,
    status="success",
):
    """
    Atomically:
    1. Lock the reservation.
    2. Record actual or conservatively estimated usage.
    3. Update the model allocation estimate.
    4. Mark the reservation committed.
    """
    usage = usage or {}

    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    reported_total = int(usage.get("total_tokens") or 0)

    actual_tokens = reported_total or prompt_tokens + completion_tokens
    provider_confirmed = actual_tokens > 0

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    r.id,
                    r.model_id,
                    r.allocation_id,
                    r.reserved_tokens,
                    r.status
                FROM quota_reservations r
                WHERE r.id = %s
                FOR UPDATE
                """,
                (reservation_id,),
            )
            reservation = cur.fetchone()

            if not reservation or reservation["status"] != "reserved":
                raise ValueError("Reservation is missing or no longer active")

            # If the provider does not report usage, conservatively
            # account for the entire reservation rather than zero tokens.
            quota_tokens = actual_tokens or reservation["reserved_tokens"]
            total_tokens = actual_tokens

            cur.execute(
                """
                INSERT INTO usage_records (
                    request_id,
                    model_id,
                    task_type,
                    prompt_tokens,
                    completion_tokens,
                    total_tokens,
                    reported_cost,
                    status,
                    latency_ms,
                    quota_tokens_estimated,
                    provider_usage_confirmed
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    request_id,
                    reservation["model_id"],
                    task_type,
                    prompt_tokens,
                    completion_tokens,
                    total_tokens,
                    reported_cost,
                    status,
                    latency_ms,
                    quota_tokens,
                    provider_confirmed,
                ),
            )

            cur.execute(
                """
                UPDATE model_allocations
                SET
                    estimated_consumed_tokens =
                        estimated_consumed_tokens + %s,
                    last_updated_at = NOW()
                WHERE id = %s
                """,
                (quota_tokens, reservation["allocation_id"]),
            )

            cur.execute(
                """
                UPDATE quota_reservations
                SET status = 'committed',
                    actual_tokens = %s,
                    completed_at = NOW()
                WHERE id = %s
                """,
                (quota_tokens, reservation_id),
            )

            return {
                "actual_tokens": actual_tokens,
                "quota_tokens_recorded": quota_tokens,
                "provider_usage_confirmed": provider_confirmed,
            }


def get_routing_activity(limit=100):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    ra.request_id::text AS request_id,
                    ra.attempt_number,
                    COALESCE(m.alias, 'unknown') AS model,
                    ra.status,
                    ra.error_message,
                    ra.created_at
                FROM routing_attempts ra
                LEFT JOIN models m ON ra.model_id = m.id
                ORDER BY ra.created_at DESC
                LIMIT %s
                """,
                (limit,),
            )
            return cur.fetchall()


# ============================================================
# Conversation and message storage
# ============================================================

import uuid
from psycopg.types.json import Jsonb


def create_conversation(title="New chat"):
    conversation_id = uuid.uuid4()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO conversations (id, title)
                VALUES (%s, %s)
                RETURNING *
                """,
                (conversation_id, title[:200]),
            )
            return cur.fetchone()


def list_conversations(limit=100):
    limit = max(1, min(int(limit), 500))

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    c.id,
                    c.title,
                    c.created_at,
                    c.updated_at,
                    c.last_message_at,
                    COUNT(m.id) AS message_count
                FROM conversations c
                LEFT JOIN messages m ON m.conversation_id = c.id
                GROUP BY c.id
                ORDER BY c.last_message_at DESC
                LIMIT %s
                """,
                (limit,),
            )
            return cur.fetchall()


def get_conversation(conversation_id):
    conversation_id = uuid.UUID(str(conversation_id))

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT *
                FROM conversations
                WHERE id = %s
                """,
                (conversation_id,),
            )
            return cur.fetchone()


def get_conversation_messages(conversation_id, limit=500):
    conversation_id = uuid.UUID(str(conversation_id))
    limit = max(1, min(int(limit), 2000))

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    id,
                    conversation_id,
                    role,
                    content,
                    model,
                    request_id,
                    metadata,
                    status,
                    created_at
                FROM messages
                WHERE conversation_id = %s
                ORDER BY created_at ASC, id ASC
                LIMIT %s
                """,
                (conversation_id, limit),
            )
            return cur.fetchall()


def save_message(
    conversation_id,
    role,
    content,
    model=None,
    request_id=None,
    metadata=None,
    status="completed",
):
    conversation_id = uuid.UUID(str(conversation_id))

    allowed_roles = {"system", "user", "assistant", "tool"}
    if role not in allowed_roles:
        raise ValueError(f"Unsupported message role: {role}")

    message_id = uuid.uuid4()

    if request_id:
        request_id = uuid.UUID(str(request_id))

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO messages (
                    id,
                    conversation_id,
                    role,
                    content,
                    model,
                    request_id,
                    metadata,
                    status
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING *
                """,
                (
                    message_id,
                    conversation_id,
                    role,
                    content or "",
                    model,
                    request_id,
                    Jsonb(metadata or {}),
                    status,
                ),
            )

            message = cur.fetchone()

            cur.execute(
                """
                UPDATE conversations
                SET
                    updated_at = NOW(),
                    last_message_at = NOW()
                WHERE id = %s
                """,
                (conversation_id,),
            )

            return message


def rename_conversation(conversation_id, title):
    conversation_id = uuid.UUID(str(conversation_id))
    title = (title or "").strip()

    if not title:
        raise ValueError("Conversation title cannot be empty")

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE conversations
                SET title = %s,
                    updated_at = NOW()
                WHERE id = %s
                RETURNING *
                """,
                (title[:200], conversation_id),
            )
            return cur.fetchone()


def delete_conversation(conversation_id):
    conversation_id = uuid.UUID(str(conversation_id))

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM conversations
                WHERE id = %s
                RETURNING id
                """,
                (conversation_id,),
            )
            return cur.fetchone() is not None
