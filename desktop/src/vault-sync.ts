import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { Readable } from "node:stream";
import { pipeline } from "node:stream/promises";

export interface VaultDeliverableItem {
  category: string;
  asset_id: string;
  filename: string;
  mime_type?: string;
  size_bytes?: number;
  sha256?: string;
  download_path: string;
  created_at?: string | null;
}

export interface VaultScriptPayload {
  script_id: string;
  title: string;
  topic?: string;
  language?: string;
  is_approved?: boolean;
  current_version?: number;
  full_narration_text?: string;
  introduction?: string;
  conclusion?: string;
  sections?: Array<{
    section_id?: string;
    section_order?: number;
    section_title?: string;
    narration_text?: string;
  }>;
  updated_at?: string | null;
}

export interface ProjectVaultManifest {
  project_id: string;
  project_name: string;
  project_status: string;
  production_mode: string;
  updated_at?: string | null;
  script?: VaultScriptPayload | null;
  deliverables: VaultDeliverableItem[];
}

export interface VaultIndexProject {
  project_id: string;
  project_name: string;
  project_status: string;
  production_mode: string;
  updated_at?: string | null;
  has_script: boolean;
  has_master_audio: boolean;
  has_final_render: boolean;
  has_thumbnail: boolean;
}

export interface LocalBackupEntry {
  filename: string;
  path: string;
  size_bytes: number;
  modified_at: string;
}

export interface VaultSyncResult {
  synced_at: string;
  vault_dir: string;
  projects_scanned: number;
  files_downloaded: number;
  files_skipped_cached: number;
  scripts_written: number;
  backup_downloaded: string | null;
  errors: string[];
}

const WINDOWS_RESERVED = new Set([
  "CON",
  "PRN",
  "AUX",
  "NUL",
  "COM1",
  "COM2",
  "COM3",
  "COM4",
  "COM5",
  "COM6",
  "COM7",
  "COM8",
  "COM9",
  "LPT1",
  "LPT2",
  "LPT3",
  "LPT4",
  "LPT5",
  "LPT6",
  "LPT7",
  "LPT8",
  "LPT9",
]);

export function getDefaultVaultDir(): string {
  return path.join(os.homedir(), "Documents", "DocuStudio_Projects");
}

export function validateBackendUrl(rawUrl: string): string {
  const trimmed = (rawUrl || "").trim().replace(/\/+$/, "");
  if (!trimmed) {
    throw new Error("Backend URL must not be empty.");
  }
  const parsed = new URL(trimmed);
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new Error("Only http:// and https:// backend URLs are allowed.");
  }
  if (parsed.username || parsed.password) {
    throw new Error("Backend URL must not contain embedded credentials.");
  }
  return `${parsed.protocol}//${parsed.host}${parsed.pathname.replace(/\/+$/, "")}`;
}

export function sanitizeSegment(raw: string, fallback = "item", maxLen = 80): string {
  const base = path.basename((raw || "").trim());
  let cleaned = base
    .replace(/[<>:"/\\|?*\x00-\x1f]/g, "_")
    .replace(/\.\.+/g, "_")
    .replace(/\s+/g, "_")
    .replace(/^_+|_+$/g, "");
  if (!cleaned) {
    cleaned = fallback;
  }
  const stem = cleaned.split(".")[0]?.toUpperCase() || "";
  if (WINDOWS_RESERVED.has(stem)) {
    cleaned = `_${cleaned}`;
  }
  if (cleaned.length > maxLen) {
    const ext = path.extname(cleaned);
    const keepStem = cleaned.slice(0, Math.max(8, maxLen - ext.length));
    cleaned = `${keepStem}${ext}`;
  }
  return cleaned;
}

export function resolveConfinedPath(rootDir: string, ...segments: string[]): string {
  const resolvedRoot = path.resolve(rootDir);
  const candidate = path.resolve(resolvedRoot, ...segments);
  if (candidate !== resolvedRoot && !candidate.startsWith(resolvedRoot + path.sep)) {
    throw new Error(`Path escapes local vault directory: ${candidate}`);
  }
  return candidate;
}

export function sha256FileSync(filePath: string): string {
  const hash = crypto.createHash("sha256");
  const fd = fs.openSync(filePath, "r");
  const buf = Buffer.allocUnsafe(65536);
  try {
    let bytesRead = 0;
    while ((bytesRead = fs.readSync(fd, buf, 0, buf.length, null)) > 0) {
      hash.update(bytesRead === buf.length ? buf : buf.subarray(0, bytesRead));
    }
  } finally {
    fs.closeSync(fd);
  }
  return hash.digest("hex");
}

function formatScriptText(projectName: string, script: VaultScriptPayload): string {
  const lines: string[] = [
    `Project: ${projectName}`,
    `Title: ${script.title}`,
    `Topic: ${script.topic || ""}`,
    `Language: ${script.language || "en"} | Version: v${script.current_version ?? 1} | Approved: ${Boolean(script.is_approved)}`,
    "",
  ];
  if (script.introduction) {
    lines.push("=== INTRODUCTION ===", script.introduction.trim(), "");
  }
  for (const section of script.sections || []) {
    lines.push(
      `=== ${section.section_order ?? ""}. ${section.section_title || "Section"} ===`,
      (section.narration_text || "").trim(),
      ""
    );
  }
  if (script.conclusion) {
    lines.push("=== CONCLUSION ===", script.conclusion.trim(), "");
  }
  if (!script.sections?.length && script.full_narration_text) {
    lines.push("=== FULL NARRATION ===", script.full_narration_text.trim(), "");
  }
  return lines.join("\n");
}

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    const body = await res.text().catch(() => "");
    throw new Error(`HTTP ${res.status} from ${url}: ${body.slice(0, 240)}`);
  }
  return (await res.json()) as T;
}

