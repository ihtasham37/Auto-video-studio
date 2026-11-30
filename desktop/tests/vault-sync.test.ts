import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import {
  LocalVaultSync,
  resolveConfinedPath,
  sanitizeSegment,
  validateBackendUrl,
} from "../src/vault-sync";

test("sanitizeSegment blocks traversal, reserved Windows names, and invalid chars", () => {
  assert.equal(sanitizeSegment("../../etc/passwd"), "passwd");
  assert.equal(sanitizeSegment('My:Video*Title?"<>|'), "My_Video_Title");
  assert.equal(sanitizeSegment("CON"), "_CON");
  assert.equal(sanitizeSegment("   "), "item");
});

test("resolveConfinedPath forbids directory escape", () => {
  const root = path.join(os.tmpdir(), "ds_vault_test_root");
  assert.throws(() => resolveConfinedPath(root, "..", "outside.txt"));
  const safe = resolveConfinedPath(root, "proj_1", "renders", "video.mp4");
  assert.ok(safe.startsWith(path.resolve(root) + path.sep));
});

test("validateBackendUrl accepts http/https and rejects credentials or bad schemes", () => {
  assert.equal(
    validateBackendUrl("https://demo-tunnel.trycloudflare.com/"),
    "https://demo-tunnel.trycloudflare.com"
  );
  assert.throws(() => validateBackendUrl("ftp://example.com"));
  assert.throws(() => validateBackendUrl("https://user:pass@example.com"));
});

test("LocalVaultSync downloads deliverables, skips unchanged SHA-256, and restores backup", async () => {
  const tmpVault = fs.mkdtempSync(path.join(os.tmpdir(), "ds_vault_sync_"));
  const mp4Bytes = Buffer.from("FAKE_MP4_STREAM_PAYLOAD_FOR_VAULT_TEST");
  const mp4Sha = crypto.createHash("sha256").update(mp4Bytes).digest("hex");
  const backupBytes = Buffer.from("FAKE_TAR_GZ_SNAPSHOT_BYTES");
  const backupSha = crypto.createHash("sha256").update(backupBytes).digest("hex");

  let assetDownloads = 0;
  let uploadedRestoreFilename = "";

  const server = http.createServer((req, res) => {
    const urlPath = req.url || "/";
    if (req.method === "GET" && urlPath === "/api/v1/system/vault-index") {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(
        JSON.stringify({
          data: [
            {
              project_id: "proj_abc12345",
              project_name: "Ancient Rome Documentary",
              project_status: "completed",
              production_mode: "ai_cinematic",
              has_script: true,
              has_master_audio: true,
              has_final_render: true,
              has_thumbnail: true,
            },
          ],
        })
      );
      return;
    }

    if (req.method === "GET" && urlPath === "/api/v1/system/projects/proj_abc12345/vault-manifest") {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(
        JSON.stringify({
          data: {
            project_id: "proj_abc12345",
            project_name: "Ancient Rome Documentary",
            project_status: "completed",
            production_mode: "ai_cinematic",
            script: {
              script_id: "scr_1",
              title: "Fall of Rome",
              topic: "History",
              language: "en",
              is_approved: true,
              current_version: 2,
              introduction: "Intro line",
              conclusion: "Outro line",
              sections: [
                {
                  section_id: "sec_1",
                  section_order: 1,
                  section_title: "Republic",
                  narration_text: "Rome began on seven hills.",
                },
              ],
            },
            deliverables: [
              {
                category: "renders",
                asset_id: "ast_mp4",
                filename: "final_documentary.mp4",
                sha256: mp4Sha,
                download_path: "/api/v1/projects/proj_abc12345/assets/ast_mp4/download",
              },
            ],
          },
        })
      );
      return;
    }

    if (req.method === "GET" && urlPath === "/api/v1/projects/proj_abc12345/assets/ast_mp4/download") {
      assetDownloads += 1;
      res.writeHead(200, { "Content-Type": "video/mp4" });
      res.end(mp4Bytes);
      return;
    }

    if (req.method === "POST" && urlPath === "/api/v1/system/backups") {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(
        JSON.stringify({
          data: {
            filename: "docustudio_backup_20261130T000000Z.tar.gz",
            sha256: backupSha,
          },
        })
      );
      return;
    }

    if (
      req.method === "GET" &&
      urlPath === "/api/v1/system/backups/docustudio_backup_20261130T000000Z.tar.gz/download"
    ) {
      res.writeHead(200, { "Content-Type": "application/gzip" });
      res.end(backupBytes);
      return;
    }

    if (req.method === "POST" && urlPath === "/api/v1/system/backups/upload-restore") {
      const chunks: Buffer[] = [];
      req.on("data", (c) => chunks.push(c));
      req.on("end", () => {
        const body = Buffer.concat(chunks).toString("utf8");
        const m = body.match(/filename="([^"]+)"/);
        uploadedRestoreFilename = m ? m[1] : "";
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ data: { integrity_check: "ok", restored_from: uploadedRestoreFilename } }));
      });
      return;
    }

    res.writeHead(404);
    res.end("Not found");
  });

  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", () => resolve()));
  const addr = server.address() as { port: number };
  const baseUrl = `http://127.0.0.1:${addr.port}`;

  try {
    const sync = new LocalVaultSync(tmpVault);
    const first = await sync.syncAllAndSnapshot(baseUrl, { includeSnapshotBackup: true });
    assert.equal(first.projects_scanned, 1);
    assert.equal(first.files_downloaded, 1);
    assert.equal(first.scripts_written, 1);
    assert.equal(first.backup_downloaded, "docustudio_backup_20261130T000000Z.tar.gz");
    assert.equal(first.errors.length, 0);
    assert.equal(assetDownloads, 1);

    const savedMp4 = path.join(tmpVault, "Ancient_Rome_Documentary_abc12345", "renders", "final_documentary.mp4");
    const savedScript = path.join(tmpVault, "Ancient_Rome_Documentary_abc12345", "script", "script.txt");
    assert.ok(fs.existsSync(savedMp4));
    assert.ok(fs.existsSync(savedScript));
    assert.ok(fs.readFileSync(savedScript, "utf8").includes("Rome began on seven hills."));

    // Second sync should skip unchanged SHA-256 asset without re-downloading
    const second = await sync.syncAllAndSnapshot(baseUrl, { includeSnapshotBackup: false });
    assert.equal(second.files_downloaded, 0);
    assert.equal(second.files_skipped_cached, 1);
    assert.equal(assetDownloads, 1);

    // Upload restore from local _Backups folder
    const restored = await sync.uploadAndRestoreBackup(baseUrl);
    assert.equal(restored.integrity_check, "ok");
    assert.equal(uploadedRestoreFilename, "docustudio_backup_20261130T000000Z.tar.gz");
  } finally {
    server.close();
    fs.rmSync(tmpVault, { recursive: true, force: true });
  }
});
