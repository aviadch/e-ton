import { execFileSync } from "node:child_process"
import { readFileSync } from "node:fs"
import { fileURLToPath } from "node:url"

const PACKAGE_JSON_PATH = fileURLToPath(new URL("./package.json", import.meta.url))

export function readPackageVersion(pkgPath = PACKAGE_JSON_PATH) {
  const pkg = JSON.parse(readFileSync(pkgPath, "utf8"))
  const version = typeof pkg.version === "string" ? pkg.version.trim() : ""
  if (!version) {
    throw new Error(`Missing "version" field in ${pkgPath}`)
  }
  return version
}

export function readGitShortSha(cwd = process.cwd()) {
  try {
    const out = execFileSync("git", ["rev-parse", "--short=7", "HEAD"], {
      cwd,
      encoding: "utf8",
      stdio: ["ignore", "pipe", "ignore"],
    }).trim()
    return /^[0-9a-f]{7,40}$/i.test(out) ? out.slice(0, 7) : null
  } catch {
    return null
  }
}

function normalizeCommit(value) {
  if (typeof value !== "string") return null
  const trimmed = value.trim()
  if (!trimmed) return null
  return /^[0-9a-f]{7,40}$/i.test(trimmed) ? trimmed.slice(0, 7) : trimmed.slice(0, 12)
}

export function resolveAppBuildInfo({
  pkgVersion = readPackageVersion(),
  mode = "production",
  env = process.env,
  gitCommit,
  now = new Date(),
} = {}) {
  const version = (
    env.ETON_WEB_VERSION ||
    env.VITE_APP_VERSION ||
    pkgVersion ||
    ""
  ).trim()
  if (!version) {
    throw new Error("Unable to resolve web app version")
  }

  const envCommit = env.ETON_WEB_COMMIT || env.COMMIT_REF || env.GITHUB_SHA || ""
  const commit = normalizeCommit(
    envCommit || (gitCommit !== undefined ? gitCommit : readGitShortSha()),
  )
  const builtAt = (env.ETON_WEB_BUILT_AT || "").trim() || now.toISOString()

  return {
    version,
    commit,
    builtAt,
    mode,
  }
}
