// Chat view. Sends messages to POST /api/conversation/message and renders
// whatever comes back — no AI logic, no mood logic, lives here. Every
// piece of "intelligence" in a reply (message text, mood, relationship
// stage, emotional_expression) is produced server-side; this module only
// draws it, including brief conversation-driven character states
// (listening while typing, thinking while awaiting a reply).

import * as api from "./api.js";
import { toast, friendlyErrorMessage } from "./ui.js";
import {
    setThinking,
    playTalkAnimation,
    playActionAnimation,
    setListening,
    setThinkingCharacter,
    flashExpression,
} from "./character.js";
import { applySnapshot } from "./home.js";
import { getLanguage, getEnglishPracticeMode } from "./preferences.js";
import { refreshActiveTimers } from "./timers.js";

const TOOL_ICONS = {
    "browser.open_url": "🌐",
    "timer.create": "⏱",
    "file.search": "🔍",
    "application.open": "🚀",
    "file.open": "📄",
    "file.move": "📦",
    "file.rename": "✏️",
};

const messagesEl = document.getElementById("chat-messages");
const emptyEl = document.getElementById("chat-empty");
const formEl = document.getElementById("chat-form");
const inputEl = document.getElementById("chat-input");
const sendBtn = document.getElementById("chat-send-btn");
const newChatBtn = document.getElementById("new-chat-btn");

let sending = false;
let listeningTimer = null;

export async function initChat() {
    formEl.addEventListener("submit", onSubmit);
    inputEl.addEventListener("keydown", onKeydown);
    inputEl.addEventListener("input", onTyping);

    newChatBtn.addEventListener("click", onNewConversation);

    await loadHistory();
}

async function loadHistory() {
    try {
        const messages = await api.getRecentMessages(30);
        if (messages.length === 0) return; // keep the empty state visible

        emptyEl.hidden = true;
        for (const m of messages) {
            appendBubble(m.role, m.content, m.timestamp);
        }
        scrollToBottom();
    } catch (err) {
        toast(friendlyErrorMessage(err), { type: "error" });
    }
}

function onKeydown(e) {
    if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        formEl.requestSubmit();
    }
}

function onTyping() {
    autoGrow();
    setListening(true);
    window.clearTimeout(listeningTimer);
    listeningTimer = window.setTimeout(() => setListening(false), 1500);
}

function autoGrow() {
    inputEl.style.height = "auto";
    inputEl.style.height = `${Math.min(inputEl.scrollHeight, 120)}px`;
}

async function onSubmit(e) {
    e.preventDefault();
    if (sending) return;

    const content = inputEl.value.trim();
    if (!content) return;

    inputEl.value = "";
    autoGrow();
    await sendMessageFlow(content);
}

/** Entry point for messages sent from outside the Chat view (Home's
 * composer and assistant quick-action buttons) — same pipeline, same
 * rendering, no duplicated logic. Navigates to Chat so the person sees
 * the exchange happen. */
export async function sendPrefilled(content) {
    window.location.hash = "chat";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
    await sendMessageFlow(content);
}

async function sendMessageFlow(content) {
    emptyEl.hidden = true;
    appendBubble("user", content, new Date().toISOString());
    scrollToBottom();
    await sendWithThinkingState(content);
}

async function sendWithThinkingState(content) {
    sending = true;
    sendBtn.disabled = true;
    setListening(false);
    window.clearTimeout(listeningTimer);
    const thinkingRow = appendThinkingIndicator();
    setThinking(true);
    setThinkingCharacter(true);

    let permissionCardShown = false;
    try {
        const data = await api.sendMessage(content, {
            language: getLanguage(),
            englishPracticeMode: getEnglishPracticeMode(),
        });
        thinkingRow.remove();
        setThinking(false);
        setThinkingCharacter(false);
        permissionCardShown = Boolean(data.permission_required);
        renderOrchestratorResult(data);
    } catch (err) {
        thinkingRow.remove();
        setThinking(false);
        setThinkingCharacter(false);
        appendErrorRow(content, friendlyErrorMessage(err));
        scrollToBottom();
    } finally {
        sending = false;
        sendBtn.disabled = false;
        // When a permission card just appeared, renderOrchestratorResult
        // (via appendPermissionCard) already moved focus to its Allow
        // button on purpose — the person needs to decide Allow/Cancel
        // before typing again. Refocusing the chat input here would
        // silently steal that focus back, breaking keyboard navigation
        // for exactly the control that matters most (approving a real
        // action on the person's computer). Caught by real Playwright
        // keyboard-focus verification, not assumed.
        if (!permissionCardShown) {
            inputEl.focus();
        }
    }
}

/** Shared by the normal send flow and the permission approve/deny flow
 * (see onPermissionDecision) — one rendering path for "here's what
 * happened," regardless of whether it happened immediately or after the
 * person clicked Allow on a permission card. */
function renderOrchestratorResult(data) {
    if (data.permission_required) {
        appendPermissionCard(data.permission_required);
    } else if (data.tool_activity) {
        // Tool activity, if any, renders as a small friendly chip ABOVE
        // Lumi's reply — never raw tool JSON.
        appendToolActivity(data.tool_activity);
        if (data.tool_activity.tool === "timer.create" && data.tool_activity.success) {
            refreshActiveTimers();
        }
    }

    if (data.message) {
        appendBubble("lumi", data.message, new Date().toISOString(), { fallback: data.used_fallback });
    }
    scrollToBottom();

    playTalkAnimation();
    playActionAnimation("talking");
    applySnapshot(data);

    if (data.emotional_expression) flashExpression(data.emotional_expression);

    if (data.used_fallback) {
        toast("Lumi answered without her AI provider right now, but she's still here.", { type: "info" });
    }
}

