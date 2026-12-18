from app.database import get_connection


def get_dashboard_overview():
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT
                    COUNT(*) AS total_models,
                    COUNT(*) FILTER (WHERE enabled = TRUE) AS enabled_models
                FROM models
            """)
            model_stats = cur.fetchone()

            cur.execute("""
                SELECT
                    COUNT(*) AS total_allocations,
                    COUNT(*) FILTER (
                        WHERE model_id IS NOT NULL
                    ) AS mapped_allocations,
                    COUNT(*) FILTER (
                        WHERE model_id IS NULL
                    ) AS unmapped_allocations,

                    COALESCE(SUM(allocated_tokens), 0)
                        AS total_allocated,

                    COALESCE(SUM(
                        GREATEST(consumed_tokens, estimated_consumed_tokens)
                    ), 0) AS total_consumed,

                    COALESCE(SUM(allocated_tokens) FILTER (
                        WHERE model_id IS NOT NULL
                    ), 0) AS mapped_allocated,

                    COALESCE(SUM(
                        GREATEST(consumed_tokens, estimated_consumed_tokens)
                    ) FILTER (
                        WHERE model_id IS NOT NULL
                    ), 0) AS mapped_consumed,

                    COALESCE(SUM(allocated_tokens) FILTER (
                        WHERE model_id IS NULL
                    ), 0) AS unmapped_allocated

                FROM model_allocations
            """)
            allocation_stats = cur.fetchone()

            cur.execute("""
                SELECT
                    COALESCE(SUM(r.active_reserved), 0)
                        AS active_reserved
                FROM model_allocations a
                LEFT JOIN LATERAL (
                    SELECT SUM(reserved_tokens) AS active_reserved
                    FROM quota_reservations
                    WHERE allocation_id = a.id
                      AND status = 'reserved'
                ) r ON TRUE
                WHERE a.model_id IS NOT NULL
            """)
            reservation_stats = cur.fetchone()

            cur.execute("""
                SELECT
                    COUNT(*) AS total_requests,
                    COUNT(*) FILTER (
                        WHERE status = 'success'
                    ) AS successful_requests,
                    COALESCE(SUM(total_tokens), 0) AS total_usage,
                    COALESCE(SUM(reported_cost), 0) AS reported_cost
                FROM usage_records
            """)
            usage_stats = cur.fetchone()

    total_allocated = int(allocation_stats["total_allocated"])
    total_consumed = int(allocation_stats["total_consumed"])
    mapped_allocated = int(allocation_stats["mapped_allocated"])
    mapped_consumed = int(allocation_stats["mapped_consumed"])
    unmapped_allocated = int(allocation_stats["unmapped_allocated"])
    active_reserved = int(reservation_stats["active_reserved"] or 0)

    mapped_safety_reserve = int(mapped_allocated * 0.05)

    mapped_remaining = max(0, mapped_allocated - mapped_consumed)
    mapped_available = max(
        0,
        mapped_remaining - active_reserved - mapped_safety_reserve
    )

    return {
        "models": {
            "total": int(model_stats["total_models"]),
            "enabled": int(model_stats["enabled_models"]),
        },
        "allocations": {
            "total": int(allocation_stats["total_allocations"]),
            "mapped": int(allocation_stats["mapped_allocations"]),
            "unmapped": int(allocation_stats["unmapped_allocations"]),
        },
        "tokens": {
            "total_pool": {
                "allocated": total_allocated,
                "consumed_estimated": total_consumed,
                "remaining_estimated": max(
                    0, total_allocated - total_consumed
                ),
                "unmapped_allocated": unmapped_allocated,
            },
            "router_managed": {
                "allocated": mapped_allocated,
                "consumed_estimated": mapped_consumed,
                "remaining_before_reservations": mapped_remaining,
                "active_reserved": active_reserved,
                "safety_reserve": mapped_safety_reserve,
                "available": mapped_available,
            },
        },
        "usage": {
            "total_requests": int(usage_stats["total_requests"]),
            "successful_requests": int(
                usage_stats["successful_requests"]
            ),
            "total_reported_tokens": int(usage_stats["total_usage"]),
            "reported_cost": float(usage_stats["reported_cost"]),
        },
        "accounting_note": (
            "Balances are local estimates based on imported allocation "
            "snapshots and recorded API usage, not live provider balances. "
            "Router-managed quota includes only mapped allocations. "
            "Unmapped allocations are excluded from router availability. "
            "The safety reserve is calculated at 5%."
        ),
    }


def get_allocation_details():
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT
                    a.id,
                    a.allocation_name,
                    m.alias,
                    m.api_model_id,
                    m.enabled,
                    a.allocated_tokens,
                    a.consumed_tokens,
                    a.estimated_consumed_tokens,
                    GREATEST(
                        a.consumed_tokens,
                        a.estimated_consumed_tokens
                    ) AS effective_consumed_tokens,
                    a.balance_type,
                    a.period_start,
                    a.period_end,
                    a.last_updated_at,
                    COALESCE(r.active_reserved, 0) AS active_reserved
                FROM model_allocations a
                LEFT JOIN models m ON m.id = a.model_id
                LEFT JOIN LATERAL (
                    SELECT SUM(reserved_tokens) AS active_reserved
                    FROM quota_reservations
                    WHERE allocation_id = a.id
                      AND status = 'reserved'
                ) r ON TRUE
                ORDER BY a.allocated_tokens DESC
            """)

            rows = cur.fetchall()

    results = []

    for row in rows:
        allocated = int(row["allocated_tokens"])
        consumed = int(row["effective_consumed_tokens"])
        reserved = int(row["active_reserved"] or 0)

        safety_reserve = int(allocated * 0.05)

        remaining = max(0, allocated - consumed)
        available = max(0, remaining - reserved - safety_reserve)

        results.append({
            "allocation_id": row["id"],
            "allocation_name": row["allocation_name"],
            "alias": row["alias"],
            "api_model_id": row["api_model_id"],
            "mapping_status": (
                "unmapped" if row["alias"] is None else "mapped"
            ),
            "enabled": row["enabled"],
            "allocated_tokens": allocated,
            "consumed_tokens": consumed,
            "active_reserved_tokens": reserved,
            "safety_reserve_tokens": safety_reserve,
            "remaining_tokens": remaining,
            "available_tokens": available,
            "consumed_percentage": round(
                consumed / allocated * 100, 4
            ) if allocated else 0,
            "balance_type": row["balance_type"],
            "period_start": row["period_start"],
            "period_end": row["period_end"],
            "last_updated_at": row["last_updated_at"],
        })

    return results
