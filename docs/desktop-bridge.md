# Desktop JSON bridge

`desktop_bridge.py` exposes cyclone data to a .NET desktop application.
It is independent of Avalonia, WPF, or WinForms. The original `main.py`
remains unchanged.

## Process protocol

Launch `python desktop_bridge.py` with the repository root as the process
working directory (the legacy config file is `confing.conf`).

- Send **one** UTF-8 JSON object followed by a newline on standard input.
- Read one complete JSON response line from standard output.
- Read standard error concurrently for diagnostics; legacy print calls are
  redirected there.
- Exit code 0 indicates a successful action, 1 an error. An error still
  produces JSON on stdout.
- The bridge handles one request, then exits. For cancellation, terminate the
  child process and dispose of it in the host application.
- Do not block on process exit before reading stdout/stderr: PNG previews can
  result in large JSON responses and pipe buffers can fill up.

Successful envelope:

```json
{"ok":true,"data":{"cyclones":[]}}
```

Error envelope (example):

```json
{"ok":false,"error":{"type":"ValueError","message":"Select at least one cyclone type"}}
```

All dates are strings of the form `YYYY-MM-DD`. `period`: `0` for a
month, `-1` for a decade, and a positive integer for a number of days.
The period selection retains existing legacy boundary rules.

Types are integer IDs: `1` = tropical cyclones (TC), `3` = cyclones (ZN),
`4` = anticyclones (AZ). `selected_cic_ids: null` or an omitted field
selects all matching IDs; `[]` selects none.

## List cyclones

Request:

```json
{"action":"list-cyclones","start_date":"2026-10-01","period":0,"types":[1]}
```

Response data:

```json
{
  "cyclones": [
    {
      "cic_id": 12345,
      "type_id": 1,
      "type_name": "TC",
      "name": "EXAMPLE",
      "first_observation": "2026-10-01T00:00:00",
      "last_observation": "2026-10-03T00:00:00",
      "observation_count": 9
    }
  ]
}
```

Values above are illustrative, not actual database results.

## Preview PNG in memory

Request:

```json
{"action":"preview","start_date":"2026-10-01","period":0,"types":[1],"selected_cic_ids":[12345],"show_pressure":false,"show_names":true,"blanc_type":"TC","dpi":75}
```

Response data contains:

- `mime_type: "image/png"`
- `encoding: "base64"`
- `image_base64`: complete PNG bytes encoded as Base64
- `byte_length`: the unencoded PNG size

Decode `image_base64` in .NET and display the bytes. Preview creates no
PNG/CSV files and never uploads to SMB.

## Generate/export

Request:

```json
{"action":"generate","start_date":"2026-10-01","period":0,"types":[1],"selected_cic_ids":[12345],"save_path":"./test-data/","show_pressure":false,"show_names":true,"blanc_type":"TC","save_png":true,"save_csv":true,"upload_smb":false}
```

Response data:

```json
{"status":"completed","save_path":"./test-data/","saved_files":["/absolute/path/20261001_month_TC.png","/absolute/path/20261001_month_TC.csv"],"smb_requested":false}
```

`saved_files` lists the absolute local paths written by this run, including overwritten outputs. It does not include SMB paths or unrelated existing files.

The legacy generator interprets `save_path` as a **file-name prefix**.
Use a trailing slash if you intend it as a directory; e.g. `./test-data/`.
The bridge requires `save_path` for export, and **never enables SMB unless
`upload_smb` is explicitly true**. The legacy uploader currently logs some
SMB failures without propagating exceptions; successful generation does not
guarantee a successful remote upload.

## Basic checks

From an activated project environment and the repository root:

```powershell
'{"action":"list-cyclones","start_date":"2026-10-01","period":0,"types":[1]}' | python desktop_bridge.py
python -m compileall -q main.py functions.py desktop_bridge.py engine tests
python -m unittest discover -s tests -v
```

