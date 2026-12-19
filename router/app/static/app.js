"use strict";

const API = {
    overview: "/admin/dashboard",
    allocations: "/admin/allocation-details",
    usage: "/admin/usage",
    activity: "/admin/routing-activity"
};

const state = {
    apiKey: "",
    overview: null,
    allocations: [],
    usage: [],
    activities: [],
    conversations: [],
    activeConversationId: null,
    connected: false
};

const $ = (id) => document.getElementById(id);

function formatNumber(value) {
    return new Intl.NumberFormat("en-IN").format(Number(value || 0));
}

function formatCompact(value) {
    const number = Number(value || 0);

    if (number >= 1e9) return (number / 1e9).toFixed(2) + "B";
    if (number >= 1e6) return (number / 1e6).toFixed(2) + "M";
    if (number >= 1e3) return (number / 1e3).toFixed(2) + "K";

    return formatNumber(number);
}

function escapeHTML(value) {
    return String(value ?? "").replace(/[&<>"']/g, (character) => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
    })[character]);
}

function renderMarkdownInto(element, markdown) {
    const source = String(markdown ?? "");

    const renderer = new marked.Renderer();

    // Display raw HTML as escaped text instead of creating HTML elements.
    renderer.html = (token) => escapeHTML(token.text);

    const rendered = marked.parse(source, {
        gfm: true,
        breaks: false,
        renderer
    });

    // Never insert unsanitized Markdown-generated HTML.
    element.innerHTML = DOMPurify.sanitize(rendered);

    element.querySelectorAll("pre code").forEach((code) => {
        if (window.hljs) {
            window.hljs.highlightElement(code);
        }

        const pre = code.closest("pre");
        if (!pre || pre.querySelector(".code-copy-button")) return;

        const copyButton = document.createElement("button");
        copyButton.type = "button";
        copyButton.className = "code-copy-button";
        copyButton.textContent = "Copy";
        copyButton.setAttribute("aria-label", "Copy code");

        copyButton.addEventListener("click", async () => {
            try {
                await navigator.clipboard.writeText(code.textContent);
                copyButton.textContent = "Copied";

                setTimeout(() => {
                    copyButton.textContent = "Copy";
                }, 1500);
            } catch (error) {
                copyButton.textContent = "Copy failed";
            }
        });

        pre.appendChild(copyButton);
    });
}

async function apiRequest(path) {
    const response = await fetch(path, {
        method: "GET",
        headers: {
            "Authorization": `Bearer ${state.apiKey}`,
            "Accept": "application/json"
        },
        cache: "no-store"
    });

    if (response.status === 401) {
        throw new Error("Authentication failed. Check your router API key.");
    }

    if (!response.ok) {
        throw new Error(`API request failed (${response.status}).`);
    }

    return response.json();
}

function setConnectionStatus(connected, message) {
    state.connected = connected;

    $("connection-status").textContent = message;

    const indicator = document.querySelector(".connection-indicator");
    indicator.classList.toggle("connected", connected);
}

function setLoading(loading) {
    $("refresh-button").disabled = loading;
    $("connect-button").disabled = loading;
    $("refresh-button").textContent = loading ? "Loading..." : "↻ Refresh";
}

async function connectToAPI(key) {
    state.apiKey = key.trim();

    if (!state.apiKey) {
        throw new Error("Please enter your router API key.");
    }

    setLoading(true);

    try {
        const [overview, allocations, usage, activity] = await Promise.all([
            apiRequest(API.overview),
            apiRequest(API.allocations),
            apiRequest(API.usage),
            apiRequest(API.activity)
        ]);

        state.overview = overview;
        state.allocations = allocations.allocations || [];
        state.usage = usage.models || [];
        state.activities = activity.activities || [];

        renderDashboard();
        sessionStorage.setItem("routerApiKey", state.apiKey);
        setConnectionStatus(true, "Connected");

        try {
            await loadConversations(true);
        } catch (chatError) {
            console.error("Conversation history failed to load:", chatError);
            $("conversation-list").innerHTML = `
                <div class="empty-state">
                    Unable to load conversations.
                    <button id="retry-conversations" class="button secondary" type="button">
                        Retry
                    </button>
                </div>`;
            setChatComposerEnabled(false);
        }

        $("last-updated").textContent =
            "Updated " + new Date().toLocaleTimeString();

        $("connect-modal").classList.add("hidden");
        $("api-key").value = "";
        $("connect-error").textContent = "";

        return true;
    } catch (error) {
        state.apiKey = "";
        sessionStorage.removeItem("routerApiKey");
        state.connected = false;
        setConnectionStatus(false, "Not connected");
        throw error;
    } finally {
        setLoading(false);
    }
}

