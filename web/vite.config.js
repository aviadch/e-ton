import { existsSync } from "node:fs"
import { defineConfig } from "vite"
import { viteSingleFile } from "vite-plugin-singlefile"
import { resolveAppBuildInfo } from "./version.js"

function etonVersionPlugin(buildInfo, { emitJson }) {
  return {
    name: "eton-version",
    transformIndexHtml() {
      const tags = [
        {
          tag: "meta",
          attrs: { name: "eton-version", content: buildInfo.version },
          injectTo: "head",
        },
      ]
      if (buildInfo.commit) {
        tags.push({
          tag: "meta",
          attrs: { name: "eton-commit", content: buildInfo.commit },
          injectTo: "head",
        })
      }
      return tags
    },
    generateBundle() {
      if (!emitJson) return
      this.emitFile({
        type: "asset",
        fileName: "version.json",
        source: `${JSON.stringify(buildInfo, null, 2)}\n`,
      })
    },
  }
}

export default defineConfig(({ mode }) => {
  const offline = mode === "offline"
  const buildInfo = resolveAppBuildInfo({ mode })
  return {
    base: "./",
    plugins: [
      etonVersionPlugin(buildInfo, { emitJson: !offline }),
      ...(offline ? [viteSingleFile()] : []),
    ],
    build: { outDir: offline ? "../dist/onboarding" : "dist", emptyOutDir: true },
    define: {
      __HAS_INSTALLER__: JSON.stringify(existsSync("public/E-Ton.dmg")),
      __HAS_SAMPLE__: JSON.stringify(existsSync("public/sample.epub")),
      __APP_VERSION__: JSON.stringify(buildInfo.version),
      __APP_BUILD__: JSON.stringify(buildInfo),
    },
  }
})
