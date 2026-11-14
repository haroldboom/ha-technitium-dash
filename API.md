# Add-on HTTP API

The add-on (`technitium_dash/app/server.py`) is the only thing that talks to
Technitium. The dashboard page and the Home Assistant integration talk only to the
add-on, over the API below. It listens on port **8081** inside the container.

All paths are relative to the add-on root. Under Home Assistant ingress the page is
served from `/api/hassio_ingress/<token>/`, so the page always uses relative URLs
(`api/nodes`, never `/api/nodes`).

## Auth

- Requests from the ingress proxy (`172.30.32.2`) are trusted.
- Every other request needs `Authorization: Bearer <api_key>` when an API key is set.
  As an add-on there always is one: set in the options, or generated into
  `/data/api_key`.
- `GET api/health` is always open.
- Every `POST` also needs the header `X-Dash: 1`.

## Caching

Every read from Technitium is cached for `cache_seconds`, keyed by path and
parameters, so any number of browsers plus the integration cost one upstream call per
key per window. Failed calls are cached for 5 seconds.

- `settings/get` (blocking state) is cached for at most 3 seconds during the 30
  seconds after a pause or resume, and never past the end of a running pause.
- Drift is cached for max(300, `cache_seconds`), or 120 seconds when the check could
  not finish. `api/drift?force=1` recomputes, at most once every 30 seconds.
- A write drops the cached reads of the section it changed, and the cached drift.

## Read

| Path | Returns |
|---|---|
| `GET api/health` | `{"ok": true, "tokenConfigured": bool, "urlConfigured": bool, "version": "…"}` |
| `GET api/config` | `{"cacheSeconds": 30, "version": "…", "ingress": bool}` |
| `GET api/nodes` | `{"cluster": bool, "nodes": [{"short", "name", "ip", "role", "state", "version", "lastSeen"}], "error"?}` |
| `GET api/blocking` | `{"nodes": [{"short", "name", "ok", "error", "enableBlocking", "temporaryDisableBlockingTill", "blockingType", "blockListUrlCount"}]}` |
| `GET api/drift[?force=1]` | The full drift report, below |
| `GET api/summary[?range=LastHour]` | Everything the integration needs in one call, below |
| `GET tapi/<path>` | A Technitium read, passed through. Allowed: `dashboard/stats/get`, `dashboard/stats/getTop`, `logs/query`, `allowed/list`, `blocked/list`, `cache/list`, `apps/list` |

`range` is one of `LastHour`, `LastDay`, `LastWeek`, `LastMonth`, `LastYear`.
For `tapi/logs/query` the add-on fills in the node's Query Logs app.

### `api/drift`

```json
{
  "generatedAt": "2026-10-14T00:58:00Z",
  "nodes": ["ns1", "ns2"],
  "ok": false,
  "sections": [
    {"id": "settings", "title": "Settings", "ok": false,
     "diffs": [{"key": "forwarders", "values": {"ns1": ["1.1.1.1"], "ns2": ["9.9.9.9"]}}]}
  ],
  "errors": [{"node": "ns2", "section": "apps", "error": "timed out"}]
}
```

Sections are `settings`, `allowed`, `blocked` and `apps`. A section that could not be
checked has `ok: false`, no diffs, and an entry in `errors`. The report's `ok` is
true only when every section is ok and there are no errors.

### `api/summary`

```json
{
  "generatedAt": "2026-10-14T01:00:00Z",
  "cacheSeconds": 30,
  "range": "LastHour",
  "cluster": {"totalQueries": 1263, "totalBlocked": 26, "totalCached": 1198,
              "totalNxDomain": 763, "totalServerFailure": 0, "totalClients": 14,
              "blockedPct": 2.1, "cachedPct": 94.9,
              "blockListZones": 2020734, "allowedZones": 0, "blockedZones": 0},
  "nodes": [
    {"short": "ns1", "name": "ns1.dns.example", "role": "Primary",
     "state": "Self", "version": "15.6.1", "reachable": true,
     "blocking": {"enabled": true, "pausedUntil": null},
     "stats": {"…": "same keys as cluster"}}
  ],
  "drift": {"ok": true, "differences": 0, "errors": 0,
            "checkedAt": "2026-10-14T00:58:00Z",
            "sections": {"settings": 0, "allowed": 0, "blocked": 0, "apps": 0}},
  "errors": []
}
```

- `stats` is `null` and `reachable` is false when a node fails; `blocking` is `null`
  when its settings could not be read. Percentages are 0 to 100, one decimal.
- `drift` comes from the drift cache and never forces a recompute. It is `null` until
  the first check has run. `differences` counts real differences; `errors` counts
  checks that could not run (added in 0.3.8; before that they were counted as
  differences).

## Write

`POST tapi/<path>` with a JSON or form body. Anything not listed is refused.

| Path | Parameters |
|---|---|
| `allowed/add`, `allowed/delete` | `domain`, `node` |
| `blocked/add`, `blocked/delete` | `domain`, `node` |
| `cache/flush` | `node` |
| `cache/delete` | `domain`, `node` |
| `settings/temporaryDisableBlocking` | `minutes`: 5 to 60, in steps of 5 |
| `settings/set` | `enableBlocking`: `true` only |

The two settings calls go to the primary without a `node`; Technitium relays them to
every node. Blocking can be paused or resumed, never switched off for good.

The answer is Technitium's own JSON (`{"status": "ok", …}` or
`{"status": "error", "errorMessage": "…"}`).
