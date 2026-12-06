# CP2PDF v2.1 REST API Reference

The Web backend exposes a stateless, multi-user REST API over WSGI (`cp2pdf.web.wsgi:app`).

## Session Authentication
- Browser clients automatically receive an `HttpOnly; SameSite=Lax` cookie `cp2pdf_sid`.
- Programmatic API clients may persist that cookie jar **or** pass a dedicated token header:
  ```
  X-CP2PDF-Session: <your-12-to-128-char-alphanumeric-token>
  ```
- Accessing another session's project or job returns **`403 Forbidden`**.
- Exceeding rate or concurrency limits returns **`429 Too Many Requests`** with a `Retry-After` header.

---

## Endpoints

### `GET /api/health`
Returns server status, available system binaries, and active/queued job counts.

### `GET /api/schema`
Returns the full `PROFILE_SCHEMA`, all `BUILTIN_PRESETS`, and `default_profile`.

### `GET /api/projects`
Lists workspaces owned by the current session (`project_id`, `title`, `preset`, `source_repo`, timestamps, `size_bytes`).

### `POST /api/projects`
Create a workspace:
- **Demo**: `{"mode": "demo", "preset": "icpc_world_finals"}`
- **Empty**: `{"mode": "empty", "preset": "default"}`
- **GitHub Repo**: `{"mode": "github", "github_url": "https://github.com/owner/repo/tree/main/subdir", "preset": "classic_kactl"}`
- **Multi-file JSON**: `{"mode": "files", "preset": "default", "files": [{"path": "Math/gcd.cpp", "content_b64": "..."}]}`
- **Raw Zip Upload**: `Content-Type: application/zip` body (optional `?preset=default` query param)

### `GET /api/projects/<project_id>`
Returns workspace tree, resolved `profile`, and `selected_count`.

### `POST /api/projects/<project_id>/scan`
Accepts optional `{"profile": {...}}` and rescans workspace files in memory without persisting profile settings on the server (used by the browser-saved style workflow).

### `PUT /api/projects/<project_id>/profile?rescan=0|1`
Optional REST helper to persist `BuildProfile` on the server (pass `rescan=0` for fast saves without walking the directory tree).

### `GET / PUT / DELETE /api/projects/<project_id>/file`
- `GET ?path=Graphs/dijkstra.cpp` → returns `{path, binary, content, size}`
- `PUT` with `{"path": "...", "content": "..."}` → creates/updates a file
- `DELETE ?path=...` → deletes a file or directory

### `POST /api/projects/<project_id>/preview-tex`
Accepts optional `{"profile": {...}}` and returns `{tex, stats: {files, lines}}`.

### `POST /api/projects/<project_id>/build?wait=0|1`
Accepts optional `{"profile": {...}}` and starts a compilation job (`202 Accepted`, or `200 OK` when `?wait=1`).

### `GET /api/jobs/<job_id>`
Returns job `status` (`queued` | `running` | `completed` | `failed`), `progress`, `artifacts`, `total_pages`, `total_lines`, `duration_seconds`, `warnings`, `errors`, and `compile_log`.

### `GET /api/jobs/<job_id>/page/<artifact_id>/<page_num>.png`
Returns rendered PNG page preview (`125` DPI).

### `GET /api/jobs/<job_id>/inline/<pdf_name>`
Streams the compiled PDF with `Content-Disposition: inline` for browser PDF viewers.

### `GET /api/jobs/<job_id>/download/<target>`
Downloads a `.pdf`, `.tex`, or `bundle.zip` (all generated PDFs + `.tex` + `cp2pdf.profile.json`).

---

## `curl` Example

```bash
SID="my_team_session_token_12345"

# 1. Create a workspace directly from GitHub
PROJ=$(curl -s -X POST http://127.0.0.1:8000/api/projects \
  -H "X-CP2PDF-Session: $SID" \
  -H "Content-Type: application/json" \
  -d '{"mode":"github","github_url":"https://github.com/Ahmed-Salamaa/cp2pdf/tree/main/samples/sample_repo","preset":"icpc_world_finals"}')
PID=$(echo "$PROJ" | python3 -c "import sys,json; print(json.load(sys.stdin)['project_id'])")

# 2. Compile synchronously and download bundle.zip
JOB=$(curl -s -X POST "http://127.0.0.1:8000/api/projects/$PID/build?wait=1" \
  -H "X-CP2PDF-Session: $SID")
JID=$(echo "$JOB" | python3 -c "import sys,json; print(json.load(sys.stdin)['job_id'])")

curl -s -H "X-CP2PDF-Session: $SID" \
  "http://127.0.0.1:8000/api/jobs/$JID/download/bundle.zip" -o cp_trd_bundle.zip
```
