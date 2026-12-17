// Character rendering. Every function here takes a mood/state value that
// already came from the API and maps it to a visual — this module never
// decides what mood Lumi is in. See style.css's ".mood-*" rules for the
// actual mapping table (mood -> color/shape); this file just applies the
// right class and runs idle animations (blink, jump, thinking, talking).

const MOODS = ["happy", "excited", "sleepy", "sad", "stressed", "lonely", "normal"];

const MOOD_EMOJI = {
    happy: "🙂",
    excited: "🤩",
    sleepy: "😴",
    sad: "😢",
    stressed: "😣",
    lonely: "🥺",
    normal: "🙂",
};

const lumiEl = document.getElementById("lumi");
const speechEl = document.getElementById("speech");
const moodAuraEl = document.getElementById("mood-aura");
const miniBar = document.getElementById("mini-lumi-bar");
const miniAvatar = document.getElementById("mini-lumi-avatar");
const miniMoodLabel = document.getElementById("mini-lumi-mood-label");

let currentMood = "happy";
let blinkTimer = null;
let talkTimer = null;

export function applyMood(mood) {
    if (!mood || !MOODS.includes(mood)) return;
    currentMood = mood;

    if (lumiEl) {
        lumiEl.classList.remove(...MOODS.map((m) => `mood-${m}`));
        lumiEl.classList.add(`mood-${mood}`);
    }

    if (miniAvatar) miniAvatar.textContent = MOOD_EMOJI[mood] || "🙂";
    if (miniMoodLabel) miniMoodLabel.textContent = mood;
}

export function setSpeech(text) {
    if (speechEl && text) speechEl.textContent = text;
}

export function setThinking(isThinking) {
    if (speechEl) speechEl.classList.toggle("thinking", isThinking);
}

export function playTalkAnimation(durationMs = 900) {
    if (!lumiEl) return;
    lumiEl.classList.add("talking");
    window.clearTimeout(talkTimer);
    talkTimer = window.setTimeout(() => lumiEl.classList.remove("talking"), durationMs);
}

export function playJumpAnimation() {
    if (!lumiEl) return;
    lumiEl.classList.remove("jumping");
    void lumiEl.offsetWidth; // restart animation
    lumiEl.classList.add("jumping");
}

// Reaction/action animations — cosmetic only, driven by the action name
// the backend just confirmed happened (see LumiSnapshot.action_animation),
// distinct from mood: mood is the character's ongoing baseline expression,
// this is a brief one-off reaction layered on top of it. Only feed/play/
// sleep/talk remain as real actions (see app/emotion/emotion_system.py) —
// this list matches exactly, no leftover classes for removed actions.
const ACTION_ANIMATION_CLASSES = ["eating", "playing", "sleeping", "talking-action"];
let actionAnimationTimer = null;

export function playActionAnimation(animation, durationMs = 1100) {
    if (!lumiEl || !animation) return;
    lumiEl.classList.remove(...ACTION_ANIMATION_CLASSES);
    void lumiEl.offsetWidth;
    const className = animation === "talking" ? "talking-action" : animation;
    if (!ACTION_ANIMATION_CLASSES.includes(className)) return;
    lumiEl.classList.add(className);
    window.clearTimeout(actionAnimationTimer);
    actionAnimationTimer = window.setTimeout(() => lumiEl.classList.remove(className), durationMs);
}

// Conversation-driven interaction states — subtle, cosmetic, layered on
// top of the backend-authoritative baseline mood the same way action
// animations are. These reflect what's happening in the conversation
// right now (composing / awaiting a reply), not a claim about Lumi's
// actual emotional state, so they never touch applyMood().
export function setListening(isListening) {
    if (lumiEl) lumiEl.classList.toggle("listening", isListening);
}

export function setThinkingCharacter(isThinking) {
    if (lumiEl) lumiEl.classList.toggle("thinking-character", isThinking);
}

/** After a chat reply, the AI may suggest an emotional_expression
 * (validated server-side against the same mood vocabulary as the
 * authoritative mood — see app/ai/response.py). It's advisory, not
 * authoritative: we show it as a brief reaction, then the next heartbeat
 * tick naturally settles back to whatever the real backend mood is, so no
 * revert timer is needed here. */
export function flashExpression(expression) {
    if (!lumiEl || !expression || !MOODS.includes(expression)) return;
    lumiEl.classList.remove(...MOODS.map((m) => `mood-${m}`));
    lumiEl.classList.add(`mood-${expression}`);
}

export function showMiniLumiBar(show) {
    if (miniBar) miniBar.hidden = !show;
}

/** Occasional blink — subtle, not constant motion (spec: "the character
 * should sometimes simply exist quietly"). Respects prefers-reduced-motion
 * and the manual toggle via the same [data-motion="reduced"] attribute
 * the rest of the app uses; a blink is cheap enough to just skip when
 * that's set, no separate check needed since the CSS neutralizes the
 * transition duration anyway. */
export function startBlinking() {
    stopBlinking();
    const scheduleNext = () => {
        const delay = 2600 + Math.random() * 3200;
        blinkTimer = window.setTimeout(() => {
            const eyes = document.querySelectorAll(".eye");
            eyes.forEach((eye) => eye.classList.add("blinking"));
            window.setTimeout(() => eyes.forEach((eye) => eye.classList.remove("blinking")), 140);
            scheduleNext();
        }, delay);
    };
    scheduleNext();
}

export function stopBlinking() {
    window.clearTimeout(blinkTimer);
}

export function getCurrentMood() {
    return currentMood;
}

/** Settings "Animations" toggle — see style.css's
 * [data-character-animations="off"] rules for what this actually disables. */
export function setIdleAnimationsEnabled(enabled) {
    document.body.dataset.characterAnimations = enabled ? "on" : "off";
    if (enabled) startBlinking();
    else stopBlinking();
}
