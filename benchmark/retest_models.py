import json
import urllib.request
import urllib.error
import time

def read_key(name):
    with open(".env") as f:
        for line in f:
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise RuntimeError(f"{name} missing")

key = read_key("LITELLM_MASTER_KEY")

for model in ["claude-sonnet", "gpt-premium"]:
    print("\n==========", model, "==========")

    payload = {
        "model": model,
        "messages": [{
            "role": "user",
            "content": (
                "Write a complete Python function named validate_tcp_port. "
                "It must accept a value, convert valid integer strings, "
                "and return True only for integers between 1 and 65535. "
                "Return False for invalid values. Include the function "
                "and three short test examples."
            )
        }],
        "max_tokens": 800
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
        with urllib.request.urlopen(req, timeout=180) as r:
            data = json.loads(r.read())

        elapsed = round(time.perf_counter() - started, 2)
        choice = data.get("choices", [{}])[0]
        message = choice.get("message", {})
        content = message.get("content")

        print("Finish reason:", choice.get("finish_reason"))
        print("Latency:", elapsed, "seconds")
        print("Content type:", type(content).__name__)
        print("Content length:", len(content) if isinstance(content, str) else 0)
        print("Usage:", data.get("usage", {}))
        print("Response:")
        print(content if content else "[No user-facing text returned]")

    except Exception as e:
        print("ERROR:", str(e))

