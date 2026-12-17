// Client-only preference storage for chat language + English practice
// mode. Settings.js writes these, chat.js reads them on every send — kept
// as its own tiny module so neither has to import the other.

const STORAGE_KEYS = {
    language: "lumi:language",
    englishPractice: "lumi:english-practice",
};

export function getLanguage() {
    const stored = localStorage.getItem(STORAGE_KEYS.language);
    return stored === "tr" || stored === "en" ? stored : "auto";
}

export function setLanguage(language) {
    localStorage.setItem(STORAGE_KEYS.language, language);
}

export function getEnglishPracticeMode() {
    return localStorage.getItem(STORAGE_KEYS.englishPractice) === "on";
}

export function setEnglishPracticeMode(enabled) {
    localStorage.setItem(STORAGE_KEYS.englishPractice, enabled ? "on" : "off");
}
