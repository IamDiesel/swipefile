// Die Skripte der Oberflaeche teilen sich einen Namensraum und laden in fester Reihenfolge. Geprueft wird deshalb alles
// am Stueck (tests/oberflaeche/skripte.py haengt die Dateien in der Reihenfolge der Seite aneinander):
// kein Name, den es nirgends gibt; kein Name doppelt; nichts, was beim Laden schon gebraucht wird, bevor es da ist.
// Braucht ein Skript eine weitere Faehigkeit des Browsers, kommt ihr Name hier dazu.
const browser = ["CSS", "Event", "File", "FileReader", "FormData", "HTMLInputElement", "MutationObserver", "ResizeObserver", "SpeechSynthesisUtterance", "URLSearchParams",
  "addEventListener", "cancelAnimationFrame", "clearInterval", "clearTimeout", "crypto", "dispatchEvent", "document", "fetch", "history",
  "innerHeight", "innerWidth", "localStorage", "location", "matchMedia", "navigator", "removeEventListener", "requestAnimationFrame",
  "scrollTo", "sessionStorage", "setInterval", "setTimeout", "speechSynthesis", "window"];
export default [{
  files: ["**/*.js"],
  languageOptions: { ecmaVersion: 2023, sourceType: "script", globals: Object.fromEntries(browser.map((name) => [name, "readonly"])) },
  rules: {
    "no-undef": "error", "no-redeclare": "error", "no-const-assign": "error", "no-dupe-keys": "error", "no-unreachable": "error",
    "no-use-before-define": ["error", { functions: false, variables: false }],   // nur was beim Laden selbst zu frueh kaeme
    "no-unused-vars": ["error", { args: "none", caughtErrors: "none" }],
  },
}];
