// Active-timer area. Timers are only ever CREATED by the AI deciding to
// call timer.create through the tool system (see api.js's comment on
// listTimers/cancelTimer — there's no "create timer" call here on
// purpose). This module only reads and displays what the backend already
// persisted, plus lets the person cancel one.

import * as api from "./api.js";

const POLL_MS = 5000;
const container = document.getElementById("active-timers");

let pollTimer = null;

export function initTimers() {
    refreshActiveTimers();
    window.clearInterval(pollTimer);
    pollTimer = window.setInterval(refreshActiveTimers, POLL_MS);
}

export async function refreshActiveTimers() {
    if (!container) return;
    try {
        const timers = await api.listTimers();
        render(timers);
    } catch {
        // decorative area; fail silently rather than toasting on every poll
    }
}

function render(timers) {
    if (!timers.length) {
        container.hidden = true;
        container.innerHTML = "";
        return;
    }

    container.hidden = false;
    container.innerHTML = "";

    for (const timer of timers) {
        const chip = document.createElement("div");
        chip.className = "timer-chip";

        const label = document.createElement("span");
        label.className = "timer-chip-label";
        label.textContent = `⏱ ${timer.label ? `${timer.label} — ` : ""}${formatRemaining(timer.remaining_seconds)}`;

        const cancelBtn = document.createElement("button");
        cancelBtn.type = "button";
        cancelBtn.className = "timer-chip-cancel";
        cancelBtn.setAttribute("aria-label", "Cancel timer");
        cancelBtn.textContent = "✕";
        cancelBtn.addEventListener("click", async () => {
            try {
                await api.cancelTimer(timer.id);
                refreshActiveTimers();
            } catch {
                // silent — the next poll will reconcile the displayed state either way
            }
        });

        chip.appendChild(label);
        chip.appendChild(cancelBtn);
        container.appendChild(chip);
    }
}

function formatRemaining(totalSeconds) {
    const minutes = Math.floor(totalSeconds / 60);
    const seconds = totalSeconds % 60;
    return `${minutes}:${String(seconds).padStart(2, "0")}`;
}
