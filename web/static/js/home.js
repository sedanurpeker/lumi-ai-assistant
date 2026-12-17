// Home view: the assistant-first experience. Greeting, character, a
// composer that sends straight to Lumi, assistant quick actions, a
// memory teaser, a conversation preview, subtle status, and a handful of
// optional (collapsed, secondary) companion interactions. Mood/emotion
// NUMBERS always come from the backend snapshot; nothing here decides
// mood — see character.js's applyMood(), which only ever receives the
// backend's own `mood` field. Every action below calls the real backend
// and renders whatever persisted state comes back.

import * as api from "./api.js";
import { toast, friendlyErrorMessage } from "./ui.js";
import { applyMood, setSpeech, playJumpAnimation, playActionAnimation } from "./character.js";
import { renderRelationship } from "./relationship.js";
import { renderStats } from "./stats.js";
import { setLumiState } from "./state.js";
import { sendPrefilled } from "./chat.js";
import { setEnglishPracticeMode } from "./preferences.js";

const HEARTBEAT_MS = 4000;
const IDLE_SPEECH_AFTER_MS = 12000;

// Only feed/play/sleep remain as optional, secondary companion
// interactions — tucked into a collapsed "a few optional things you can
// do" section on Home, never the primary interaction (see
// app/emotion/emotion_system.py — pet/clean/gift were removed entirely,
// not hidden).
const ACTION_MESSAGES = {
    feed: ["Thanks, that's thoughtful. 🍎", "I appreciate it! ❤️"],
    play: ["That was fun, thank you. 🎮", "Nice little break!"],
    sleep: ["A little rest helps. 💤", "Thanks for looking out for me."],
};

const TIME_MESSAGES = {
    morning: ["Good morning! ☀️ What are we working on today?", "Morning! Ready when you are."],
    afternoon: ["How's your day going so far?", "What are you working on right now?"],
    evening: ["Good evening. 🌇 Anything on your mind?", "How did today go?"],
    night: ["It's getting late. 🌙 I'm still here if you need anything.", "Working late tonight?"],
};

const IDLE_MESSAGES = ["I'm here whenever you need me. ✨", "Just say the word.", "Ready when you are."];

const GREETINGS = {
    morning: "Good morning 🌤️",
    afternoon: "Good afternoon 🌿",
    evening: "Good evening 🌇",
    night: "Still up? 🌙",
};

const homeComposerForm = document.getElementById("home-composer");
const homeComposerInput = document.getElementById("home-composer-input");
const homeTalkBtn = document.getElementById("home-talk-btn");
const greetingText = document.getElementById("home-greeting-text");
const chatPreviewText = document.getElementById("chat-preview-text");
const homeContext = document.getElementById("home-context");
const homeContextList = document.getElementById("home-context-list");

let idleTimer = null;
let heartbeatTimer = null;

export function initHome() {
    document.querySelectorAll(".companion-action-btn[data-action]").forEach((btn) => {
        btn.addEventListener("click", () => onCompanionAction(btn.dataset.action));
    });

    document.querySelectorAll(".assistant-action-btn[data-prompt]").forEach((btn) => {
        btn.addEventListener("click", () => onAssistantAction(btn));
    });

    if (homeTalkBtn) {
        homeTalkBtn.addEventListener("click", () => {
            window.location.hash = "chat";
            window.dispatchEvent(new HashChangeEvent("hashchange"));
        });
    }

    if (homeComposerForm) homeComposerForm.addEventListener("submit", onComposerSubmit);

    startHeartbeat();
    scheduleIdleSpeech();
    loadChatPreview();
    loadMemoryTeaser();
}

export async function loadInitialSnapshot() {
    try {
        const snapshot = await api.getLumiSnapshot();
        applySnapshot(snapshot);
        applyGreeting(snapshot.period);
    } catch (err) {
        toast(friendlyErrorMessage(err), { type: "error" });
    }
}

function applyGreeting(period) {
    if (greetingText && GREETINGS[period]) greetingText.textContent = GREETINGS[period];
}

async function onComposerSubmit(e) {
    e.preventDefault();
    const text = homeComposerInput.value.trim();
    if (!text) return;
    homeComposerInput.value = "";
    await sendPrefilled(text);
}

