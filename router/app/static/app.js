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
        setConnectionStatus(true, "Connected");

        $("last-updated").textContent =
            "Updated " + new Date().toLocaleTimeString();

        $("connect-modal").classList.add("hidden");
        $("api-key").value = "";
        $("connect-error").textContent = "";

        return true;
    } catch (error) {
        state.apiKey = "";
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

showPage("overview");