function renderDashboard() {
    if (!state.overview) return;

    renderOverview(state.overview);
    renderModels(state.overview, state.usage);
    renderAllocations(state.allocations);
    renderUsage(state.usage);
    renderActivity(state.activities);
}

function renderOverview(data) {
    const pool = data.tokens?.total_pool || {};
    const router = data.tokens?.router_managed || {};
    const usage = data.usage || {};
    const allocation = data.allocations || {};

    $("total-pool").textContent =
        formatCompact(pool.allocated);

    $("available-tokens").textContent =
        formatCompact(router.available);

    $("consumed-tokens").textContent =
        formatCompact(router.consumed_estimated);

    $("mapped-models").textContent =
        `${formatNumber(allocation.mapped)} / ${formatNumber(data.models?.total)}`;

    $("allocation-count").textContent =
        `${formatNumber(allocation.total)} allocations · ${formatNumber(allocation.unmapped)} unmapped`;

    $("summary-total").textContent =
        formatNumber(pool.allocated);

    $("summary-mapped").textContent =
        formatNumber(router.allocated);

    $("summary-unmapped").textContent =
        formatNumber(pool.unmapped_allocated);

    const percentage = pool.allocated > 0
        ? (router.allocated / pool.allocated) * 100
        : 0;

    $("mapped-bar").style.width =
        `${Math.min(100, percentage)}%`;

    $("total-requests").textContent =
        formatNumber(usage.total_requests);

    $("successful-requests").textContent =
        formatNumber(usage.successful_requests);

    $("reported-tokens").textContent =
        formatNumber(usage.total_reported_tokens);

    $("reported-cost").textContent =
        Number(usage.reported_cost || 0).toFixed(4);

    $("accounting-note").textContent =
        data.accounting_note || "No accounting information available.";
}

function renderModels(overview, usage) {
    const usageByModel = new Map(
        usage.map((item) => [item.alias, item])
    );

    const models = state.allocations.filter(
        (item) => item.mapping_status === "mapped"
    );

    if (!models.length) {
        $("models-content").innerHTML =
            '<div class="empty-state">No mapped models found.</div>';
        return;
    }

    $("models-content").innerHTML = `
        <table class="data-table">
            <thead>
                <tr>
                    <th>Model Alias</th>
                    <th>API Model ID</th>
                    <th>Allocation</th>
                    <th>Available</th>
                    <th>Consumed</th>
                    <th>Status</th>
                </tr>
            </thead>
            <tbody>
                ${models.map((model) => {
                    const modelUsage = usageByModel.get(model.alias) || {};

                    return `
                        <tr>
                            <td><strong>${escapeHTML(model.alias)}</strong></td>
                            <td>${escapeHTML(model.api_model_id)}</td>
                            <td>${formatNumber(model.allocated_tokens)}</td>
                            <td>${formatNumber(model.available_tokens)}</td>
                            <td>${formatNumber(modelUsage.total_tokens || 0)}</td>
                            <td>
                                <span class="status-badge ${model.enabled ? "enabled" : "disabled"}">
                                    ${model.enabled ? "Enabled" : "Disabled"}
                                </span>
                            </td>
                        </tr>
                    `;
                }).join("")}
            </tbody>
        </table>
    `;
}

