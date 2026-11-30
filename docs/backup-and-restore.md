# DocuStudio_AI — Backup, Cleanup & Restore Runbook (v1.0.0)

## 1. Storage & Disk Health Monitoring

Inspect live disk usage, SQLite database + WAL byte size, per-project asset consumption, and model cache usage:
```bash
curl -fsS http://localhost:8000/api/v1/system/storage-health
```

---

## 2. Safe Temp Cleanup & Orphaned Asset Detection

DocuStudio_AI distinguishes **referenced database assets** (in `project_assets`, `audio_assets`, `scene_assets`, `render_assets`, `thumbnail_assets`, and `checkpoints`) from abandoned `.tmp` staging files and unreferenced orphan files. **Referenced assets are never deleted.**

1. Preview cleanup without deleting anything (`dry_run: true`):
```bash
curl -X POST http://localhost:8000/api/v1/system/cleanup \
  -H "Content-Type: application/json" \
  -d '{"dry_run": true, "clean_temp": true, "clean_orphans": true}'
```

2. Clean only interrupted `.tmp` files safely:
```bash
curl -X POST http://localhost:8000/api/v1/system/cleanup \
  -H "Content-Type: application/json" \
  -d '{"dry_run": false, "clean_temp": true, "clean_orphans": false}'
```

---

## 3. Creating a Verified Snapshot Backup

Backups use SQLite's native Online Backup API (`sqlite3.Connection.backup`), verify `PRAGMA integrity_check == ok`, compute SHA-256 digests for the database and every stored project file, and write a versioned `.tar.gz` archive under `./data/backups/` (or `/app/data/backups/` in Docker).

```bash
curl -X POST http://localhost:8000/api/v1/system/backups
```

List available backups:
```bash
curl -fsS http://localhost:8000/api/v1/system/backups
```

---

## 4. Restoring From a Backup Archive

1. Stop active rendering jobs or scheduled workflows before restoring.
2. Invoke restore with an exact backup filename from `GET /api/v1/system/backups`:
```bash
curl -X POST http://localhost:8000/api/v1/system/backups/restore \
  -H "Content-Type: application/json" \
  -d '{"filename": "docustudio_backup_YYYYMMDDTHHMMSSZ.tar.gz"}'
```
3. The restore procedure automatically:
   - Blocks symlinks and path traversal entries
   - Verifies every archived file's SHA-256 hash against `manifest.json`
   - Verifies `PRAGMA integrity_check == ok` on the snapshot DB before swapping
   - Disposes pooled SQLAlchemy engines, replaces the DB + project asset directories, and runs `run_migrations()`
