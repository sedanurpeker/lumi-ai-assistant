// Subtle emotion indicators — secondary to the character itself. Just
// draws the width of each dot-track fill from backend-provided 0-100
// values; no interpretation happens here.

const STAT_KEYS = ["happiness", "energy", "hunger", "social_need", "stress"];

export function renderStats(snapshot) {
    for (const key of STAT_KEYS) {
        const el = document.getElementById(`stat-${key}`);
        if (el && typeof snapshot[key] === "number") {
            el.style.width = `${Math.max(0, Math.min(100, snapshot[key]))}%`;
        }
    }
}
