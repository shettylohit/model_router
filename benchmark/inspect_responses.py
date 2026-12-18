import json
import urllib.request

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
        "messages": [
            {
                "role": "user",
                "content": "Write a Python function that validates a TCP port number."
            }
        ],
        "max_tokens": 200
    }

    req = urllib.request.Request(
        "http://127.0.0.1:4000/v1/chat/completions",
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json"
        }
    )

    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            data = json.loads(r.read())

        print("Top-level keys:", list(data.keys()))
        choice = data.get("choices", [{}])[0]
        print("Choice keys:", list(choice.keys()))
        message = choice.get("message", {})
        print("Message keys:", list(message.keys()))
        print("Content type:", type(message.get("content")).__name__)
        print("Content:", json.dumps(message.get("content"), ensure_ascii=False)[:3000])
        print("Usage:", data.get("usage", {}))

    except Exception as e:
        print("ERROR:", str(e))
