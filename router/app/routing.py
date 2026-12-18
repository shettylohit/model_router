import re


# Existing model routes are deliberately preserved.
MODEL_ROUTES = {
    "simple": {
        "primary": "gemini-flash-lite",
        "fallback": ["deepseek-flash", "gpt-premium"],
    },
    "general": {
        "primary": "deepseek-flash",
        "fallback": ["gemini-flash-lite", "gpt-premium"],
    },
    "coding": {
        "primary": "gpt-mini",
        "fallback": ["gpt-premium", "gemini-flash-lite"],
    },
    "devops": {
        "primary": "gemini-flash-lite",
        "fallback": ["gpt-premium", "gpt-mini"],
    },
    "complex": {
        "primary": "gpt-premium",
        "fallback": ["gemini-flash-lite", "gpt-mini"],
    },
}

AVAILABLE_MODELS = [
    "ergo-1",
    "deepseek-flash",
    "gemini-flash-lite",
    "qwen-flash",
    "gpt-mini",
    "claude-sonnet",
    "gpt-premium",
]


def _extract_text(messages):
    """Extract readable text from chat messages."""
    parts = []

    for message in messages:
        if not isinstance(message, dict):
            continue

        role = message.get("role")

        if role not in ("user", "system"):
            continue

        content = message.get("content", "")

        if isinstance(content, str):
            parts.append(content)

        elif isinstance(content, list):
            for item in content:
                if isinstance(item, dict):
                    if isinstance(item.get("text"), str):
                        parts.append(item["text"])

    return " ".join(parts).strip()


def _matches(patterns, text):
    return any(re.search(pattern, text) for pattern in patterns)


