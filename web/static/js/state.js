// Minimal pub/sub store. Holds only presentation state (last known mood,
// relationship, settings) shared across modules — never business logic.
// Any mood/relationship value in here came directly from an API response;
// nothing here is computed.

const listeners = new Set();

const state = {
    lumi: null, // last snapshot from /api/lumi or a conversation response
};

export function getState() {
    return state;
}

export function setLumiState(partial) {
    state.lumi = { ...(state.lumi || {}), ...partial };
    notify();
}

export function subscribe(fn) {
    listeners.add(fn);
    return () => listeners.delete(fn);
}

function notify() {
    for (const fn of listeners) fn(state);
}
