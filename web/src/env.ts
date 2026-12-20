// Shared build-mode helpers. In the static build (vite --mode static) the
// pages are plain files in the same folder and read data/*.json; in server
// mode they use the FastAPI endpoints.
export const STATIC_MODE = import.meta.env.MODE === "static";
export const DATA_BASE = `${import.meta.env.BASE_URL}data/`;
export const boardHref = STATIC_MODE ? `${import.meta.env.BASE_URL}index.html` : "/";
export const quizHref = STATIC_MODE
  ? `${import.meta.env.BASE_URL}you-vs-signalfire.html`
  : "/you-vs-signalfire.html";
export const tryHref = STATIC_MODE ? `${import.meta.env.BASE_URL}try.html` : "/try.html";
