import csv
import json
import os
import time
import urllib.request
import urllib.error
from datetime import datetime, timezone

BASE_URL = "http://127.0.0.1:4000/v1/chat/completions"

MODELS = [
    "deepseek-flash",
    "gemini-flash-lite",
    "qwen-flash",
    "gpt-mini",
    "claude-sonnet",
    "gpt-premium",
]

TASKS = [
    {
        "name": "simple",
        "max_tokens": 150,
        "prompt": (
            "Explain the difference between a Docker image and a Docker "
            "container. Use simple language and exactly three bullet points. "
            "Keep the answer concise."
        ),
    },
    {
        "name": "coding",
        "max_tokens": 800,
        "prompt": (
            "Write a complete Python 3 script that checks whether a list of "
            "TCP ports on a given host are reachable. Use only the Python "
            "standard library. Include timeout handling, clear output, "
            "input validation, and a short usage example. Provide runnable code."
        ),
    },
    {
        "name": "devops_troubleshooting",
        "max_tokens": 800,
        "prompt": (
            "A Kubernetes Deployment has 3 desired replicas, but all pods are "
            "in CrashLoopBackOff. The image pulls successfully. The container "
            "logs show 'connection refused' when connecting to PostgreSQL. "
            "Explain a systematic troubleshooting process using kubectl "
            "commands, likely causes, and how to verify each fix. Do not "
            "assume the database is running in the same pod."
        ),
    },
]


def read_env_value(name):
    with open(".env", "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise RuntimeError(f"{name} was not found in .env")


def extract_content(message):
    content = message.get("content")

    if isinstance(content, str):
        return content

    if content is None:
        return ""

    # Preserve structured content without exposing hidden reasoning fields.
    return json.dumps(content, ensure_ascii=False)


api_key = read_env_value("LITELLM_MASTER_KEY")

results = []

print("Starting improved benchmark")
print("Models:", len(MODELS))
print("Tasks per model:", len(TASKS))
print("Total requests:", len(MODELS) * len(TASKS))
print("Coding and DevOps tasks: max_tokens=800")
print("This makes real API requests and consumes tokens.\n")

for model in MODELS:
    for task in TASKS:
        print(f"Testing {model} | {task['name']} ...", flush=True)

        payload = {
            "model": model,
            "messages": [
                {"role": "user", "content": task["prompt"]}
            ],
            "max_tokens": task["max_tokens"],
        }

        request = urllib.request.Request(
            BASE_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )

        started = time.perf_counter()

        status = "api_error"
        response_status = "not_available"
        response_text = ""
        finish_reason = ""
        usage = {}
        error_message = ""
        http_status = ""

        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                http_status = response.status
                data = json.loads(response.read().decode("utf-8"))

            usage = data.get("usage", {}) or {}

            if "error" in data:
                error_message = str(data["error"])
            else:
                choices = data.get("choices", [])

                if not choices:
                    error_message = "No choices returned"
                else:
                    choice = choices[0]
                    message = choice.get("message") or {}

                    finish_reason = choice.get("finish_reason") or ""
                    response_text = extract_content(message)

                    if not response_text.strip():
                        status = "empty_content"
                        response_status = "empty"
                    elif finish_reason == "length":
                        status = "truncated"
                        response_status = "truncated"
                    elif finish_reason == "stop":
                        status = "success"
                        response_status = "complete_candidate"
                    else:
                        status = "review_required"
                        response_status = "check_finish_reason"

        except urllib.error.HTTPError as e:
            http_status = e.code
            error_message = e.read().decode(
                "utf-8", errors="replace"
            )[:1500]

        except Exception as e:
            error_message = str(e)

        elapsed = round(time.perf_counter() - started, 2)

        row = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "model": model,
            "task": task["name"],
            "max_tokens": task["max_tokens"],
            "status": status,
            "response_status": response_status,
            "finish_reason": finish_reason,
            "http_status": http_status,
            "latency_seconds": elapsed,
            "response_length": len(response_text),
            "prompt_tokens": usage.get("prompt_tokens", ""),
            "completion_tokens": usage.get("completion_tokens", ""),
            "total_tokens": usage.get("total_tokens", ""),
            "reported_cost_usd": usage.get("cost", ""),
            "response": response_text,
            "error": error_message,
        }

        results.append(row)

        print(
            f"  {status.upper()} | {elapsed}s | "
            f"finish: {finish_reason or 'unknown'} | "
            f"response chars: {len(response_text)} | "
            f"tokens: {row['total_tokens'] or 'not reported'} | "
            f"cost: {row['reported_cost_usd'] or 'not reported'}"
        )

        if error_message:
            print(f"  Error: {error_message[:300]}")

        time.sleep(1)


timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
filename = f"benchmark/benchmark_results_{timestamp}.csv"

fieldnames = list(results[0].keys()) if results else []

with open(filename, "w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(f, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(results)


print("\n======================================")
print("IMPROVED BENCHMARK FINISHED")
print("======================================")
print("Complete candidates:", sum(
    r["status"] == "success" for r in results
))
print("Truncated:", sum(
    r["status"] == "truncated" for r in results
))
print("Empty content:", sum(
    r["status"] == "empty_content" for r in results
))
print("Review required:", sum(
    r["status"] == "review_required" for r in results
))
print("API errors:", sum(
    r["status"] == "api_error" for r in results
))
print("Results saved to:", filename)