async function downloadFileAtomically(
  url: string,
  destPath: string,
  expectedSha256?: string
): Promise<"downloaded" | "skipped"> {
  if (fs.existsSync(destPath) && expectedSha256) {
    const currentHash = sha256FileSync(destPath);
    if (currentHash.toLowerCase() === expectedSha256.toLowerCase()) {
      return "skipped";
    }
  }

  fs.mkdirSync(path.dirname(destPath), { recursive: true });
  const tmpPath = `${destPath}.${process.pid}.${Date.now()}.tmp`;

  try {
    const res = await fetch(url);
    if (!res.ok || !res.body) {
      throw new Error(`Download failed (${res.status}) for ${url}`);
    }
    const readable = Readable.fromWeb(res.body as unknown as import("node:stream/web").ReadableStream);
    await pipeline(readable, fs.createWriteStream(tmpPath));

    if (expectedSha256) {
      const actualHash = sha256FileSync(tmpPath);
      if (actualHash.toLowerCase() !== expectedSha256.toLowerCase()) {
        throw new Error(`SHA-256 verification mismatch for ${path.basename(destPath)}`);
      }
    }

    fs.renameSync(tmpPath, destPath);
    return "downloaded";
  } catch (err) {
    if (fs.existsSync(tmpPath)) {
      try {
        fs.unlinkSync(tmpPath);
      } catch {
        // Ignore temp cleanup failure
      }
    }
    throw err;
  }
}

export class LocalVaultSync {
  public readonly vaultDir: string;
  public readonly backupsDir: string;

  constructor(vaultDir?: string) {
    this.vaultDir = path.resolve(vaultDir || getDefaultVaultDir());
    this.backupsDir = resolveConfinedPath(this.vaultDir, "_Backups");
    fs.mkdirSync(this.vaultDir, { recursive: true });
    fs.mkdirSync(this.backupsDir, { recursive: true });
  }

  public listLocalBackups(): LocalBackupEntry[] {
    if (!fs.existsSync(this.backupsDir)) {
      return [];
    }
    const entries: LocalBackupEntry[] = [];
    for (const name of fs.readdirSync(this.backupsDir)) {
      if (!name.endsWith(".tar.gz")) continue;
      const full = resolveConfinedPath(this.backupsDir, name);
      const st = fs.statSync(full);
      if (!st.isFile()) continue;
      entries.push({
        filename: name,
        path: full,
        size_bytes: st.size,
        modified_at: st.mtime.toISOString(),
      });
    }
    return entries.sort((a, b) => b.modified_at.localeCompare(a.modified_at));
  }

  public pruneOldBackups(maxKeep = 5): void {
    const backups = this.listLocalBackups();
    for (const old of backups.slice(Math.max(1, maxKeep))) {
      try {
        fs.unlinkSync(old.path);
      } catch {
        // Ignore unlink errors
      }
    }
  }