The first command requires the real PostgreSQL configuration. The unit tests
use mocks and do not connect to PostgreSQL or upload to SMB.

For the desktop host, set `UseShellExecute=false`, redirect standard input,
output and error, configure UTF-8, and asynchronously consume both output pipes.


## Interactive preview (read-only first iteration)

Set `"interactive":true` on a preview request. The existing response also
contains `hitmap` with the exact PNG width and height, a list of points
(`observation_id`, `cic_id`, `x`, `y`), and tracks (`cic_id`, `segments`).
Each segment is a pair of [x, y] pixel positions. Coordinates use the PNG's
top-left origin, including its explicit tight crop. Only actually drawn artists
are registered; segments are clipped to the map axes. IDs are full database
primary keys, independent of label visibility.

New read-only commands, all using separate read-only PostgreSQL sessions:

```json
{"action":"get-observation","id":42}
{"action":"get-cyclone","id":101}
{"action":"get-dictionaries"}
```

The first two return `data.record` with actual database fields. Coordinates
are the original geographic longitude/latitude, not the displayed 0–360
longitude. The last returns `data.items` grouped by `category`; the delete
type (16) is excluded. The original read commands use read-only sessions. The packaged self-test renders a synthetic track and checks IDs
without using PostgreSQL.

### Overlay colors

Each point also includes `color` (the artist marker edge) and each track
includes `segment_colors` (one actual Matplotlib RGB hex color per entry
of `segments`, in the same order). This keeps stage-specific TC colors
without duplicating styling rules in the GUI. Both fields are additive;
older consumers may ignore them.

## Editing (protocol 3)

`{"action":"capabilities"}` reports protocol version and editing support without connecting to PostgreSQL. Record cards include an opaque `version` digest. A confirmed update request is e.g.:

```json
{"action":"update-observation","id":42,"version":"<version from get-observation>","confirm":true,"changes":{"slp":980,"lon":190}}
```

`update-cyclone` uses the same structure. Only explicitly allowlisted fields can change. Nullable values use JSON null. Geographic coordinates are validated and longitudes above 180 normalized; timestamps are timezone-free ISO strings. Updates compare the full current card under a row lock, validate dictionary categories, and commit atomically; conflicts roll back. Writes use the existing database functions `ciclones.cic_update` and `ciclones.cic_property_update` (SELECT calls with explicit argument types). The changed values are merged with the locked row, so unchanged fields and NULLs are preserved. Both functions return void; the engine re-reads the record and compares all passed business fields before commit. The existing observation trigger updates parent dtu; `cic_update` sets dtu itself. Type 16 remains excluded from the dictionary and cannot be selected as a new value. The GUI protocol is unchanged. No schema change or database audit table is created. A disconnected response after commit is ambiguous; reload the record rather than automatically retrying. Test on a separate database before enabling production writes.

### Optional database audit

`sql/optional_desktop_edit_audit.sql` is a manual, transactional migration for a DBA. It is not applied by the application. It records actual UPDATEs on both source tables with before/after JSON, timestamp, row ID and PostgreSQL session user; the parent dtu-only trigger update is omitted. Shared database credentials cannot identify individual employees. Review permissions, retention and data access before installing. Integration CI uses an isolated PostGIS database with fixtures based on the supplied schema, not production.

### Existing update functions and the local Docker test stand

Production must already provide the two exact signatures documented in `sql/test_update_functions.sql`. The engine never installs or modifies functions, and never falls back to direct UPDATE. The supplied functions use the default SECURITY INVOKER behavior: the login needs EXECUTE and appropriate underlying SELECT/UPDATE rights, including the columns id/cic_id assigned to their existing values. Have the DBA verify production permissions. For the local Docker stand only, install `sql/test_update_functions.sql` and `sql/test_update_function_grants.sql` as the test owner. The latter extends the test user's column UPDATE grants; it is NOT a production migration. The application still refuses edits to primary keys and observation ownership.