function renderAllocations(allocations) {
    const search = $("allocation-search").value.toLowerCase().trim();
    const filter = $("allocation-filter").value;

    const filtered = allocations.filter((item) => {
        const mapping = item.mapping_status;

        if (filter !== "all" && mapping !== filter) return false;

        const searchable = [
            item.allocation_name,
            item.alias,
            item.api_model_id,
            item.balance_type,
            item.mapping_status
        ].join(" ").toLowerCase();

        return searchable.includes(search);
    });

    if (!filtered.length) {
        $("allocations-content").innerHTML =
            '<div class="empty-state">No matching allocations found.</div>';
        return;
    }

    $("allocations-content").innerHTML = `
        <table class="data-table">
            <thead>
                <tr>
                    <th>Allocation</th>
                    <th>Model Alias</th>
                    <th>Mapping</th>
                    <th>Allocated</th>
                    <th>Consumed</th>
                    <th>Remaining</th>
                    <th>Available</th>
                    <th>Usage</th>
                </tr>
            </thead>
            <tbody>
                ${filtered.map((item) => `
                    <tr>
                        <td>${escapeHTML(item.allocation_name)}</td>
                        <td>${escapeHTML(item.alias || "—")}</td>
                        <td>
                            <span class="status-badge ${item.mapping_status}">
                                ${escapeHTML(item.mapping_status)}
                            </span>
                        </td>
                        <td>${formatNumber(item.allocated_tokens)}</td>
                        <td>${formatNumber(item.consumed_tokens)}</td>
                        <td>${formatNumber(item.remaining_tokens)}</td>
                        <td>${formatNumber(item.available_tokens)}</td>
                        <td>
                            <div class="table-progress">
                                <div class="progress-track">
                                    <div class="progress-fill purple-fill"
                                         style="width:${Math.min(100, Math.max(0, Number(item.consumed_percentage || 0)))}%">
                                    </div>
                                </div>
                                <span>${Number(item.consumed_percentage || 0).toFixed(1)}%</span>
                            </div>
                        </td>
                    </tr>
                `).join("")}
            </tbody>
        </table>
        <p class="empty-state">Showing ${filtered.length} of ${allocations.length} allocations.</p>
    `;
}

function renderUsage(usage) {
    if (!usage.length) {
        $("usage-content").innerHTML =
            '<div class="empty-state">No usage records found yet.</div>';
        return;
    }

    $("usage-content").innerHTML = `
        <table class="data-table">
            <thead>
                <tr>
                    <th>Model</th>
                    <th>Requests</th>
                    <th>Prompt Tokens</th>
                    <th>Completion Tokens</th>
                    <th>Total Tokens</th>
                </tr>
            </thead>
            <tbody>
                ${usage.map((item) => `
                    <tr>
                        <td><strong>${escapeHTML(item.alias || "Unknown")}</strong></td>
                        <td>${formatNumber(item.request_count)}</td>
                        <td>${formatNumber(item.prompt_tokens)}</td>
                        <td>${formatNumber(item.completion_tokens)}</td>
                        <td>${formatNumber(item.total_tokens)}</td>
                    </tr>
                `).join("")}
            </tbody>
        </table>
    `;
}


function renderActivity(activities) {
    const container = $("activity-content");

    if (!activities || !activities.length) {
        container.innerHTML =
            '<div class="empty-state">No routing activity recorded yet.</div>';
        return;
    }

    const requests = new Map();

    activities.forEach((item) => {
        if (!requests.has(item.request_id)) {
            requests.set(item.request_id, []);
        }
        requests.get(item.request_id).push(item);
    });

    const grouped = Array.from(requests.entries()).map(([requestId, attempts]) => {
        attempts.sort((a, b) => a.attempt_number - b.attempt_number);

        const latest = attempts.reduce((a, b) =>
            new Date(a.created_at) > new Date(b.created_at) ? a : b
        );

        const successful = attempts.some((item) => item.status === "success");
        const status = successful
            ? "success"
            : attempts.some((item) => item.status === "failed")
                ? "failed"
                : "skipped";

        return { requestId, attempts, latest, status };
    });

    grouped.sort((a, b) =>
        new Date(b.latest.created_at) - new Date(a.latest.created_at)
    );

    const statusLabel = (status) => {
        const normalized = String(status || "unknown").toLowerCase();
        return normalized.charAt(0).toUpperCase() + normalized.slice(1);
    };

    container.innerHTML = grouped.map((request) => `
        <article class="activity-request">
            <div class="activity-request-heading">
                <div class="activity-request-info">
                    <strong>Request</strong>
                    <code>${escapeHTML(request.requestId)}</code>
                    <span class="activity-time">
                        ${escapeHTML(new Date(request.latest.created_at).toLocaleString())}
                    </span>
                </div>
                <span class="status-badge ${escapeHTML(request.status)}">
                    ${statusLabel(request.status)}
                </span>
            </div>

            <div class="activity-attempts">
                ${request.attempts.map((attempt) => {
                    const status = String(attempt.status || "unknown").toLowerCase();

                    return `
                        <div class="activity-attempt">
                            <div class="activity-attempt-number">
                                ${formatNumber(attempt.attempt_number)}
                            </div>
                            <div class="activity-attempt-details">
                                <strong>${escapeHTML(attempt.model || "Unknown model")}</strong>
                                <span class="activity-attempt-status">
                                    ${statusLabel(status)}
                                </span>
                                ${attempt.error_message
                                    ? `<p class="activity-error">${escapeHTML(attempt.error_message)}</p>`
                                    : ""}
                            </div>
                        </div>
                    `;
                }).join("")}
            </div>
        </article>
    `).join("");
}


