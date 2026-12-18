import csv
import json
import time
import urllib.request
import urllib.error
from datetime import datetime, timezone

def read_key(name):
    with open(".env") as f:
        for line in f:
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise RuntimeError(f"{name} missing")

key = read_key("LITELLM_MASTER_KEY")

tests = [
    ("deepseek-flash", "coding",
     "Write a complete runnable Python TCP port checker using only the standard library. Include input validation, timeout handling, and usage example."),
    ("deepseek-flash", "devops",
     "Explain step-by-step how to troubleshoot a Kubernetes application in CrashLoopBackOff when it cannot connect to PostgreSQL in a separate pod. Include kubectl commands and verification."),
    ("gemini-flash-lite", "devops",
     "Explain step-by-step how to troubleshoot a Kubernetes application in CrashLoopBackOff when it cannot connect to PostgreSQL in a separate pod. Include kubectl commands and verification."),
    ("gpt-mini", "coding",
     "Write a complete runnable Python TCP port checker using only the standard library. Include input validation, timeout handling, and usage example."),
    ("gpt-mini", "devops",
     "Explain step-by-step how to troubleshoot a Kubernetes application in CrashLoopBackOff when it cannot connect to PostgreSQL in a separate pod. Include kubectl commands and verification."),
]

results = []

for model, task, prompt in tests:
    print(f"\n========== {model} | {task} ==========", flush=True)

    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 1600
    }

    req = urllib.request.Request(
        "http://127.0.0.1:4000/v1/chat/completions",
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json"
        }
    )

    started = time.perf_counter()
    status = "api_error"
    finish_reason = ""
    content = ""
    usage = {}
    error = ""

    try:
        with urllib.request.urlopen(req, timeout=240) as response:
            data = json.loads(response.read())

        choice = data.get("choices", [{}])[0]
        finish_reason = choice.get("finish_reason", "")
        message = choice.get("message", {})
        value = message.get("content")
        content = value if isinstance(value, str) else ""
        usage = data.get("usage", {})

        if content.strip() and finish_reason == "stop":
            status = "complete"
        elif content.strip() and finish_reason == "length":
            status = "truncated"
        elif not content.strip():
            status = "empty_content"
        else:
            status = "review_required"

    except urllib.error.HTTPError as e:
        error = e.read().decode(errors="replace")[:1500]
    except Exception as e:
        error = str(e)

    latency = round(time.perf_counter() - started, 2)

    row = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "model": model,
        "task": task,
        "status": status,
        "finish_reason": finish_reason,
        "latency_seconds": latency,
        "response_length": len(content),
        "prompt_tokens": usage.get("prompt_tokens", ""),
        "completion_tokens": usage.get("completion_tokens", ""),
        "total_tokens": usage.get("total_tokens", ""),
        "reported_cost_usd": usage.get("cost", ""),
        "response": content,
        "error": error,
    }
    results.append(row)

    print("Status:", status)
    print("Finish reason:", finish_reason)
    print("Latency:", latency, "seconds")
    print("Response length:", len(content))
    print("Usage:", usage)
    if error:
        print("Error:", error)
    print("Response:")
    print(content or "[No user-facing content]")

filename = (
    "benchmark/remaining_models_"
    + datetime.now().strftime("%Y%m%d_%H%M%S")
    + ".csv"
)

with open(filename, "w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(f, fieldnames=list(results[0].keys()))
    writer.writeheader()
    writer.writerows(results)

print("\nSaved results:", filename)
print("Complete:", sum(r["status"] == "complete" for r in results))
print("Truncated:", sum(r["status"] == "truncated" for r in results))
print("Empty:", sum(r["status"] == "empty_content" for r in results))
print("API errors:", sum(r["status"] == "api_error" for r in results))
