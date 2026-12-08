"""Cross-process SQLite WAL persistence and rate-limiting coordinator for multi-user hosting."""

from __future__ import annotations

from contextlib import closing
import json
import os
import sqlite3
import time
from typing import Any, Dict, List, Optional, Tuple


class StateDB:
    """Thread-safe and multi-process-safe SQLite WAL store for projects, jobs, and rate limits."""

    def __init__(self, db_path: str):
        self.db_path = os.path.abspath(db_path)
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._init_schema()

    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=15.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return closing(conn)

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    project_id TEXT PRIMARY KEY,
                    owner_hash TEXT NOT NULL,
                    title TEXT DEFAULT '',
                    preset TEXT DEFAULT 'default',
                    source_repo TEXT DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    size_bytes INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_projects_owner ON projects(owner_hash, updated_at DESC);

                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    owner_hash TEXT NOT NULL,
                    status TEXT NOT NULL,
                    progress_json TEXT NOT NULL,
                    artifacts_json TEXT NOT NULL,
                    total_pages INTEGER DEFAULT 0,
                    total_files INTEGER DEFAULT 0,
                    total_lines INTEGER DEFAULT 0,
                    duration_seconds REAL DEFAULT 0.0,
                    warnings_json TEXT NOT NULL,
                    errors_json TEXT NOT NULL,
                    compile_log TEXT DEFAULT '',
                    job_dir TEXT NOT NULL,
                    out_dir TEXT NOT NULL,
                    pages_dir TEXT NOT NULL,
                    profile_path TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_jobs_owner_status ON jobs(owner_hash, status);
                CREATE INDEX IF NOT EXISTS idx_jobs_project_created ON jobs(project_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS rate_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    key TEXT NOT NULL,
                    ts REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_rate_key_ts ON rate_events(key, ts);
                """
            )

    def upsert_project(
        self,
        project_id: str,
        owner_hash: str,
        title: str,
        preset: str,
        source_repo: str = "",
        size_bytes: int = 0,
    ) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO projects(project_id, owner_hash, title, preset, source_repo, created_at, updated_at, size_bytes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id) DO UPDATE SET
                    title=excluded.title,
                    preset=excluded.preset,
                    source_repo=excluded.source_repo,
                    updated_at=excluded.updated_at,
                    size_bytes=excluded.size_bytes
                """,
                (project_id, owner_hash, title, preset, source_repo, now, now, int(size_bytes)),
            )

    def touch_project(self, project_id: str, title: Optional[str] = None, size_bytes: Optional[int] = None) -> None:
        now = time.time()
        with self._connect() as conn:
            if title is not None and size_bytes is not None:
                conn.execute(
                    "UPDATE projects SET updated_at=?, title=?, size_bytes=? WHERE project_id=?",
                    (now, title, int(size_bytes), project_id),
                )
            elif title is not None:
                conn.execute("UPDATE projects SET updated_at=?, title=? WHERE project_id=?", (now, title, project_id))
            elif size_bytes is not None:
                conn.execute("UPDATE projects SET updated_at=?, size_bytes=? WHERE project_id=?", (now, int(size_bytes), project_id))
            else:
                conn.execute("UPDATE projects SET updated_at=? WHERE project_id=?", (now, project_id))

    def get_project_meta(self, project_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE project_id=?", (project_id,)).fetchone()
            return dict(row) if row else None

    def list_owner_projects(self, owner_hash: str, limit: int = 20) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT project_id, title, preset, source_repo, created_at, updated_at, size_bytes
                FROM projects WHERE owner_hash=? ORDER BY updated_at DESC LIMIT ?
                """,
                (owner_hash, int(limit)),
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_project_meta(self, project_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM projects WHERE project_id=?", (project_id,))

    def delete_project_and_jobs(self, project_id: str) -> List[str]:
        """Atomically delete a project and all associated job rows; return job_dirs to remove from disk."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                rows = conn.execute("SELECT job_dir FROM jobs WHERE project_id=?", (project_id,)).fetchall()
                conn.execute("DELETE FROM jobs WHERE project_id=?", (project_id,))
                conn.execute("DELETE FROM projects WHERE project_id=?", (project_id,))
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return [r["job_dir"] for r in rows if r["job_dir"]]

    def create_job(
        self,
        job_id: str,
        project_id: str,
        owner_hash: str,
        job_dir: str,
        out_dir: str,
        pages_dir: str,
        profile_path: str,
    ) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs(
                    job_id, project_id, owner_hash, status, progress_json, artifacts_json,
                    warnings_json, errors_json, job_dir, out_dir, pages_dir, profile_path,
                    created_at, updated_at
                ) VALUES (?, ?, ?, 'queued', ?, '[]', '[]', '[]', ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    project_id,
                    owner_hash,
                    json.dumps(["Build queued..."]),
                    job_dir,
                    out_dir,
                    pages_dir,
                    profile_path,
                    now,
                    now,
                ),
            )

    def set_job_running(self, job_id: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE jobs SET status='running', updated_at=? WHERE job_id=?", (time.time(), job_id))

    def append_job_progress(self, job_id: str, msg: str) -> None:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute("SELECT progress_json FROM jobs WHERE job_id=?", (job_id,)).fetchone()
                if row:
                    arr = json.loads(row["progress_json"])
                    arr.append(msg)
                    if len(arr) > 40:
                        arr = arr[-40:]
                    conn.execute(
                        "UPDATE jobs SET progress_json=?, updated_at=? WHERE job_id=?",
                        (json.dumps(arr), time.time(), job_id),
                    )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def complete_job(
        self,
        job_id: str,
        status: str,
        artifacts: List[Dict[str, Any]],
        total_pages: int,
        total_files: int,
        total_lines: int,
        duration_seconds: float,
        warnings: List[str],
        errors: List[str],
        compile_log: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE jobs SET
                    status=?, artifacts_json=?, total_pages=?, total_files=?, total_lines=?,
                    duration_seconds=?, warnings_json=?, errors_json=?, compile_log=?, updated_at=?
                WHERE job_id=?
                """,
                (
                    status,
                    json.dumps(artifacts),
                    int(total_pages),
                    int(total_files),
                    int(total_lines),
                    float(duration_seconds),
                    json.dumps(warnings),
                    json.dumps(errors),
                    compile_log,
                    time.time(),
                    job_id,
                ),
            )

    def _row_to_job_dict(self, row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["progress"] = json.loads(d.pop("progress_json"))
        d["artifacts"] = json.loads(d.pop("artifacts_json"))
        d["warnings"] = json.loads(d.pop("warnings_json"))
        d["errors"] = json.loads(d.pop("errors_json"))
        return d

    def get_job_record(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            return self._row_to_job_dict(row) if row else None

    def get_latest_job_for_project(self, project_id: str, owner_hash: str) -> Optional[Dict[str, Any]]:
        cutoff = time.time() - 1800
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM jobs
                WHERE project_id=? AND owner_hash=?
                ORDER BY
                    CASE WHEN status IN ('queued','running') AND updated_at > ? THEN 0 ELSE 1 END,
                    created_at DESC
                LIMIT 1
                """,
                (project_id, owner_hash, cutoff),
            ).fetchone()
            return self._row_to_job_dict(row) if row else None

    def get_active_job_for_project(self, project_id: str, owner_hash: str) -> Optional[Dict[str, Any]]:
        cutoff = time.time() - 1800
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM jobs
                WHERE project_id=? AND owner_hash=? AND status IN ('queued','running') AND updated_at > ?
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (project_id, owner_hash, cutoff),
            ).fetchone()
            return self._row_to_job_dict(row) if row else None

    def get_latest_active_job_for_owner(self, owner_hash: str) -> Optional[Dict[str, Any]]:
        cutoff = time.time() - 1800
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM jobs
                WHERE owner_hash=? AND status IN ('queued','running') AND updated_at > ?
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (owner_hash, cutoff),
            ).fetchone()
            return self._row_to_job_dict(row) if row else None

    def get_queue_position(self, job_id: str) -> int:
        cutoff = time.time() - 1800
        with self._connect() as conn:
            row = conn.execute(
                "SELECT status, created_at, updated_at FROM jobs WHERE job_id=?",
                (job_id,),
            ).fetchone()
            if not row or row["status"] != "queued" or float(row["updated_at"] or 0.0) <= cutoff:
                return 0
            cnt_row = conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM jobs
                WHERE status='queued' AND updated_at > ? AND created_at <= ?
                """,
                (cutoff, row["created_at"]),
            ).fetchone()
            return int(cnt_row["cnt"]) if cnt_row else 1

    def count_active_jobs_for_owner(self, owner_hash: str) -> int:
        cutoff = time.time() - 1800  # ignore zombie jobs older than 30m
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM jobs WHERE owner_hash=? AND status IN ('queued','running') AND updated_at > ?",
                (owner_hash, cutoff),
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def get_queue_stats(self) -> Dict[str, int]:
        cutoff = time.time() - 1800
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM jobs WHERE status IN ('queued','running') AND updated_at > ? GROUP BY status",
                (cutoff,),
            ).fetchall()
            counts = {r["status"]: int(r["cnt"]) for r in rows}
            return {"queued_jobs": counts.get("queued", 0), "active_jobs": counts.get("running", 0)}

    def check_and_record_rate_limit(self, key: str, max_events: int, window_sec: float = 60.0) -> Tuple[bool, int]:
        """Atomically prune old timestamps, verify rate budget, and record event if allowed."""
        if max_events <= 0:
            return True, 0
        now = time.time()
        cutoff = now - window_sec
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("DELETE FROM rate_events WHERE key=? AND ts < ?", (key, cutoff))
                rows = conn.execute("SELECT ts FROM rate_events WHERE key=? ORDER BY ts ASC", (key,)).fetchall()
                if len(rows) >= max_events:
                    oldest = float(rows[0]["ts"])
                    retry_after = max(1, int(window_sec - (now - oldest)) + 1)
                    conn.execute("COMMIT")
                    return False, retry_after
                conn.execute("INSERT INTO rate_events(key, ts) VALUES (?, ?)", (key, now))
                conn.execute("COMMIT")
                return True, 0
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def collect_evictable_projects(
        self,
        ttl_sec: float,
        max_per_owner: int,
        owner_hash: Optional[str],
        max_total_bytes: int,
    ) -> List[str]:
        """Return project_ids to delete due to TTL expiry, per-user cap, or global disk quota."""
        now = time.time()
        to_delete: List[str] = []
        with self._connect() as conn:
            exp_rows = conn.execute(
                "SELECT project_id FROM projects WHERE updated_at < ?", (now - ttl_sec,)
            ).fetchall()
            to_delete.extend(r["project_id"] for r in exp_rows)

            if owner_hash and max_per_owner > 0:
                own_rows = conn.execute(
                    "SELECT project_id FROM projects WHERE owner_hash=? ORDER BY updated_at DESC",
                    (owner_hash,),
                ).fetchall()
                if len(own_rows) >= max_per_owner:
                    to_delete.extend(r["project_id"] for r in own_rows[max_per_owner - 1:])

            if max_total_bytes > 0:
                all_rows = conn.execute(
                    "SELECT project_id, size_bytes FROM projects ORDER BY updated_at DESC"
                ).fetchall()
                running = 0
                del_set = set(to_delete)
                for r in all_rows:
                    if r["project_id"] in del_set:
                        continue
                    running += max(0, int(r["size_bytes"] or 0))
                    if running > max_total_bytes:
                        to_delete.append(r["project_id"])
        return list(dict.fromkeys(to_delete))

    def list_all_project_ids(self) -> set[str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT project_id FROM projects").fetchall()
            return {r["project_id"] for r in rows}

    def list_all_job_ids(self) -> set[str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT job_id FROM jobs").fetchall()
            return {r["job_id"] for r in rows}

    def cleanup_jobs_and_rates(self, job_ttl_sec: float, max_per_project: int = 2) -> List[str]:
        """Delete expired, orphaned, stalled, or superseded job rows + old rate_events; return job_dirs to unlink."""
        now = time.time()
        to_delete: List[Tuple[str, str]] = []
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT j.job_id, j.project_id, j.status, j.updated_at, j.job_dir,
                       p.project_id AS existing_proj
                FROM jobs j
                LEFT JOIN projects p ON j.project_id = p.project_id
                ORDER BY j.updated_at DESC
                """
            ).fetchall()

            finished_counts: Dict[str, int] = {}
            for r in rows:
                jid = r["job_id"]
                pid = r["project_id"]
                st = r["status"]
                upd = float(r["updated_at"] or 0.0)
                jdir = r["job_dir"]
                if r["existing_proj"] is None:
                    to_delete.append((jid, jdir))
                    continue
                if st in ("queued", "running"):
                    if now - upd > 7200.0:
                        to_delete.append((jid, jdir))
                    continue
                if job_ttl_sec > 0 and (now - upd) > job_ttl_sec:
                    to_delete.append((jid, jdir))
                    continue
                cnt = finished_counts.get(pid, 0) + 1
                finished_counts[pid] = cnt
                if max_per_project > 0 and cnt > max_per_project:
                    to_delete.append((jid, jdir))

            if to_delete:
                conn.executemany("DELETE FROM jobs WHERE job_id=?", [(jid,) for jid, _ in to_delete])
            conn.execute("DELETE FROM rate_events WHERE ts < ?", (now - 300.0,))
            try:
                conn.execute("PRAGMA wal_checkpoint(PASSIVE);")
            except sqlite3.Error:
                pass
        return [jdir for _, jdir in to_delete if jdir]
