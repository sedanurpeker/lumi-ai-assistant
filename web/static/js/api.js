// Thin client for the Lumi backend. Every function here just calls an
// existing API endpoint and normalizes the result/error shape — no
// decision logic, no AI logic, nothing the backend doesn't already do.
// See app/api/*.py for what each endpoint actually does.

export class ApiError extends Error {
    constructor(message, { status = null, cause = null } = {}) {
        super(message);
        this.name = "ApiError";
        this.status = status;
        this.cause = cause;
    }
}

async function request(path, options = {}) {
    let response;
    try {
        response = await fetch(path, {
            headers: options.body ? { "Content-Type": "application/json" } : undefined,
            ...options,
        });
    } catch (networkError) {
        throw new ApiError("Lumi's server can't be reached right now.", { cause: networkError });
    }

    let data = null;
    try {
        data = await response.json();
    } catch {
        // some endpoints (e.g. delete) may return non-JSON or empty bodies; that's fine
    }

    if (!response.ok) {
        const message = (data && data.error) || `Request failed (${response.status}).`;
        throw new ApiError(message, { status: response.status });
    }

    return data;
}

// ---- Lumi state ----
export const getLumiSnapshot = () => request("/api/lumi");
export const tickLumi = () => request("/api/lumi/tick");
export const performAction = (action) => request(`/api/lumi/action/${encodeURIComponent(action)}`, { method: "POST" });
export const resetLumi = () => request("/api/lumi/reset", { method: "POST" });
export const forgetEverything = () => request("/api/lumi/forget-everything", { method: "POST" });

// ---- Conversation ----
export const sendMessage = (content, { language = "auto", englishPracticeMode = false } = {}) =>
    request("/api/conversation/message", {
        method: "POST",
        body: JSON.stringify({ content, language, english_practice_mode: englishPracticeMode }),
    });
export const getRecentMessages = (limit = 30) => request(`/api/conversation/recent?limit=${limit}`);
export const startNewConversation = () => request("/api/conversation/new", { method: "POST" });

// ---- Permissions (Phase 9) ----
// Only the token is ever sent — never a tool name or arguments. The
// backend re-executes the exact validated request that was stored when
// the permission card was created; nothing here could change what runs
// even if it tried. See app/permissions/manager.py.
export const approvePermission = (token) => request(`/api/conversation/permission/${encodeURIComponent(token)}/approve`, { method: "POST" });
export const denyPermission = (token) => request(`/api/conversation/permission/${encodeURIComponent(token)}/deny`, { method: "POST" });

// ---- Memory ----
export const listMemories = () => request("/api/memory");
export const updateMemory = (id, patch) =>
    request(`/api/memory/${id}`, { method: "PATCH", body: JSON.stringify(patch) });
export const deleteMemory = (id) => request(`/api/memory/${id}`, { method: "DELETE" });
export const clearAllMemories = () => request("/api/memory", { method: "DELETE" });
export const explainMemory = (id) => request(`/api/memory/${id}/explain`);

// ---- System ----
export const getSystemInfo = () => request("/api/system/info");

// ---- Timers (Phase 6) ----
// No "create timer" call here on purpose — timers are created by the AI
// deciding to call timer.create via the tool system, never by the
// frontend calling a timer-creation endpoint directly. See
// app/api/timer_routes.py.
export const listTimers = () => request("/api/timers");
export const cancelTimer = (id) => request(`/api/timers/${id}/cancel`, { method: "POST" });
