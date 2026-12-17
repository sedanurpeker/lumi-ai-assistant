// Memory view: lists what Lumi remembers, lets the person edit or delete
// individual memories, ask why something is remembered, or clear
// everything. Talks to the existing memory API only — no memory logic
// (confidence, importance, supersession) is computed here; every label
// comes directly from what the backend already returns.

import * as api from "./api.js";
import { toast, confirmDialog, friendlyErrorMessage, escapeHtml } from "./ui.js";

const listEl = document.getElementById("memory-list");
const clearBtn = document.getElementById("memory-clear-btn");

const TYPE_INFO = {
    semantic: { icon: "🧠", label: "Fact" },
    episodic: { icon: "📅", label: "Event" },
    preference: { icon: "💜", label: "Preference" },
    goal: { icon: "🎯", label: "Goal" },
};

export function initMemory() {
    clearBtn.addEventListener("click", onClearAll);
}

export async function loadMemories() {
    try {
        const memories = await api.listMemories();
        render(memories);
    } catch (err) {
        toast(friendlyErrorMessage(err), { type: "error" });
    }
}

function render(memories) {
    if (memories.length === 0) {
        listEl.innerHTML = `
            <div class="empty-state">
                <div class="empty-state-icon" aria-hidden="true">🌙</div>
                <div class="empty-state-title">Nothing here yet</div>
                <p class="empty-state-text">As you talk with Lumi, things worth remembering will show up here.</p>
            </div>`;
        return;
    }

    listEl.innerHTML = "";
    for (const memory of memories) {
        listEl.appendChild(renderCard(memory));
    }
}

function confidenceLabel(confidence) {
    if (confidence >= 0.7) return "High confidence";
    if (confidence >= 0.4) return "Moderate confidence";
    return "Low confidence";
}

function renderCard(memory) {
    const card = document.createElement("div");
    card.className = `memory-card${memory.superseded ? " superseded" : ""}`;
    card.dataset.id = memory.id;

    const typeInfo = TYPE_INFO[memory.memory_type] || { icon: "💭", label: memory.memory_type };

    card.innerHTML = `
        <div class="memory-card-top">
            <span class="memory-type-badge">${typeInfo.icon} ${escapeHtml(typeInfo.label)}</span>
            <span class="memory-confidence-badge">${confidenceLabel(memory.confidence)}</span>
        </div>
        ${memory.superseded ? `<div class="memory-superseded-note">Previous ${escapeHtml(typeInfo.label.toLowerCase())}</div>` : ""}
        <div class="memory-card-content">
            <span class="content-text">${escapeHtml(memory.content)}</span>
        </div>
        <div class="memory-card-actions">
            <button type="button" class="explain-btn">Why do you remember this?</button>
            <button type="button" class="edit-btn">Edit</button>
            <button type="button" class="delete-btn">Delete</button>
        </div>
        <div class="memory-explanation" hidden></div>
    `;

    card.querySelector(".explain-btn").addEventListener("click", () => onExplain(memory.id, card));
    card.querySelector(".edit-btn").addEventListener("click", () => enterEditMode(card, memory));
    card.querySelector(".delete-btn").addEventListener("click", () => onDelete(memory.id, card));

    return card;
}

async function onExplain(id, card) {
    const explanationEl = card.querySelector(".memory-explanation");
    const btn = card.querySelector(".explain-btn");

    // Toggle closed if already open and successfully showing text.
    if (!explanationEl.hidden && explanationEl.dataset.state === "loaded") {
        explanationEl.hidden = true;
        return;
    }

    explanationEl.hidden = false;
    explanationEl.dataset.state = "loading";
    explanationEl.textContent = "Thinking back...";
    btn.disabled = true;

    try {
        const data = await api.explainMemory(id);
        explanationEl.dataset.state = "loaded";
        explanationEl.textContent = data.explanation;
    } catch (err) {
        explanationEl.dataset.state = "error";
        explanationEl.textContent = "Couldn't check that right now.";
    } finally {
        btn.disabled = false;
    }
}

function enterEditMode(card, memory) {
    const contentDiv = card.querySelector(".memory-card-content");
    contentDiv.innerHTML = `<textarea rows="3">${escapeHtml(memory.content)}</textarea>`;
    const textarea = contentDiv.querySelector("textarea");
    textarea.focus();
    textarea.setSelectionRange(textarea.value.length, textarea.value.length);

    const actions = card.querySelector(".memory-card-actions");
    actions.innerHTML = `
        <button type="button" class="cancel-edit-btn">Cancel</button>
        <button type="button" class="save-edit-btn">Save</button>
    `;

    actions.querySelector(".cancel-edit-btn").addEventListener("click", () => loadMemories());
    actions.querySelector(".save-edit-btn").addEventListener("click", () => onSaveEdit(memory.id, textarea.value));
}

async function onSaveEdit(id, newContent) {
    const content = newContent.trim();
    if (!content) {
        toast("A memory can't be empty.", { type: "error" });
        return;
    }
    try {
        await api.updateMemory(id, { content });
        toast("Memory updated.");
        loadMemories();
    } catch (err) {
        toast(friendlyErrorMessage(err), { type: "error" });
    }
}

async function onDelete(id, card) {
    const confirmed = await confirmDialog({
        title: "Delete this memory?",
        text: "Lumi will forget this completely. This can't be undone.",
        confirmLabel: "Delete",
    });
    if (!confirmed) return;

    try {
        await api.deleteMemory(id);
        card.remove();
        if (!listEl.children.length) render([]);
        toast("Memory deleted.");
    } catch (err) {
        toast(friendlyErrorMessage(err), { type: "error" });
    }
}

async function onClearAll() {
    const confirmed = await confirmDialog({
        title: "Clear everything Lumi remembers?",
        text: "This permanently deletes all of Lumi's memories. This can't be undone.",
        confirmLabel: "Clear all",
    });
    if (!confirmed) return;

    try {
        await api.clearAllMemories();
        render([]);
        toast("All memories cleared.");
    } catch (err) {
        toast(friendlyErrorMessage(err), { type: "error" });
    }
}