async function chatApiRequest(path, method = "GET", body = null) {
    const options = {
        method,
        headers: {
            "Authorization": `Bearer ${state.apiKey}`,
            "Accept": "application/json"
        },
        cache: "no-store"
    };

    if (body !== null) {
        options.headers["Content-Type"] = "application/json";
        options.body = JSON.stringify(body);
    }

    const response = await fetch(path, options);

    if (response.status === 401) {
        throw new Error("Authentication failed. Please reconnect the Router API.");
    }

    if (!response.ok) {
        const detail = await response.text();
        throw new Error(`Chat API request failed (${response.status}): ${detail.slice(0, 250)}`);
    }

    return response.json();
}

function setChatComposerEnabled(enabled) {
    $("chat-input").disabled = !enabled;
    $("send-message").disabled = !enabled;
    $("chat-disclaimer").textContent = enabled
        ? "Your assistant automatically selects a suitable model for each request."
        : "Connect to the Router API and select or create a conversation.";
}

function renderConversations() {
    const container = $("conversation-list");

    if (!state.conversations.length) {
        container.innerHTML = `
            <div class="empty-state">
                No conversations yet. Select New Chat to get started.
            </div>`;
        return;
    }

    container.innerHTML = state.conversations.map((conversation) => {
        const active = conversation.id === state.activeConversationId;

        return `
            <div class="conversation-item ${active ? "active" : ""}"
                 data-conversation-id="${escapeHTML(conversation.id)}">
                <button class="conversation-select" type="button"
                        data-action="select"
                        title="${escapeHTML(conversation.title)}">
                    <span class="conversation-title">${escapeHTML(conversation.title || "New chat")}</span>
                    <span class="conversation-meta">${formatNumber(conversation.message_count || 0)} messages</span>
                </button>
                <div class="conversation-actions">
                    <button type="button" data-action="rename" title="Rename conversation">✎</button>
                    <button type="button" data-action="delete" title="Delete conversation">×</button>
                </div>
            </div>`;
    }).join("");
}

async function loadConversations(selectFirst = true) {
    const data = await chatApiRequest("/v1/conversations?limit=100");
    state.conversations = data.conversations || [];

    renderConversations();

    if (state.activeConversationId &&
        !state.conversations.some(c => c.id === state.activeConversationId)) {
        state.activeConversationId = null;
    }

    if (state.activeConversationId) {
        await selectConversation(state.activeConversationId);
    } else if (selectFirst && state.conversations.length) {
        await selectConversation(state.conversations[0].id);
    } else {
        $("chat-messages").innerHTML = `
            <div class="chat-welcome">
                <div class="chat-welcome-icon">✧</div>
                <h2>How can I help you today?</h2>
                <p>Start a new conversation or select one from your history.</p>
            </div>`;
        setChatComposerEnabled(false);
    }

    renderConversations();
}