  public async syncProject(
    rawBackendUrl: string,
    projectId: string
  ): Promise<{ downloaded: number; skipped: number; scriptsWritten: number }> {
    const baseUrl = validateBackendUrl(rawBackendUrl);
    const resp = await fetchJson<{ data: ProjectVaultManifest }>(
      `${baseUrl}/api/v1/system/projects/${encodeURIComponent(projectId)}/vault-manifest`
    );
    const manifest = resp.data;
    const folderName = `${sanitizeSegment(manifest.project_name, "project", 56)}_${sanitizeSegment(
      manifest.project_id.slice(-8),
      "id",
      16
    )}`;
    const projectDir = resolveConfinedPath(this.vaultDir, folderName);
    fs.mkdirSync(projectDir, { recursive: true });

    let scriptsWritten = 0;
    if (manifest.script) {
      const scriptDir = resolveConfinedPath(projectDir, "script");
      fs.mkdirSync(scriptDir, { recursive: true });
      const textContent = formatScriptText(manifest.project_name, manifest.script);
      const jsonContent = JSON.stringify(manifest.script, null, 2);

      const txtPath = resolveConfinedPath(scriptDir, "script.txt");
      if (!fs.existsSync(txtPath) || fs.readFileSync(txtPath, "utf8") !== textContent) {
        fs.writeFileSync(txtPath, textContent, "utf8");
        scriptsWritten += 1;
      }
      const jsonPath = resolveConfinedPath(scriptDir, "script.json");
      if (!fs.existsSync(jsonPath) || fs.readFileSync(jsonPath, "utf8") !== jsonContent) {
        fs.writeFileSync(jsonPath, jsonContent, "utf8");
      }
    }

    let downloaded = 0;
    let skipped = 0;
    for (const item of manifest.deliverables || []) {
      const categoryDir = sanitizeSegment(item.category || "assets", "assets", 24);
      const fileName = sanitizeSegment(item.filename || `${item.asset_id}.bin`, "asset.bin", 110);
      const destPath = resolveConfinedPath(projectDir, categoryDir, fileName);
      const dlUrl = `${baseUrl}${item.download_path.startsWith("/") ? item.download_path : `/${item.download_path}`}`;
      const outcome = await downloadFileAtomically(dlUrl, destPath, item.sha256);
      if (outcome === "downloaded") {
        downloaded += 1;
      } else {
        skipped += 1;
      }
    }

    return { downloaded, skipped, scriptsWritten };
  }

  public async syncAllAndSnapshot(
    rawBackendUrl: string,
    options: { includeSnapshotBackup?: boolean; maxLocalBackups?: number } = {}
  ): Promise<VaultSyncResult> {
    const baseUrl = validateBackendUrl(rawBackendUrl);
    const errors: string[] = [];
    let filesDownloaded = 0;
    let filesSkipped = 0;
    let scriptsWritten = 0;
    let backupDownloaded: string | null = null;

    const indexResp = await fetchJson<{ data: VaultIndexProject[] }>(
      `${baseUrl}/api/v1/system/vault-index`
    );
    const projects = indexResp.data || [];

    for (const proj of projects) {
      try {
        const res = await this.syncProject(baseUrl, proj.project_id);
        filesDownloaded += res.downloaded;
        filesSkipped += res.skipped;
        scriptsWritten += res.scriptsWritten;
      } catch (err) {
        errors.push(
          `Project ${proj.project_name}: ${err instanceof Error ? err.message : String(err)}`
        );
      }
    }

    if (options.includeSnapshotBackup !== false) {
      try {
        const created = await fetchJson<{ data: { filename: string; sha256?: string } }>(
          `${baseUrl}/api/v1/system/backups`,
          { method: "POST" }
        );
        const backupName = sanitizeSegment(created.data.filename, "backup.tar.gz", 120);
        const destArchive = resolveConfinedPath(this.backupsDir, backupName);
        const dlUrl = `${baseUrl}/api/v1/system/backups/${encodeURIComponent(backupName)}/download`;
        await downloadFileAtomically(dlUrl, destArchive, created.data.sha256);
        backupDownloaded = backupName;
        this.pruneOldBackups(options.maxLocalBackups ?? 5);
      } catch (err) {
        errors.push(
          `Snapshot backup: ${err instanceof Error ? err.message : String(err)}`
        );
      }
    }

    return {
      synced_at: new Date().toISOString(),
      vault_dir: this.vaultDir,
      projects_scanned: projects.length,
      files_downloaded: filesDownloaded,
      files_skipped_cached: filesSkipped,
      scripts_written: scriptsWritten,
      backup_downloaded: backupDownloaded,
      errors,
    };
  }

  public async uploadAndRestoreBackup(
    rawBackendUrl: string,
    filename?: string
  ): Promise<Record<string, unknown>> {
    const baseUrl = validateBackendUrl(rawBackendUrl);
    const backups = this.listLocalBackups();
    if (backups.length === 0) {
      throw new Error("No local backup archive found in Documents/DocuStudio_Projects/_Backups.");
    }
    const chosen = filename
      ? backups.find((b) => b.filename === sanitizeSegment(filename, "", 160))
      : backups[0];
    if (!chosen) {
      throw new Error(`Local backup archive '${filename}' was not found.`);
    }

    const blob = await fs.openAsBlob(chosen.path, { type: "application/gzip" });
    const form = new FormData();
    form.append("file", blob, chosen.filename);

    const res = await fetch(`${baseUrl}/api/v1/system/backups/upload-restore`, {
      method: "POST",
      body: form,
    });
    if (!res.ok) {
      const body = await res.text().catch(() => "");
      throw new Error(`Upload restore failed (${res.status}): ${body.slice(0, 300)}`);
    }
    const parsed = (await res.json()) as { data: Record<string, unknown> };
    return parsed.data;
  }
}
