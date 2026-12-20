import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// `vite build --mode static` builds the keyless static demo into
// web/static-dist (git-ignored): relative asset paths and the static data
// files are written next to index.html by scripts/make_static.py.
export default defineConfig(({ mode }) => ({
  base: mode === "static" ? "./" : "/",
  plugins: [react(), tailwindcss()],
  build: {
    ...(mode === "static" ? { outDir: "static-dist", emptyOutDir: true } : {}),
    rollupOptions: {
      input: {
        main: "index.html",
        youvs: "you-vs-signalfire.html",
        try: "try.html",
      },
    },
  },
  server: {
    proxy: {
      "/stream": "http://localhost:8000",
      "/api": "http://localhost:8000",
    },
  },
}));