function renderConversationMessages(messages) {
    const container = $("chat-messages");

    if (!messages.length) {
        container.innerHTML = `
            <div class="chat-welcome">
                <div class="chat-welcome-icon">✧</div>
                <h2>How can I help you today?</h2>
                <p>Ask a question, explore an idea, or work on a project.</p>
            </div>`;
        return;
    }

    container.innerHTML = messages.map((message) => `
        <article class="chat-message ${message.role === "user" ? "user" : "assistant"}">
            <div class="chat-message-role">${message.role === "user" ? "You" : "Assistant"}</div>
            <div class="chat-message-content"></div>
            ${message.model ? `<div class="chat-message-model">${escapeHTML(message.model)}</div>` : ""}
        </article>
    `).join("");

    container.querySelectorAll(".chat-message-content").forEach((element, index) => {
        renderMarkdownInto(element, messages[index].content);
    });

    container.scrollTop = container.scrollHeight;
}

async function selectConversation(conversationId) {
    const data = await chatApiRequest(
        `/v1/conversations/${encodeURIComponent(conversationId)}`
    );

    state.activeConversationId = conversationId;
    renderConversationMessages(data.messages || []);
    renderConversations();
    setChatComposerEnabled(true);
}


function appendChatMessage(role, content = "", model = "") {
    const container = $("chat-messages");
    const article = document.createElement("article");

    article.className = `chat-message ${role === "user" ? "user" : "assistant"}`;

    const roleElement = document.createElement("div");
    roleElement.className = "chat-message-role";
    roleElement.textContent = role === "user" ? "You" : "Assistant";

    const contentElement = document.createElement("div");
    contentElement.className = "chat-message-content";
    renderMarkdownInto(contentElement, content);

    article.append(roleElement, contentElement);

    let modelElement = null;

    if (model) {
        modelElement = document.createElement("div");
        modelElement.className = "chat-message-model";
        modelElement.textContent = model;
        article.appendChild(modelElement);
    }

    container.appendChild(article);
    container.scrollTop = container.scrollHeight;

    return { article, contentElement, modelElement };
}


