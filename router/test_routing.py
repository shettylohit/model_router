from app.routing import classify_request, classify_task, get_route


TEST_CASES = [
    # Original regression tests.
    ("What is Docker?", "simple_question", "simple", "devops"),
    ("Explain Kubernetes in simple terms.", "simple_question", "simple", "devops"),
    ("Explain the difference between Docker and Podman.", "technology_comparison", "general", "devops"),
    ("Write a Python script to read a CSV file.", "coding", "coding", "software"),
    ("Debug this Python traceback and fix the exception.", "code_debugging", "coding", "software"),
    ("Deploy my application to Kubernetes using Helm.", "devops_operations", "devops", "devops"),
    ("Design a highly available AWS Kubernetes architecture.", "infrastructure_architecture", "complex", "infrastructure"),
    ("Research and compare the pros and cons of PostgreSQL and MySQL.", "research_analysis", "complex", "devops"),
    ("Analyze this dataset and identify statistical trends.", "data_analysis", "complex", "data"),
    ("Solve this complex multi-step logical reasoning problem.", "complex_reasoning", "complex", "general"),

    # DevOps operations and troubleshooting.
    ("My Kubernetes pod is stuck in CrashLoopBackOff. Help me troubleshoot it.", "devops_operations", "devops", "devops"),
    ("Debug this Jenkins pipeline failure and fix the deployment.", "devops_operations", "devops", "devops"),
    ("Configure Prometheus and Grafana to monitor my Kubernetes cluster.", "devops_operations", "devops", "devops"),
    ("My AWS EC2 instance is unreachable. Help me troubleshoot the issue.", "devops_operations", "devops", "devops"),

    # DevOps explanations.
    ("Explain how Kubernetes deployments work.", "general_explanation", "general", "devops"),
    ("What is Terraform and why is it used?", "simple_question", "simple", "devops"),

    # Coding and code explanations.
    ("Write a Terraform module to create an AWS VPC.", "coding", "coding", "software"),
    ("Explain this Python code to me.", "general_explanation", "general", "software"),
    ("My Python application throws an exception. Help me debug it.", "code_debugging", "coding", "software"),
    ("Write a Python script that checks whether a Linux service is running.", "coding", "coding", "software"),
    ("Refactor this Python function to make it cleaner.", "coding", "coding", "software"),

    # Comparisons and architecture.
    ("Compare Docker and Kubernetes for application deployment.", "technology_comparison", "general", "devops"),
    ("Explain the difference between PostgreSQL and MySQL.", "technology_comparison", "general", "devops"),
    ("Design a CI/CD architecture using Jenkins, Docker, Kubernetes and Argo CD.", "infrastructure_architecture", "complex", "infrastructure"),
    ("Review this application architecture and identify scalability bottlenecks.", "infrastructure_architecture", "complex", "infrastructure"),

    # Code optimization.
    ("How can I improve this code and reduce its time complexity?", "code_optimization", "coding", "software"),
    ("Optimize this SQL query to improve performance.", "code_optimization", "coding", "software"),
    ("Reduce the memory usage of this algorithm.", "code_optimization", "coding", "software"),
]


def run_tests():
    passed = 0
    failed = 0

    print("=" * 100)
    print("AI MODEL ROUTER - CLASSIFICATION TESTS")
    print("=" * 100)

    for index, (prompt, expected_intent, expected_task, expected_domain) in enumerate(TEST_CASES, 1):
        messages = [{"role": "user", "content": prompt}]
        result = classify_request(messages)

        checks = {
            "intent": result["intent"] == expected_intent,
            "task": result["task"] == expected_task,
            "domain": result["domain"] == expected_domain,
            "backward_compatibility": classify_task(messages) == expected_task,
            "route": get_route(expected_task) is not None,
        }

        success = all(checks.values())

        if success:
            passed += 1
        else:
            failed += 1

        print(
            f"{'PASS' if success else 'FAIL'} | {index:02d} | "
            f"{result['intent']} | {result['task']} | "
            f"{result['domain']} | {prompt}"
        )

        if not success:
            print(f"       Expected: {expected_intent}/{expected_task}/{expected_domain}")
            print(f"       Checks: {checks}")

    # Empty and unusual input tests.
    edge_inputs = [
        [],
        [{"role": "user", "content": ""}],
        [{"role": "assistant", "content": "What is Docker?"}],
        [{"role": "user", "content": None}],
    ]

    for index, messages in enumerate(edge_inputs, 1):
        try:
            result = classify_request(messages)
            success = (
                isinstance(result, dict)
                and result.get("task") in ("simple", "general", "coding", "devops", "complex")
                and result.get("intent") is not None
            )
        except Exception as exc:
            success = False
            print(f"FAIL | Input edge case {index} | {type(exc).__name__}: {exc}")

        if success:
            passed += 1
            print(f"PASS | Input edge case {index}")
        else:
            failed += 1
            print(f"FAIL | Input edge case {index}")

    total = passed + failed

    print("\n" + "=" * 100)
    print(f"TOTAL: {total} | PASSED: {passed} | FAILED: {failed}")
    print("=" * 100)

    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    run_tests()
