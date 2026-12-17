// View navigation. Purely presentational routing between the app's
// sections — no business logic. Syncs to location.hash so the browser
// back button and refresh both land on the right view.

import { showMiniLumiBar } from "./character.js";

const VIEWS = ["home", "chat", "memory", "tasks", "settings"];
const navButtons = document.querySelectorAll(".nav-item[data-view]");

const onViewShown = {};

export function initNav() {
    navButtons.forEach((btn) => {
        btn.addEventListener("click", () => {
            if (btn.classList.contains("nav-item-soon")) return; // Tasks: honestly disabled, not fake
            navigateTo(btn.dataset.view);
        });
    });

    document.querySelectorAll("[data-navigate]").forEach((el) => {
        el.addEventListener("click", () => navigateTo(el.dataset.navigate));
    });

    const initial = VIEWS.includes(location.hash.slice(1)) ? location.hash.slice(1) : "home";
    navigateTo(initial, { skipFocus: true });

    window.addEventListener("popstate", () => {
        const view = VIEWS.includes(location.hash.slice(1)) ? location.hash.slice(1) : "home";
        navigateTo(view, { pushState: false });
    });
}

/** Register a callback that runs each time a given view becomes active
 * (used to lazy-refresh data, e.g. reloading memories when that tab opens). */
export function onView(view, fn) {
    (onViewShown[view] ||= []).push(fn);
}

export function navigateTo(view, { pushState = true, skipFocus = false } = {}) {
    if (!VIEWS.includes(view)) view = "home";

    for (const v of VIEWS) {
        const section = document.getElementById(`view-${v}`);
        if (section) section.hidden = v !== view;
    }

    navButtons.forEach((btn) => {
        const active = btn.dataset.view === view;
        btn.classList.toggle("active", active);
        btn.setAttribute("aria-selected", String(active));
    });

    showMiniLumiBar(view !== "home");

    if (pushState && location.hash.slice(1) !== view) {
        history.pushState(null, "", `#${view}`);
    }

    if (!skipFocus) {
        const heading = document.querySelector(`#view-${view} .view-heading`);
        if (heading) heading.focus();
    }

    (onViewShown[view] || []).forEach((fn) => fn());
}