async function sendChatMessage() {
    const input = $("chat-input");
    const sendButton = $("send-message");
    const content = input.value.trim();

    if (!content || !state.apiKey || !state.activeConversationId) {
        return;
    }

    if (sendChatMessage.inProgress) {
        return;
    }

    sendChatMessage.inProgress = true;

    input.value = "";
    input.disabled = true;
    sendButton.disabled = true;
    sendButton.textContent = "Sending...";

    // Show the user's message immediately.
    appendChatMessage("user", content);

    const assistantMessage = appendChatMessage("assistant", "");
    assistantMessage.contentElement.textContent = "Thinking...";

    let assistantContent = "";
    let completed = false;

    try {
        const response = await fetch("/v1/chat/completions", {
            method: "POST",
            headers: {
                "Authorization": `Bearer ${state.apiKey}`,
                "Content-Type": "application/json",
                "Accept": "text/event-stream"
            },
            body: JSON.stringify({
                model: "auto",
                stream: true,
                conversation_id: state.activeConversationId,
                messages: [
                    { role: "user", content }
                ]
            }),
            cache: "no-store"
        });

        if (!response.ok) {
            const detail = await response.text();
            throw new Error(
                `Chat request failed (${response.status}): ${detail.slice(0, 400)}`
            );
        }

        if (!response.body) {
            throw new Error("The browser does not support response streaming.");
        }

        const selectedModel = response.headers.get("X-Router-Model");

        if (selectedModel) {
            assistantMessage.modelElement = document.createElement("div");
            assistantMessage.modelElement.className = "chat-message-model";
            assistantMessage.modelElement.textContent = selectedModel;
            assistantMessage.article.appendChild(assistantMessage.modelElement);
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        function processSSEEvent(eventText) {
            const dataLines = eventText
                .split(/\r?\n/)
                .filter(line => line.startsWith("data:"))
                .map(line => line.slice(5).trim());

            if (!dataLines.length) return;

            const raw = dataLines.join("\n");

            if (raw === "[DONE]") {
                completed = true;
                return;
            }

            let chunk;

            try {
                chunk = JSON.parse(raw);
            } catch (error) {
                throw new Error("Invalid streaming response received from the server.");
            }

            // The backend sends this event only after the retry stream
            // has been successfully opened. Discard the previous truncated
            // attempt so the user sees only the final answer.
            if (chunk.type === "stream_reset") {
                assistantContent = "";
                assistantMessage.contentElement.textContent = "";
                return;
            }

            if (chunk.error) {
                throw new Error(
                    chunk.error.message || "The assistant stream returned an error."
                );
            }

            const delta = chunk.choices?.[0]?.delta;
            const text = delta?.content;

            if (typeof text === "string" && text.length) {
                assistantContent += text;
                renderMarkdownInto(
                    assistantMessage.contentElement,
                    assistantContent
                );

                $("chat-messages").scrollTop =
                    $("chat-messages").scrollHeight;
            }
        }

        while (true) {
            const { value, done } = await reader.read();

            if (done) break;

            buffer += decoder.decode(value, { stream: true });

            const events = buffer.split(/\r?\n\r?\n/);
            buffer = events.pop() || "";

            for (const eventText of events) {
                processSSEEvent(eventText);
            }
        }

        buffer += decoder.decode();

        if (buffer.trim()) {
            processSSEEvent(buffer);
        }

        if (!completed) {
            throw new Error("The response stream ended before completion.");
        }

        if (!assistantContent.trim()) {
            throw new Error("The assistant returned an empty response.");
        }

        // Reload the saved conversation only after successful completion.
        await loadConversations(false);

    } catch (error) {
        console.error("Chat streaming failed:", error);

        // Reload persisted messages. The backend saves the user message
        // before streaming, but does not save incomplete assistant answers.
        try {
            await loadConversations(false);
        } catch (reloadError) {
            console.error("Conversation reload failed:", reloadError);
        }

        // Remove the temporary assistant response so partial output is
        // never mistaken for a completed answer.
        assistantMessage.article.remove();

        appendChatMessage(
            "assistant",
            `Unable to complete the response: ${error.message}`
        );

    } finally {
        sendChatMessage.inProgress = false;

        input.disabled = !state.connected || !state.activeConversationId;
        sendButton.disabled = input.disabled;
        sendButton.textContent = "Send";

        if (!input.disabled) {
            input.focus();
        }
    }
}


async function createConversation() {
    const data = await chatApiRequest(
        "/v1/conversations",
        "POST",
        { title: "New chat" }
    );

    state.activeConversationId = data.id;
    await loadConversations(false);
    await selectConversation(data.id);
    $("chat-input").focus();
}

async function renameConversation(conversationId) {
    const conversation = state.conversations.find(c => c.id === conversationId);
    if (!conversation) return;

    const title = window.prompt("Enter a new conversation title:", conversation.title);
    if (title === null) return;

    const cleanTitle = title.trim();
    if (!cleanTitle) {
        window.alert("Conversation title cannot be empty.");
        return;
    }

    await chatApiRequest(
        `/v1/conversations/${encodeURIComponent(conversationId)}`,
        "PATCH",
        { title: cleanTitle }
    );

    await loadConversations(false);
}

async function deleteConversation(conversationId) {
    const conversation = state.conversations.find(c => c.id === conversationId);
    if (!conversation) return;

    if (!window.confirm(`Delete "${conversation.title}"? This cannot be undone.`)) {
        return;
    }

    await chatApiRequest(
        `/v1/conversations/${encodeURIComponent(conversationId)}`,
        "DELETE"
    );

    if (state.activeConversationId === conversationId) {
        state.activeConversationId = null;
    }

    await loadConversations(true);
}

function handleConversationListClick(event) {
    const button = event.target.closest("[data-action]");
    if (!button) return;

    const item = button.closest("[data-conversation-id]");
    if (!item) return;

    const conversationId = item.dataset.conversationId;
    const action = button.dataset.action;

    if (sendChatMessage.inProgress && action === "select") {
        window.alert("Please wait for the current response to finish.");
        return;
    }

    const actions = {
        select: () => selectConversation(conversationId),
        rename: () => renameConversation(conversationId),
        delete: () => deleteConversation(conversationId)
    };

    Promise.resolve(actions[action]?.()).catch(error => {
        window.alert(error.message);
        console.error("Conversation action failed:", error);
    });
}

function showPage(pageName) {
    document.querySelectorAll(".page").forEach((page) => {
        page.classList.remove("active");
    });

    document.querySelectorAll(".nav-item").forEach((button) => {
        button.classList.toggle(
            "active",
            button.dataset.page === pageName
        );
    });

    const page = $(`${pageName}-page`);
    if (page) page.classList.add("active");

    const titles = {
        chat: "Personal Assistant",
        overview: "Dashboard Overview",
        models: "Configured Models",
        allocations: "Model Allocations",
        usage: "Usage Analytics",
        activity: "Routing Activity"
    };

    $("page-title").textContent = titles[pageName] || "Dashboard";
    $("page-breadcrumb").textContent = pageName.toUpperCase();
}

function openConnectModal() {
    $("connect-modal").classList.remove("hidden");
    $("connect-error").textContent = "";
    $("api-key").focus();
}

function closeConnectModal() {
    $("connect-modal").classList.add("hidden");
    $("connect-error").textContent = "";
}

async function refreshDashboard() {
    if (!state.apiKey) {
        openConnectModal();
        return;
    }

    setLoading(true);

    try {
        const [overview, allocations, usage, activity] = await Promise.all([
            apiRequest(API.overview),
            apiRequest(API.allocations),
            apiRequest(API.usage),
            apiRequest(API.activity)
        ]);

        state.overview = overview;
        state.allocations = allocations.allocations || [];
        state.usage = usage.models || [];
        state.activities = activity.activities || [];

        renderDashboard();

        $("last-updated").textContent =
            "Updated " + new Date().toLocaleTimeString();

        setConnectionStatus(true, "Connected");
    } catch (error) {
        state.apiKey = "";
        sessionStorage.removeItem("routerApiKey");
        setConnectionStatus(false, "Disconnected");
        openConnectModal();
        $("connect-error").textContent = error.message;
    } finally {
        setLoading(false);
    }
}

document.querySelectorAll(".nav-item").forEach((button) => {
    button.addEventListener("click", () => {
        showPage(button.dataset.page);
    });
});


$("send-message").addEventListener("click", () => {
    sendChatMessage().catch(error => {
        console.error("Unexpected chat send error:", error);
    });
});

$("chat-input").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();

        sendChatMessage().catch(error => {
            console.error("Unexpected chat send error:", error);
        });
    }
});


