import os


class TokenBudgetError(ValueError):
    """Invalid token-budget configuration or request."""


DEFAULT_BUDGETS = {
    "low": int(os.getenv("TOKEN_BUDGET_LOW", "512")),
    "medium": int(os.getenv("TOKEN_BUDGET_MEDIUM", "1024")),
    "high": int(os.getenv("TOKEN_BUDGET_HIGH", "2048")),
    "expert": int(os.getenv("TOKEN_BUDGET_EXPERT", "4096")),
}

DEFAULT_MANUAL_BUDGET = int(
    os.getenv("DEFAULT_MAX_COMPLETION_TOKENS", "2048")
)


def get_completion_budget(payload, classification=None):
    """
    Determine the completion-token budget.

    Priority:
    1. Explicit max_completion_tokens.
    2. Explicit max_tokens.
    3. Complexity-based budget.
    4. Manual/unknown default.
    """

    if not isinstance(payload, dict):
        raise TokenBudgetError("Invalid request payload")

    explicit_budget = None

    if payload.get("max_completion_tokens") is not None:
        explicit_budget = payload["max_completion_tokens"]
    elif payload.get("max_tokens") is not None:
        explicit_budget = payload["max_tokens"]

    if explicit_budget is not None:
        if isinstance(explicit_budget, bool):
            raise TokenBudgetError("Invalid token limit")

        try:
            budget = int(explicit_budget)
        except (TypeError, ValueError, OverflowError):
            raise TokenBudgetError("Invalid token limit")

        if budget <= 0:
            raise TokenBudgetError(
                "Token limit must be greater than zero"
            )

        return budget

    complexity = (
        classification.get("complexity")
        if isinstance(classification, dict)
        else None
    )

    budget = DEFAULT_BUDGETS.get(
        complexity,
        DEFAULT_MANUAL_BUDGET,
    )

    if budget <= 0:
        raise TokenBudgetError(
            "Configured token budget must be greater than zero"
        )

    return budget