def classify_request(messages):
    """
    Deterministic request classifier.

    Keeps the existing five task categories compatible with MODEL_ROUTES.
    Classification is based on intent first, then domain-specific signals.
    """

    text = _extract_text(messages).lower()
    words = re.findall(r"\b[\w.-]+\b", text)
    word_count = len(words)

    if not text:
        return _result(
            "general", "general_explanation",
            "general", "low", "basic", word_count
        )

    # Technology and action signals.
    devops_technology = [
        r"\bkubernetes\b", r"\bkubectl\b", r"\bdocker\b",
        r"\bdevops\b", r"\beks\b", r"\bjenkins\b",
        r"\bterraform\b", r"\bhelm\b", r"\bdeployment\b",
        r"\bpod\b", r"\bcrashloop\b", r"\bpipeline\b",
        r"\bpostgresql\b", r"\bpostgres\b", r"\baws\b",
        r"\blinux\b", r"\bci/cd\b", r"\bargocd\b",
        r"\bcontainer\b", r"\bdockerfile\b",
        r"\biam role\b", r"\bcloudwatch\b",
        r"\bprometheus\b", r"\bgrafana\b",
        r"\bec2\b", r"\bnginx\b", r"\bansible\b",
    ]

    devops_actions = [
        r"\bdeploy\b", r"\bdeployment\b", r"\bconfigure\b",
        r"\binstall\b", r"\bmigrate\b", r"\bprovision\b",
        r"\btroubleshoot\b", r"\bdebug\b", r"\bfix\b",
        r"\bresolve\b", r"\bset up\b", r"\bsetup\b",
        r"\brestart\b", r"\bscale\b", r"\bupgrade\b",
        r"\brollback\b", r"\bmonitor\b", r"\bunreachable\b",
        r"\bfailing\b", r"\bfailure\b", r"\bstuck\b",
        r"\bnot working\b", r"\bconfigure\b",
    ]

    has_devops_technology = _matches(devops_technology, text)
    has_devops_action = _matches(devops_actions, text)

    # 1. Infrastructure and system architecture.
    architecture_patterns = [
        r"\bsystem design\b",
        r"\barchitecture\b",
        r"\bhigh availability\b",
        r"\bscalable infrastructure\b",
        r"\bscalability\b",
        r"\bdisaster recovery\b",
        r"\bmulti[- ]region\b",
        r"\bdesign a platform\b",
        r"\benterprise design\b",
        r"\bend[- ]to[- ]end design\b",
        r"\bscalability bottlenecks\b",
    ]

    if _matches(architecture_patterns, text):
        return _result(
            "complex", "infrastructure_architecture",
            "infrastructure", "high", "multi_step", word_count
        )

    # 2. Data analysis.
    data_patterns = [
        r"\bdata analysis\b",
        r"\banalyze (this |the )?(dataset|data|spreadsheet)\b",
        r"\bstatistical analysis\b",
        r"\btrend analysis\b",
        r"\bvisuali[sz]e (this |the )?data\b",
        r"\bquery optimization\b",
    ]

    if _matches(data_patterns, text):
        return _result(
            "complex", "data_analysis",
            "data", "high", "analytical", word_count
        )

    # 3. Research and comparisons.
    comparison_patterns = [
        r"\bcompare\b",
        r"\bcomparison\b",
        r"\bdifferences between\b",
        r"\bdifference between\b",
        r"\bversus\b",
        r"\bvs\.?\b",
        r"\bpros and cons\b",
    ]

    research_patterns = [
        r"\bresearch\b",
        r"\bcomprehensive analysis\b",
        r"\bcompare and evaluate\b",
        r"\bevaluate the options\b",
        r"\bliterature review\b",
        r"\bin[- ]depth analysis\b",
    ]

    is_comparison = _matches(comparison_patterns, text)
    is_research = _matches(research_patterns, text)

    if is_research:
        domain = "devops" if has_devops_technology else "general"
        return _result(
            "complex", "research_analysis",
            domain, "high", "analytical", word_count
        )

    if is_comparison:
        domain = "devops" if has_devops_technology else "general"
        return _result(
            "general", "technology_comparison",
            domain, "medium", "analytical", word_count
        )

    # 4. Complex reasoning.
    reasoning_patterns = [
        r"\bstep[- ]by[- ]step reasoning\b",
        r"\bsolve this complex problem\b",
        r"\blogical reasoning\b",
        r"\bprove that\b",
        r"\bderive\b",
        r"\bmulti[- ]step problem\b",
        r"\bcomplex reasoning\b",
    ]

    if _matches(reasoning_patterns, text):
        return _result(
            "complex", "complex_reasoning",
            "general", "expert", "multi_step", word_count
        )

    # 5. DevOps operations and troubleshooting.
    # This runs before generic code debugging so that Jenkins,
    # Kubernetes, AWS and other infrastructure failures are
    # not mistaken for ordinary software debugging.
    if has_devops_technology and has_devops_action:
        return _result(
            "devops", "devops_operations",
            "devops", "medium", "multi_step", word_count
        )

    # 6. Code debugging.
    debugging_patterns = [
        r"\bdebug\b",
        r"\bdebugging\b",
        r"\bstack trace\b",
        r"\bexception\b",
        r"\btraceback\b",
        r"\bsegmentation fault\b",
        r"\bthrows an error\b",
        r"\bgetting an error\b",
        r"\bfix this (code|script|function|bug)\b",
    ]

    if _matches(debugging_patterns, text):
        return _result(
            "coding", "code_debugging",
            "software", "medium", "analytical", word_count
        )

    # Explain existing code without requesting changes or new code.
    code_explanation_patterns = [
        r"\bexplain\b.{0,100}\b(code|script|function|program)\b",
        r"\bwalk me through\b.{0,100}\b(code|script|function)\b",
        r"\bwhat does this (code|script|function) do\b",
    ]

    if _matches(code_explanation_patterns, text):
        return _result(
            "general", "general_explanation",
            "software", "medium", "analytical", word_count
        )

    # Identify code optimization separately from code creation.
    optimization_patterns = [
        r"\boptimi[sz]e\b.{0,100}\b(code|function|query|algorithm|performance)\b",
        r"\btime complexity\b",
        r"\bspace complexity\b",
        r"\bimprove\b.{0,80}\b(code|function|algorithm|performance)\b",
        r"\breduce\b.{0,80}\b(execution time|runtime|memory usage|latency)\b",
        r"\bperformance bottleneck\b",
    ]

    if _matches(optimization_patterns, text):
        return _result(
            "coding", "code_optimization",
            "software", "high", "analytical", word_count
        )

    # 7. Code writing and refactoring.
    coding_patterns = [
        r"\bwrite\b.{0,100}\b(code|function|script|program|api|module)\b",
        r"\b(create|build|develop|implement)\b.{0,100}\b(api|application|app|program|script|function|module)\b",
        r"\b(python|javascript|typescript|node\.?js)\b.{0,80}\b(script|function|program|code|application)\b",
        r"\b(terraform module)\b",
        r"\bsource code\b",
        r"\bprogramming\b",
        r"\brefactor\b",
        r"\boptimi[sz]e\b.{0,80}\b(code|function|query|algorithm)\b",
        r"\btime complexity\b",
        r"\bimprove this code\b",
        r"\bwrite a test\b",
        r"\bunit test\b",
    ]

    if _matches(coding_patterns, text):
        return _result(
            "coding", "coding",
            "software", "medium", "multi_step", word_count
        )

    # 8. Simple informational questions.
    simple_patterns = [
        r"^\s*(what is|what are|who is|define|meaning of)\b",
        r"^\s*explain\b.{0,100}\b(briefly|simply|in simple terms|in short)\b",
        r"^\s*(summarize|translate)\b",
        r"^\s*give me a short explanation\b",
    ]

    if (
        word_count <= 120
        and _matches(simple_patterns, text)
    ):
        domain = (
            "devops" if has_devops_technology
            else "general"
        )
        return _result(
            "simple", "simple_question",
            domain, "low", "basic", word_count
        )

    # 9. General explanations.
    if has_devops_technology:
        return _result(
            "general", "general_explanation",
            "devops", "low", "basic", word_count
        )

    if _matches(
        [r"\b(code|python|javascript|typescript|function|programming)\b"],
        text
    ):
        return _result(
            "general", "general_explanation",
            "software", "medium", "basic", word_count
        )

    return _result(
        "general", "general_explanation",
        "general", "medium", "basic", word_count
    )

def _result(task, intent, domain, complexity, reasoning, word_count):
    if word_count < 150:
        context_size = "small"
    elif word_count < 1000:
        context_size = "medium"
    else:
        context_size = "large"

    return {
        "task": task,
        "intent": intent,
        "domain": domain,
        "complexity": complexity,
        "reasoning": reasoning,
        "context_size": context_size,
        "classifier": "rules",
    }


def classify_task(messages):
    """
    Backward-compatible interface used by the existing main.py.
    """
    return classify_request(messages)["task"]


def get_route(task):
    return MODEL_ROUTES.get(task, MODEL_ROUTES["general"])