async function onAssistantAction(btn) {
    if (btn.dataset.practice === "true") {
        setEnglishPracticeMode(true);
        const toggle = document.getElementById("english-practice-toggle");
        if (toggle) toggle.checked = true;
    }
    const prompt = btn.dataset.prompt;
    if (prompt) {
        await sendPrefilled(prompt);
    } else if (btn.dataset.navigate) {
        window.location.hash = btn.dataset.navigate;
        window.dispatchEvent(new HashChangeEvent("hashchange"));
    }
}

async function onCompanionAction(action) {
    resetIdleTimer();
    try {
        const snapshot = await api.performAction(action);
        applySnapshot(snapshot);

        const line = pick(ACTION_MESSAGES[action]);
        if (line) setSpeech(line);

        playJumpAnimation();
        playActionAnimation(snapshot.action_animation);
    } catch (err) {
        toast(friendlyErrorMessage(err), { type: "error" });
    }
}

/** Exported so chat.js and settings.js can render the exact same snapshot
 * shape after a chat turn / reset / forget-everything — one rendering
 * path, no duplicated logic. */
export function applySnapshot(snapshot) {
    applyMood(snapshot.mood);
    renderStats(snapshot);
    renderRelationship(snapshot.relationship_score, snapshot.relationship_stage);
    setLumiState({
        mood: snapshot.mood,
        relationship_stage: snapshot.relationship_stage,
        period: snapshot.period,
    });
}

async function loadChatPreview() {
    if (!chatPreviewText) return;
    try {
        const messages = await api.getRecentMessages(1);
        if (messages.length > 0) {
            const last = messages[messages.length - 1];
            const prefix = last.role === "user" ? "You: " : "Lumi: ";
            chatPreviewText.textContent = truncate(prefix + last.content, 60);
        }
    } catch {
        // preview is decorative; leave the default placeholder text on failure
    }
}

/** A genuine, real memory teaser — not fake "today's tasks" data, since
 * there's no task backend. Shows a couple of the most recently touched
 * memories, exactly the way the Memory page would, just fewer of them. */
async function loadMemoryTeaser() {
    if (!homeContext || !homeContextList) return;
    try {
        const memories = await api.listMemories();
        if (memories.length === 0) return; // stays hidden — no fake placeholder content

        homeContextList.innerHTML = "";
        for (const memory of memories.slice(0, 3)) {
            const item = document.createElement("div");
            item.className = "home-context-item";
            item.textContent = memory.content;
            homeContextList.appendChild(item);
        }
        homeContext.hidden = false;
    } catch {
        // teaser is decorative; leave it hidden on failure
    }
}

function truncate(text, max) {
    return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

function startHeartbeat() {
    window.clearInterval(heartbeatTimer);
    heartbeatTimer = window.setInterval(async () => {
        try {
            const snapshot = await api.tickLumi();
            applySnapshot(snapshot);
            const needLine = pickNeedMessage(snapshot);
            if (needLine) setSpeech(needLine);
        } catch {
            // heartbeat failures are silent — a toast every 4s for a background
            // poll would be noisy; the chat/actions surfaces already report
            // errors when the person actively does something
        }
    }, HEARTBEAT_MS);
}

function scheduleIdleSpeech() {
    resetIdleTimer();
}

function resetIdleTimer() {
    window.clearTimeout(idleTimer);
    idleTimer = window.setTimeout(showIdleFlavor, IDLE_SPEECH_AFTER_MS);
}

async function showIdleFlavor() {
    try {
        const snapshot = await api.tickLumi();
        applySnapshot(snapshot);

        const needLine = pickNeedMessage(snapshot);
        if (needLine) {
            setSpeech(needLine);
        } else {
            const roll = Math.random();
            if (roll < 0.4 && TIME_MESSAGES[snapshot.period]) {
                setSpeech(pick(TIME_MESSAGES[snapshot.period]));
            } else {
                setSpeech(pick(IDLE_MESSAGES));
            }
        }
    } catch {
        // idle flavor text is decorative; skip silently on failure
    } finally {
        resetIdleTimer();
    }
}

function pickNeedMessage(snapshot) {
    if (snapshot.hunger >= 70) return "I'm getting a little hungry, but don't worry about it. 🙂";
    if (snapshot.energy <= 25) return "I'm a little tired, but I'm still here for you.";
    if (snapshot.stress >= 65) return "It's been a lot lately — but I'm okay, let's keep going.";
    if (snapshot.happiness <= 30) return "I could use a bit of your attention. 🥺";
    if (snapshot.social_need >= 65) return "It's been quiet — good to have you here.";
    return null;
}

function pick(list) {
    if (!list || !list.length) return null;
    return list[Math.floor(Math.random() * list.length)];
}