function appendBubble(role, content, timestamp, { fallback = false } = {}) {
    const row = document.createElement("div");
    row.className = `msg-row ${role}${fallback ? " fallback" : ""}`;

    const bubble = document.createElement("div");
    bubble.className = "msg-bubble";
    bubble.textContent = content;
    row.appendChild(bubble);

    if (timestamp) {
        const time = document.createElement("div");
        time.className = "msg-time";
        time.textContent = formatTime(timestamp);
        row.appendChild(time);
    }

    messagesEl.appendChild(row);
    return row;
}

function appendThinkingIndicator() {
    const row = document.createElement("div");
    row.className = "thinking-row";
    row.setAttribute("aria-label", "Lumi is thinking");
    row.innerHTML = `<span class="thinking-dot"></span><span class="thinking-dot"></span><span class="thinking-dot"></span>`;
    messagesEl.appendChild(row);
    scrollToBottom();
    return row;
}

/** A small, friendly note about what Lumi just did — never the raw
 * ToolResult JSON. `summary` is already plain language by the time it
 * gets here (see conversation_orchestrator.py's _summarize_tool_result);
 * this just capitalizes it, prefixes "Lumi", and picks an icon. */
function appendToolActivity(activity) {
    const row = document.createElement("div");
    row.className = `tool-activity-row${activity.success ? "" : " failed"}`;
    const icon = TOOL_ICONS[activity.tool] || "🔧";
    const text = activity.summary.charAt(0).toUpperCase() + activity.summary.slice(1);
    row.innerHTML = `<span class="tool-activity-icon" aria-hidden="true">${icon}</span><span>Lumi ${escapeForText(text)}</span>`;
    messagesEl.appendChild(row);
    scrollToBottom();
}

/** Renders a permission confirmation card for a medium/high-risk action
 * — Lumi has NOT done anything yet. Allow/Cancel call the real backend
 * endpoints (POST .../permission/<token>/approve|deny); nothing here
 * decides whether the action is safe — that decision already happened
 * server-side (app/permissions/), this is purely the confirmation UI.
 * Only the token is ever sent back, never the tool name or arguments —
 * see app/permissions/manager.py for why that matters. */
function appendPermissionCard(permission) {
    const row = document.createElement("div");
    row.className = "permission-card";
    row.setAttribute("role", "group");
    row.setAttribute("aria-label", "Lumi needs your permission");

    row.innerHTML = `
        <div class="permission-card-header">
            <span class="permission-card-icon" aria-hidden="true">🌙</span>
            <span class="permission-card-title">Lumi needs your permission</span>
        </div>
        <div class="permission-card-summary">${escapeForText(permission.summary)}</div>
        <div class="permission-card-note">This action will make a real change on your computer.</div>
        <div class="permission-card-actions">
            <button type="button" class="permission-cancel-btn">Cancel</button>
            <button type="button" class="permission-allow-btn">Allow</button>
        </div>
    `;

    const allowBtn = row.querySelector(".permission-allow-btn");
    const cancelBtn = row.querySelector(".permission-cancel-btn");

    allowBtn.addEventListener("click", () => onPermissionDecision(permission.token, "approve", row));
    cancelBtn.addEventListener("click", () => onPermissionDecision(permission.token, "deny", row));

    messagesEl.appendChild(row);
    scrollToBottom();
    allowBtn.focus();
}

async function onPermissionDecision(token, decision, cardRow) {
    const buttons = cardRow.querySelectorAll("button");
    buttons.forEach((b) => (b.disabled = true));

    try {
        const data = decision === "approve" ? await api.approvePermission(token) : await api.denyPermission(token);
        cardRow.classList.add("resolved");
        cardRow.querySelector(".permission-card-actions").remove();
        renderOrchestratorResult(data);
    } catch (err) {
        buttons.forEach((b) => (b.disabled = false));
        toast(friendlyErrorMessage(err), { type: "error" });
    }
}

function escapeForText(text) {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
}

function appendErrorRow(originalContent, message) {
    const row = document.createElement("div");
    row.className = "msg-error-row";
    row.setAttribute("role", "alert");

    const text = document.createElement("span");
    text.textContent = message;

    const retryBtn = document.createElement("button");
    retryBtn.type = "button";
    retryBtn.textContent = "Retry";
    retryBtn.addEventListener("click", () => {
        row.remove();
        sendWithThinkingState(originalContent);
    });

    row.appendChild(text);
    row.appendChild(retryBtn);
    messagesEl.appendChild(row);
}

async function onNewConversation() {
    try {
        await api.startNewConversation();
        clearChatView();
        toast("Started a new conversation.");
        inputEl.focus();
    } catch (err) {
        toast(friendlyErrorMessage(err), { type: "error" });
    }
}

/** Exported so Settings can clear the chat view's DOM after "Forget
 * Everything" — the backend deletes conversations, but nothing else was
 * refreshing this view's stale DOM afterward without this. */
export function clearChatView() {
    messagesEl.querySelectorAll(".msg-row, .msg-error-row, .thinking-row, .tool-activity-row, .permission-card").forEach((el) => el.remove());
    emptyEl.hidden = false;
}

function scrollToBottom() {
    messagesEl.scrollTop = messagesEl.scrollHeight;
}

/** Exposed for the desktop shell's global hotkey (Phase 8) — focuses the
 * chat input without navigating away if already on the Chat view. Inert
 * for web users; only ever called via pywebview's evaluate_js from
 * desktop/hotkey.py's trigger handler. */
export function focusInput() {
    inputEl.focus();
}

function formatTime(isoString) {
    try {
        const d = new Date(isoString);
        return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    } catch {
        return "";
    }
}
