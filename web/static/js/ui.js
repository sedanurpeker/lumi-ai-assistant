// Small shared UI primitives: toasts for transient errors/confirmations,
// and an accessible confirm dialog for destructive actions (clear
// memories, reset Lumi). Nothing here holds application state.

const toastRegion = document.getElementById("toast-region");
const modalRoot = document.getElementById("modal-root");

export function toast(message, { type = "info", duration = 3500 } = {}) {
    const el = document.createElement("div");
    el.className = `toast${type === "error" ? " error" : ""}`;
    el.setAttribute("role", type === "error" ? "alert" : "status");
    el.textContent = message;
    toastRegion.appendChild(el);

    window.setTimeout(() => {
        el.style.transition = "opacity 0.3s ease";
        el.style.opacity = "0";
        window.setTimeout(() => el.remove(), 300);
    }, duration);
}

/**
 * Accessible confirm dialog. Returns a Promise<boolean>.
 * Traps focus, closes on Escape or backdrop click, restores focus to the
 * element that opened it.
 */
export function confirmDialog({ title, text, confirmLabel = "Confirm", cancelLabel = "Cancel" }) {
    return new Promise((resolve) => {
        const previouslyFocused = document.activeElement;

        const backdrop = document.createElement("div");
        backdrop.className = "modal-backdrop";

        const card = document.createElement("div");
        card.className = "modal-card";
        card.setAttribute("role", "alertdialog");
        card.setAttribute("aria-modal", "true");
        card.setAttribute("aria-labelledby", "modal-title");

        card.innerHTML = `
            <h2 class="modal-title" id="modal-title">${escapeHtml(title)}</h2>
            <p class="modal-text">${escapeHtml(text)}</p>
            <div class="modal-actions">
                <button class="modal-cancel-btn" type="button">${escapeHtml(cancelLabel)}</button>
                <button class="modal-confirm-btn" type="button">${escapeHtml(confirmLabel)}</button>
            </div>
        `;

        backdrop.appendChild(card);
        modalRoot.appendChild(backdrop);

        const cancelBtn = card.querySelector(".modal-cancel-btn");
        const confirmBtn = card.querySelector(".modal-confirm-btn");

        function close(result) {
            backdrop.remove();
            document.removeEventListener("keydown", onKeydown);
            if (previouslyFocused && previouslyFocused.focus) previouslyFocused.focus();
            resolve(result);
        }

        function onKeydown(e) {
            if (e.key === "Escape") close(false);
            if (e.key === "Tab") {
                // simple focus trap between the two buttons
                const focusables = [cancelBtn, confirmBtn];
                const idx = focusables.indexOf(document.activeElement);
                e.preventDefault();
                const next = e.shiftKey ? (idx <= 0 ? 1 : 0) : idx === 1 ? 0 : 1;
                focusables[next].focus();
            }
        }

        cancelBtn.addEventListener("click", () => close(false));
        confirmBtn.addEventListener("click", () => close(true));
        backdrop.addEventListener("click", (e) => {
            if (e.target === backdrop) close(false);
        });
        document.addEventListener("keydown", onKeydown);

        confirmBtn.focus();
    });
}

export function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
}

/** Friendly message for a caught ApiError-shaped object. Never shows a
 * raw stack trace to the user. */
export function friendlyErrorMessage(err) {
    if (err && err.status === 400) return err.message || "That didn't look right.";
    if (err && err.status >= 500) return "Something went wrong on Lumi's end. Try again in a moment.";
    if (err && err.message) return err.message;
    return "Something went wrong. Try again in a moment.";
}
