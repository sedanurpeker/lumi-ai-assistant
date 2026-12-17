// Settings view. Theme/animation/motion/language/practice-mode
// preferences are client-only (localStorage) since the backend has no
// per-user settings entity yet — these are display/request preferences,
// not companion state. "Reset Lumi" and "Forget Everything" call the
// real, distinct backend endpoints (see app/services/account_service.py
// for why they're separate) — nothing here fakes a setting or a delete
// that doesn't actually happen.

import * as api from "./api.js";
import { toast, confirmDialog, friendlyErrorMessage } from "./ui.js";
import { setIdleAnimationsEnabled } from "./character.js";
import { applySnapshot } from "./home.js";
import { loadMemories } from "./memory.js";
import { clearChatView } from "./chat.js";
import { getLanguage, setLanguage, getEnglishPracticeMode, setEnglishPracticeMode } from "./preferences.js";

const STORAGE_KEYS = {
    theme: "lumi:theme",
    animations: "lumi:animations",
    reducedMotion: "lumi:reduced-motion",
};

const themeButtons = document.querySelectorAll("[data-theme-choice]");
const languageButtons = document.querySelectorAll("[data-language-choice]");
const animationsToggle = document.getElementById("animations-toggle");
const reducedMotionToggle = document.getElementById("reduced-motion-toggle");
const englishPracticeToggle = document.getElementById("english-practice-toggle");
const resetLumiBtn = document.getElementById("reset-lumi-btn");
const forgetEverythingBtn = document.getElementById("forget-everything-btn");
const aiProviderDesc = document.getElementById("ai-provider-desc");
const aiStatusBadge = document.getElementById("ai-status-badge");

export function initSettings() {
    applyStoredPreferences();

    themeButtons.forEach((btn) => btn.addEventListener("click", () => setTheme(btn.dataset.themeChoice)));
    languageButtons.forEach((btn) => btn.addEventListener("click", () => setLanguagePreference(btn.dataset.languageChoice)));
    animationsToggle.addEventListener("change", () => setAnimations(animationsToggle.checked));
    reducedMotionToggle.addEventListener("change", () => setReducedMotion(reducedMotionToggle.checked));
    englishPracticeToggle.addEventListener("change", () => setEnglishPracticeMode(englishPracticeToggle.checked));
    resetLumiBtn.addEventListener("click", onResetLumi);
    forgetEverythingBtn.addEventListener("click", onForgetEverything);

    loadAiStatus();
}

function applyStoredPreferences() {
    const theme = localStorage.getItem(STORAGE_KEYS.theme) || "light";
    setTheme(theme, { persist: false });

    setLanguagePreference(getLanguage(), { persist: false });

    const animationsOn = localStorage.getItem(STORAGE_KEYS.animations) !== "off";
    animationsToggle.checked = animationsOn;
    setIdleAnimationsEnabled(animationsOn);

    const prefersReduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const storedReduced = localStorage.getItem(STORAGE_KEYS.reducedMotion);
    const reducedOn = storedReduced === "on" || (storedReduced === null && prefersReduced);
    reducedMotionToggle.checked = reducedOn;
    applyReducedMotionAttribute(reducedOn);

    englishPracticeToggle.checked = getEnglishPracticeMode();
}

function setTheme(theme, { persist = true } = {}) {
    document.documentElement.dataset.theme = theme;
    themeButtons.forEach((btn) => {
        const active = btn.dataset.themeChoice === theme;
        btn.classList.toggle("active", active);
        btn.setAttribute("aria-pressed", String(active));
    });
    if (persist) localStorage.setItem(STORAGE_KEYS.theme, theme);
}

function setLanguagePreference(language, { persist = true } = {}) {
    languageButtons.forEach((btn) => {
        const active = btn.dataset.languageChoice === language;
        btn.classList.toggle("active", active);
        btn.setAttribute("aria-pressed", String(active));
    });
    if (persist) setLanguage(language);
}

function setAnimations(enabled) {
    setIdleAnimationsEnabled(enabled);
    localStorage.setItem(STORAGE_KEYS.animations, enabled ? "on" : "off");
}

function setReducedMotion(enabled) {
    applyReducedMotionAttribute(enabled);
    localStorage.setItem(STORAGE_KEYS.reducedMotion, enabled ? "on" : "off");
}

function applyReducedMotionAttribute(enabled) {
    document.documentElement.dataset.motion = enabled ? "reduced" : "normal";
}

async function loadAiStatus() {
    try {
        const info = await api.getSystemInfo();
        aiStatusBadge.textContent = info.ai_active ? "Active" : "Offline";
        aiStatusBadge.classList.toggle("active", info.ai_active);
        aiStatusBadge.classList.toggle("inactive", !info.ai_active);
        aiProviderDesc.textContent = info.ai_active
            ? `Talking with ${info.ai_provider}.`
            : "Running on Lumi's built-in responses — no AI provider configured.";
    } catch {
        aiStatusBadge.textContent = "Unknown";
        aiProviderDesc.textContent = "Couldn't check AI status right now.";
    }
}

async function onResetLumi() {
    const confirmed = await confirmDialog({
        title: "Reset Lumi?",
        text: "This restores her mood and relationship to their starting point. Conversations and memories are kept.",
        confirmLabel: "Reset",
    });
    if (!confirmed) return;

    try {
        const snapshot = await api.resetLumi();
        applySnapshot(snapshot);
        toast("Lumi has been reset.");
    } catch (err) {
        toast(friendlyErrorMessage(err), { type: "error" });
    }
}

async function onForgetEverything() {
    const confirmed = await confirmDialog({
        title: "Forget everything?",
        text: "This permanently deletes all conversations and memories, and resets Lumi completely. This can't be undone.",
        confirmLabel: "Forget everything",
    });
    if (!confirmed) return;

    try {
        const result = await api.forgetEverything();
        applySnapshot(result);
        loadMemories();
        clearChatView();
        toast(`Forgotten: ${result.memories_deleted} memories, ${result.conversations_deleted} conversations.`);
    } catch (err) {
        toast(friendlyErrorMessage(err), { type: "error" });
    }
}
