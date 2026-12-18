from app.token_budget import TokenBudgetError

from app.token_budget import get_completion_budget


TESTS = [
    (
        "Low complexity",
        {},
        {"complexity": "low"},
        512,
    ),
    (
        "Medium complexity",
        {},
        {"complexity": "medium"},
        1024,
    ),
    (
        "High complexity",
        {},
        {"complexity": "high"},
        2048,
    ),
    (
        "Expert complexity",
        {},
        {"complexity": "expert"},
        4096,
    ),
    (
        "Unknown complexity uses manual default",
        {},
        {"complexity": "unknown"},
        2048,
    ),
    (
        "Missing classification uses manual default",
        {},
        None,
        2048,
    ),
    (
        "Explicit max_tokens takes priority",
        {"max_tokens": 100},
        {"complexity": "low"},
        100,
    ),
    (
        "Explicit max_completion_tokens takes priority",
        {"max_completion_tokens": 250},
        {"complexity": "high"},
        250,
    ),
    (
        "max_completion_tokens takes priority when both supplied",
        {"max_completion_tokens": 300, "max_tokens": 100},
        {"complexity": "low"},
        300,
    ),
]


def run_tests():
    passed = 0
    failed = 0

    print("=" * 90)
    print("AI MODEL ROUTER - TOKEN BUDGET TESTS")
    print("=" * 90)

    for name, payload, classification, expected in TESTS:
        try:
            actual = get_completion_budget(payload, classification)
            success = actual == expected
        except Exception as error:
            success = False
            actual = f"{type(error).__name__}: {error}"

        if success:
            passed += 1
            print(f"PASS | {name} | {actual}")
        else:
            failed += 1
            print(
                f"FAIL | {name} | Expected: {expected} | "
                f"Actual: {actual}"
            )

    invalid_inputs = [
        ("Zero token limit", {"max_tokens": 0}),
        ("Negative token limit", {"max_tokens": -10}),
        ("Invalid token string", {"max_tokens": "invalid"}),
        ("Invalid payload", None),
    ]

    for name, payload in invalid_inputs:
        try:
            get_completion_budget(payload)
            success = False
            actual = "No exception raised"
        except TokenBudgetError as error:
            success = True
            actual = str(error)

        if success:
            passed += 1
            print(f"PASS | {name} | {actual}")
        else:
            failed += 1
            print(f"FAIL | {name} | {actual}")

    total = passed + failed

    print("\n" + "=" * 90)
    print(f"TOTAL: {total} | PASSED: {passed} | FAILED: {failed}")
    print("=" * 90)

    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    run_tests()
