// Renders the relationship chip. The stage always comes from the backend
// (app/relationship/relationship.py is authoritative) — this only maps a
// stage key to a friendly label. Deliberately just a label, not a
// progress bar or score: "💜 Friend" rather than "27/100" — relationship
// is a subtle long-term signal, not a game stat to watch tick up.

const STAGE_LABELS = {
    stranger: "🌱 Stranger",
    companion: "🌿 Companion",
    friend: "🌸 Friend",
    close_friend: "💖 Close Friend",
    best_friend: "✨ Best Friend",
};

const labelEl = document.getElementById("relationship-label");

export function renderRelationship(score, stage) {
    if (labelEl) labelEl.textContent = STAGE_LABELS[stage] || STAGE_LABELS.stranger;
}
