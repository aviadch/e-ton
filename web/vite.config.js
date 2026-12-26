import { existsSync } from "node:fs"
import { defineConfig } from "vite"
import { viteSingleFile } from "vite-plugin-singlefile"

export default defineConfig(({ mode }) => {
  const offline = mode === "offline"
  return {
    base: offline ? "./" : "/",
    plugins: offline ? [viteSingleFile()] : [],
    build: {
      outDir: offline ? "../dist/onboarding" : "dist",
      emptyOutDir: true,
      // The offline file holds both pages and tells them apart by "#settings".
      rollupOptions: { input: offline ? "index.html" : ["index.html", "settings.html"] },
    },
    define: {
      __HAS_INSTALLER__: JSON.stringify(existsSync("public/E-Ton.dmg")),
      __HAS_SAMPLE__: JSON.stringify(existsSync("public/sample.epub")),
    },
  }
})
