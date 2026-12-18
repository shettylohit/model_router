from app.database import get_connection

# These are user-provided starting balance snapshots.
# They are not live provider balance readings.

ALLOCATIONS = [
    ("Amazon - Ergo 1.0", 5991682, "ergo-1"),

    ("MiniMax - MiniMax M4", 5932359, None),

    ("Anthropic - Claude Fable 5", 374480, None),
    ("Anthropic - Claude Fable 5.1", 374480, None),
    ("Anthropic - Claude Fable 5.2", 468100, None),
    ("Anthropic - Claude Haiku 4.5", 3744801, None),
    ("Anthropic - Claude Haiku 5.5", 37448017, None),
    ("Anthropic - Claude Opus 5", 748960, None),
    ("Anthropic - Claude Opus 5.5", 936200, None),
    ("Anthropic - Claude Sonnet 5", 1872400, None),
    ("Anthropic - Claude Sonnet 5.5", 1872400, "claude-sonnet"),

    ("DeepSeek - DeepSeek V3.2", 10699433, None),
    ("DeepSeek - DeepSeek V4 Flash", 95106074, "deepseek-flash"),
    ("DeepSeek - DeepSeek V4 Pro", 4539153, None),

    ("Google - Gemini 3 Flash Preview", 6307034, None),
    ("Google - Gemini 3.1 Flash Lite", 12614068, "gemini-flash-lite"),
    ("Google - Gemini 3.1 Pro Preview", 1576758, None),
    ("Google - Gemini 3.5 Flash", 2102344, None),
    ("Google - Gemini 3.8 Flash", 4993068, None),
    ("Google - Gemini 4 Argon", 936200, None),
    ("Google - Gemini 4 Carbon", 936200, None),
    ("Google - Gemini 4 Hydrogen", 2496534, None),
    ("Google - Gemini 4 Neon", 1248267, None),

    ("MiniMax - MiniMax M2.5", 15363289, None),
    ("MiniMax - MiniMax M3", 15363289, None),

    ("Moonshot AI - Kimi K3", 1248267, None),
    ("Moonshot AI - Kimi K3.1 Pro", 1872400, None),

    ("OpenAI - GPT 5.4", 1261406, None),
    ("OpenAI - GPT 5.4 Mini", 4204689, "gpt-mini"),
    ("OpenAI - GPT 5.5", 630703, None),
    ("OpenAI - GPT 5.6 Sol", 630703, None),
    ("OpenAI - GPT 6 Astra", 374480, None),
    ("OpenAI - GPT 6 Luna", 37448017, "gpt-premium"),
    ("OpenAI - GPT 6 Sol", 1872400, None),
    ("OpenAI - GPT 6.1 Sol", 1872400, None),
    ("OpenAI - GPT 6.2 Astra", 468100, None),
    ("OpenAI - GPT 6.2 Sol", 1872400, None),
    ("OpenAI - GPT OSS 120B", 30726578, None),

    ("Qwen - Qwen 3.7 Plus", 14403083, None),
    ("Qwen - Qwen 3.8 Flash", 38163584, "qwen-flash"),

    ("Tencent - Hy4", 7186857, None),
    ("Tencent - Hy4 Flash", 65626316, None),

    ("TypeSafe - Jev 1.13.0", 1426591123, None),
    ("TypeSafe - Jev 1.14.0", 1426591123, None),

    ("xAI - Grok 4.3", 6847637, None),
    ("xAI - Grok 4.7", 2995841, None),

    ("Xiaomi - MiMo V2.6 Flash", 61139619, None),
    ("Xiaomi - MiMo V2.6 Pro", 19709482, None),

    ("ZAI - GLM 5.3 Flash", 36313228, None),
]


def import_allocations():
    with get_connection() as conn:
        with conn.cursor() as cur:
            for name, tokens, alias in ALLOCATIONS:
                model_id = None

                if alias:
                    cur.execute(
                        "SELECT id FROM models WHERE alias = %s",
                        (alias,),
                    )
                    model = cur.fetchone()

                    if model:
                        model_id = model["id"]

                cur.execute(
                    """
                    INSERT INTO model_allocations (
                        allocation_name,
                        model_id,
                        allocated_tokens,
                        consumed_tokens,
                        period_start,
                        period_end,
                        source
                    )
                    VALUES (%s, %s, %s, 0, NULL, NULL, 'user_snapshot')
                    ON CONFLICT (allocation_name)
                    DO UPDATE SET
                        model_id = EXCLUDED.model_id,
                        allocated_tokens = EXCLUDED.allocated_tokens,
                        source = EXCLUDED.source
                    """,
                    (name, model_id, tokens),
                )

    print(f"Imported {len(ALLOCATIONS)} allocation snapshots.")


if __name__ == "__main__":
    import_allocations()
