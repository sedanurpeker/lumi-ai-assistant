// Active-timer area. Timers are only ever CREATED by the AI deciding to
// call timer.create through the tool system (see api.js's comment on
// listTimers/cancelTimer — there's no "create timer" call here on
// purpose). This module only reads and displays what the backend already
// persisted, plus lets the person cancel one.

import * as api from "./api.js";
import { toast } from "./ui.js";

const POLL_MS = 5000;
const container = document.getElementById("active-timers");

let pollTimer = null;

// Timers the page has seen while running. The backend only lists RUNNING
// timers, so a timer that vanishes from the list without being cancelled
// here has finished — that is the moment to alert. (Found in live use: the
// web version used to drop a finished timer's chip with no signal at all.)
// Limitation, documented in the README: this needs the page to be open.
const known = new Map(); // id -> { label, endsAt, cancelled, alerted }
const TICK_MS = 1000;
let tickTimer = null;
let titleFlashTimer = null;
const ORIGINAL_TITLE = document.title;

export function initTimers() {
    refreshActiveTimers();
    window.clearInterval(pollTimer);
    pollTimer = window.setInterval(refreshActiveTimers, POLL_MS);
    window.clearInterval(tickTimer);
    tickTimer = window.setInterval(checkDueTimers, TICK_MS);
    window.addEventListener("focus", stopTitleFlash);
}

export async function refreshActiveTimers() {
    if (!container) return;
    try {
        const timers = await api.listTimers();
        reconcile(timers);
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
            const entry = known.get(timer.id);
            if (entry) entry.cancelled = true;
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

// ---- finished-timer alerts -------------------------------------------------

function reconcile(timers) {
    const activeIds = new Set(timers.map((t) => t.id));

    for (const timer of timers) {
        const existing = known.get(timer.id);
        const endsAt = Date.now() + timer.remaining_seconds * 1000;
        if (existing) {
            existing.endsAt = endsAt; // resync with the server each poll
        } else {
            known.set(timer.id, { label: timer.label || "", endsAt, cancelled: false, alerted: false });
        }
    }

    for (const [id, entry] of known) {
        if (!activeIds.has(id)) {
            if (!entry.cancelled && !entry.alerted) fireAlert(entry);
            known.delete(id);
        }
    }

    if (timers.length) armNotificationPermission();
}

function checkDueTimers() {
    const now = Date.now();
    for (const entry of known.values()) {
        if (!entry.alerted && !entry.cancelled && entry.endsAt <= now) {
            fireAlert(entry);
        }
    }
}

function fireAlert(entry) {
    if (entry.alerted) return;
    entry.alerted = true;

    const text = entry.label ? `⏱ Time's up: ${entry.label}` : "⏱ Time's up!";
    toast(text, { duration: 30000 });
    beep();
    flashTitle(text);

    try {
        if ("Notification" in window && Notification.permission === "granted") {
            new Notification("Lumi", { body: text });
        }
    } catch {
        // notifications are a bonus; the in-page alert above already fired
    }
}

function beep() {
    try {
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        if (!AudioCtx) return;
        const ctx = new AudioCtx();
        const now = ctx.currentTime;
        for (let i = 0; i < 3; i += 1) {
            const osc = ctx.createOscillator();
            const gain = ctx.createGain();
            osc.type = "sine";
            osc.frequency.value = 880;
            gain.gain.setValueAtTime(0.0001, now + i * 0.35);
            gain.gain.exponentialRampToValueAtTime(0.2, now + i * 0.35 + 0.02);
            gain.gain.exponentialRampToValueAtTime(0.0001, now + i * 0.35 + 0.25);
            osc.connect(gain);
            gain.connect(ctx.destination);
            osc.start(now + i * 0.35);
            osc.stop(now + i * 0.35 + 0.3);
        }
        window.setTimeout(() => ctx.close().catch(() => {}), 1500);
    } catch {
        // autoplay policy or no audio device: silent fallback is fine
    }
}

function flashTitle(text) {
    stopTitleFlash();
    if (document.hasFocus()) return;
    let on = true;
    titleFlashTimer = window.setInterval(() => {
        document.title = on ? text : ORIGINAL_TITLE;
        on = !on;
    }, 1000);
}

function stopTitleFlash() {
    if (titleFlashTimer) {
        window.clearInterval(titleFlashTimer);
        titleFlashTimer = null;
    }
    document.title = ORIGINAL_TITLE;
}

let permissionArmed = false;
function armNotificationPermission() {
    // Browsers only honour a permission prompt that follows a user gesture, so
    // wait for the person's next click/keypress once a timer exists.
    if (permissionArmed || !("Notification" in window) || Notification.permission !== "default") return;
    permissionArmed = true;
    const ask = () => {
        document.removeEventListener("click", ask, true);
        document.removeEventListener("keydown", ask, true);
        try {
            Notification.requestPermission();
        } catch {
            // ignore: older browsers use a callback form we do not need
        }
    };
    document.addEventListener("click", ask, true);
    document.addEventListener("keydown", ask, true);
}
