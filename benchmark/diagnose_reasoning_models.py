import json
import time
import urllib.request
import urllib.error

def read_key(name):
    with open(".env") as f:
        for line in f:
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise RuntimeError(f"{name} missing")

key = read_key("LITELLM_MASTER_KEY")

models = ["claude-sonnet", "gpt-premium"]

tasks = {
    "coding": (
        "Write a complete Python function that validates a TCP port. "
        "Accept integers and numeric strings. Reject booleans, invalid "
        "strings and values outside 1-65535. Include three tests."
    ),
    "devops": (
        "A Kubernetes application in CrashLoopBackOff cannot connect "
        "to PostgreSQL and reports connection refused. Give a concise "
        "step-by-step diagnostic procedure with kubectl commands, "
        "likely causes and verification steps. Assume PostgreSQL is "
        "a separate service."
    )
}

for model in models:
    for task_name, prompt in tasks.items():
        print(f"\n========== {model} | {task_name} ==========")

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

        try:
            with urllib.request.urlopen(req, timeout=240) as response:
                data = json.loads(response.read())

            elapsed = round(time.perf_counter() - started, 2)
            choice = data.get("choices", [{}])[0]
            message = choice.get("message", {})
            content = message.get("content")

            print("Finish reason:", choice.get("finish_reason"))
            print("Latency:", elapsed, "seconds")
            print("Content length:", len(content) if isinstance(content, str) else 0)
            print("Usage:", data.get("usage", {}))
            print("Response:")
            print(content if isinstance(content, str) and content else "[No user-facing content]")

        except urllib.error.HTTPError as e:
            print("HTTP ERROR:", e.code)
            print(e.read().decode(errors="replace")[:1000])
        except Exception as e:
            print("ERROR:", str(e))
