from app.database import register_models

MODELS = [
    ("ergo-1", "amazon/ergo-1.0", "Amazon"),
    ("deepseek-flash", "deepseek/deepseek-v4-flash", "DeepSeek"),
    ("gemini-flash-lite", "google/gemini-3.1-flash-lite", "Google"),
    ("qwen-flash", "qwen/qwen3.8-flash", "Qwen"),
    ("gpt-mini", "gpt-5.4-mini", "OpenAI"),
    ("claude-sonnet", "claude-sonnet-5-5", "Anthropic"),
    ("gpt-premium", "gpt-6-luna", "OpenAI"),
]

if __name__ == "__main__":
    register_models(MODELS)
    print(f"Registered {len(MODELS)} configured models.")
