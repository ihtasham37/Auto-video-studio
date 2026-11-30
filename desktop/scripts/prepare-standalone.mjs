import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DESKTOP_DIR = path.resolve(__dirname, "..");
const REPO_ROOT = path.resolve(DESKTOP_DIR, "..");
const FRONTEND_DIR = path.join(REPO_ROOT, "frontend");
const TARGET_DIR = path.join(DESKTOP_DIR, "resources", "frontend-standalone");

function copyRecursive(src, dest) {
  if (!fs.existsSync(src)) {
    throw new Error(`Expected directory not found: ${src}`);
  }
  fs.cpSync(src, dest, { recursive: true, force: true });
}

console.log("==> Building Next.js frontend in standalone mode for desktop packaging...");
const npmCmd = process.platform === "win32" ? "npm.cmd" : "npm";
execFileSync(npmCmd, ["run", "build"], {
  cwd: FRONTEND_DIR,
  stdio: "inherit",
  env: {
    ...process.env,
    NODE_ENV: "production",
    NEXT_OUTPUT_MODE: "standalone",
  },
});

const standaloneSrc = path.join(FRONTEND_DIR, ".next", "standalone");
const staticSrc = path.join(FRONTEND_DIR, ".next", "static");
const publicSrc = path.join(FRONTEND_DIR, "public");

fs.rmSync(TARGET_DIR, { recursive: true, force: true });
fs.mkdirSync(TARGET_DIR, { recursive: true });

copyRecursive(standaloneSrc, TARGET_DIR);

// Support both root server.js and nested frontend/server.js depending on outputFileTracingRoot
const serverRoot = fs.existsSync(path.join(TARGET_DIR, "server.js"))
  ? TARGET_DIR
  : path.join(TARGET_DIR, "frontend");

if (!fs.existsSync(path.join(serverRoot, "server.js"))) {
  throw new Error(`Could not locate standalone server.js inside ${TARGET_DIR}`);
}

copyRecursive(staticSrc, path.join(serverRoot, ".next", "static"));
if (fs.existsSync(publicSrc)) {
  copyRecursive(publicSrc, path.join(serverRoot, "public"));
}

console.log(`==> Prepared standalone Next.js bundle at ${TARGET_DIR}`);
