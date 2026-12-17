// Entry point. Boots each view module and wires cross-view refresh
// behavior (e.g. reloading memories only when that tab is opened).

import { initNav, onView, navigateTo } from "./nav.js";
import { initHome, loadInitialSnapshot } from "./home.js";
import { initChat, focusInput } from "./chat.js";
import { initMemory, loadMemories } from "./memory.js";
import { initSettings } from "./settings.js";
import { startBlinking } from "./character.js";
import { initTimers } from "./timers.js";

async function boot() {
    initNav();
    initHome();
    initMemory();
    initSettings();
    initTimers();
    startBlinking();

    // Chat history loads once up front so switching to the Chat tab feels
    // instant; memory reloads each time that tab opens since edits/deletes
    // can happen from Settings ("Clear all") too.
    await Promise.all([loadInitialSnapshot(), initChat()]);

    onView("memory", loadMemories);

    // Desktop shell hook (Phase 8) — called via pywebview's evaluate_js
    // from desktop/hotkey.py when the global hotkey fires while the
    // window is already visible. No-op / unused entirely for web users;
    // window.lumiDesktop simply doesn't get called outside the desktop
    // shell.
    window.lumiDesktop = {
        focusChat: () => {
            navigateTo("chat");
            focusInput();
        },
    };
}

document.addEventListener("DOMContentLoaded", boot);