$("new-chat-button").addEventListener("click", async () => {
    try {
        await createConversation();
    } catch (error) {
        window.alert(error.message);
        console.error("Create conversation failed:", error);
    }
});

$("conversation-list").addEventListener("click", (event) => {
    if (event.target.closest("#retry-conversations")) {
        loadConversations(true).catch(error => {
            console.error("Conversation retry failed:", error);
        });
        return;
    }

    handleConversationListClick(event);
});

$("connect-button").addEventListener("click", openConnectModal);
$("refresh-button").addEventListener("click", refreshDashboard);
$("close-modal").addEventListener("click", closeConnectModal);
$("cancel-connect").addEventListener("click", closeConnectModal);

$("allocation-search").addEventListener("input", () => {
    renderAllocations(state.allocations);
});

$("allocation-filter").addEventListener("change", () => {
    renderAllocations(state.allocations);
});

$("submit-connect").addEventListener("click", async () => {
    const key = $("api-key").value;

    $("connect-error").textContent = "";

    try {
        await connectToAPI(key);
    } catch (error) {
        $("connect-error").textContent = error.message;
    }
});

$("api-key").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
        $("submit-connect").click();
    }
});

$("connect-modal").addEventListener("click", (event) => {
    if (event.target === $("connect-modal")) {
        closeConnectModal();
    }
});

showPage("chat");


// Restore the API connection after a page refresh within this browser tab.
async function restoreSession() {
    const savedKey = sessionStorage.getItem("routerApiKey");

    if (!savedKey) {
        return;
    }

    try {
        await connectToAPI(savedKey);
    } catch (error) {
        console.warn("Saved Router API session could not be restored:", error.message);
        sessionStorage.removeItem("routerApiKey");
    }
}

restoreSession();
