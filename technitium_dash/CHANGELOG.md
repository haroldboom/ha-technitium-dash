# Changelog

## 0.3.13

- **The Drift tab no longer lists every section twice.** Sections that match are a row of
  green chips under the verdict; only a section that differs, or couldn't be checked, gets
  its own card with the details.

## 0.3.12

- **The in-sync glint sweeps left to right**, from one node to the other, instead of
  running down the bar.
- **The "in sync" label holds still while the glint moves.** The animation used to make
  the browser redraw the bar on every frame, which could nudge the sideways text on iPhone.

## 0.3.11

- **Blocking and refresh are back at the top of the page**, above the node pictures.
- **The sync status joins the two node pictures.** It is now an upright bar between
  them: green with a moving glint when the nodes are in sync, dashed amber when they
  differ. Tap it for the drift check. Its short labels are "failed" and "partial"
  (the tooltip explains them).
- **A node that can't be reached never shows as in sync.** The bar turns dashed red and
  says "offline" as soon as a node is unreachable, without waiting for the next drift check.

## 0.3.10

- **The nodes and the sync check are one compact row.** The two node pictures now sit
  side by side at the top of every tab, joined by the in-sync badge (tap it for the drift
  check). This replaces the separate sync pill and the tall node cards on the Overview.
- **Each node tile shows its name and role, plus a status dot on its letter.** The "Online"
  chip and the "seen just now" line are gone. IP, version and last-seen time are in the
  tile's tooltip. A node that can't be reached goes grey and says Unreachable.
- The version only shows on the tiles when the nodes run different versions.

## 0.3.9

- **New look, to sit alongside a pixel-art Home Assistant dashboard.** Night-purple
  palette over a pixel-art forest backdrop, translucent pill chips in the header,
  rounded glass panels, and pill-shaped buttons and inputs.
- **The tabs are picture tiles** with one-word labels: Overview, Queries, Domains,
  Blocking, Drift. The full names show as tooltips.
- **Each node card is a pixel-art picture** with the name, role and version over a
  bottom fade, plus an Online chip in the corner.
- The light theme keeps the same pictures on a warm parchment background.
- The page uses the system font (the one the HA app uses) and no longer loads Google Fonts.
- The add-on serves the pictures at `img/<name>.jpg`, by exact file name only.

## 0.3.8

**Updating:** `technitium_url` no longer has a built-in default. Your saved address is
kept. If the add-on won't start after the update, enter the primary node's URL again on
the Configuration tab.

- **Blocking status keeps up with a pause or resume.** The change takes a few seconds to
  reach the other nodes, and the page used to read the old state straight away and keep
  showing it for `cache_seconds`. It now re-reads until the nodes agree. The integration's
  Blocking switch does the same, so it no longer flips back until the next poll.
- **When a pause runs out**, the pill shows "Resuming…" for a moment and then "Blocking
  on". Before, it said "Off" in red until the next refresh. The integration refreshes
  just after a pause ends as well.
- **A node that doesn't answer is no longer reported as drift.** The page says the check
  is incomplete, and **Nodes in sync** and **Drift differences** go *unknown* (new
  `errors` attribute) instead of raising a problem. An incomplete check is retried after
  2 minutes, not 5.
- **The query log recovers straight away after a node blip.** One failed lookup used to
  hide a node's log for 10 minutes.
- The add-on's cache now throws away old entries. Before, every distinct log search
  stayed in memory until the add-on restarted.
- A server error now answers with a message instead of a dropped connection, a stalled
  client is cut off after 30 seconds, and the add-on supports Home Assistant's
  **Watchdog**.
- The moving pulse on the sync line at the top now passes behind the "in sync" label
  instead of across it.
- The page no longer falls back to built-in node names when the cluster can't be read,
  and its wording fits clusters that aren't exactly two nodes.
- The integration has **diagnostics** (API key removed).
- Releases are now created by a workflow when a `vX.Y.Z` tag is pushed. It checks that
  the add-on, integration and changelog versions match.

## 0.3.7

- The add-on image now builds on Alpine 3.24. Alpine 3.20 reached end of life in
  April 2026, so its Python and OpenSSL had stopped getting security fixes.
- The integration looks up its devices with Home Assistant's newer per-entry call.
  The old one is deprecated and stops working in Home Assistant 2027.8. Older Home
  Assistant versions still work.

## 0.3.6

- Every reachable node now shows **Online**. Before, the node the add-on talks to said
  "Online (this node)" and the others said "Connected".

## 0.3.5

- Tap the **Blocking** pill at the top for a menu: pause on all nodes for 5 / 15 / 30 min
  or 1 h, or **Resume blocking now** while paused, plus a link to the Blocking tab.
- The shield on the pill is green while blocking is on.

## 0.3.4

- Fixed the giant tick on the **Resume blocking now** button, which also pushed the page
  sideways on phones. Icons inside buttons now have a fixed size.
- The drift check no longer reports "1 differs" while blocking is paused. Each node
  stamps the pause end time a fraction of a millisecond apart, so that field is now
  ignored. Pause state is still shown per node on the Blocking tab.

## 0.3.3

- Icons: the add-on store and the integration now show the Technitium logo (the
  integration ships it in `brand/`, which needs Home Assistant 2026.3 or later).

## 0.3.2

- The cluster **Clients** count is now the number of distinct devices across all nodes.
  Technitium's own cluster figure undercounted (it showed 7 for nodes with 7 and 5
  clients when 10 devices were involved). Fixes the dashboard card and the
  integration's cluster Clients sensor.

## 0.3.1

- The add-on store page now has a description (the add-on folder had no README).

## 0.3.0

- Pauses can be 5 to 60 minutes in 5-minute steps (the dashboard keeps its 5 / 15 / 30 /
  60 buttons).
- Integration 0.3.0: a **Blocking** switch (off pauses blocking on every node, and it
  flips back on when Technitium re-enables blocking) and a **Blocking pause length**
  slider that sets how long. Blocking still can't be turned off for good from HA.

## 0.2.0

- Pause blocking on every node for 5, 15, 30 or 60 minutes from the Blocking tab, and
  resume early. Technitium turns blocking back on by itself when the pause ends. Needs
  Settings **Modify** on the dashboard user. The add-on refuses every other settings
  change, including turning blocking off.
- Integration 0.2.0: `pause_blocking` and `resume_blocking` actions.

## 0.1.4

- Header drops the title and logo (the Home Assistant panel already has a heading). The
  sync status leads the header (its own row on phones), with blocking and the refresh
  controls next to it or below.
- The light/dark toggle moved to the footer.

## 0.1.3

- Fix: the add-on never announced itself to Supervisor, so the integration didn't show up
  under Discovered. The base image's init started the server with an empty environment
  (no `SUPERVISOR_TOKEN`; it also made the version show as "dev"). The add-on now logs a
  line either way.

## 0.1.2

- Header shows the Technitium logo (just the logo on phones) instead of "Home DNS". The
  add-on fetches the logo from your primary node and caches it for a day; if it can't,
  the header falls back to the name.

## 0.1.1

- Tidier header on phones: two fixed rows (title, refresh and theme; then sync status and
  blocking) instead of buttons wrapping onto a third line.

## 0.1.0

- First release: overview, query log, block/allow, read-only blocking status and
  node drift check for a Technitium DNS cluster, with HA ingress, a refresh-interval
  picker, server-side caching, and Supervisor discovery for the integration.
