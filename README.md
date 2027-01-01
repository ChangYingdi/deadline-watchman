# Deadline Watchman

Your deadlines live in a Sprite that never sleeps on them — and your
API keys never move in.

中文对照：「你的截止日住在一台不打盹的 Sprite 里——而你的 API key
永远不用搬进去。」

Built for the Fly.io Hack-mas (Dec 26, 2026 – Jan 1, 2027). If you run
a dozen deadlines at once — hackathons, bounties, renewals — the list
lives in files, inboxes, and platform pages, and missing one voids the
whole entry. Deadline Watchman keeps the list, the patrol, and the
ordering inside your own Fly Sprite and briefs you on exactly one
thing: the one thing to do today, and why it is that one.

## How it works

- **List**: `deadlines.json` (see `sample-deadlines.json`). Each item
  has a title, the official deadline with its timezone, an internal
  deadline (default: 48h before the official one), an optional prize
  in USD, the next action, a status, and a count of still-open
  external steps.
- **Patrol**: a background timer (default 15 min,
  `WATCHMAN_PATROL_SECONDS`) plus every HTTP visit recomputes hours to each
  internal deadline and bands items overdue / <6h / <24h / <72h /
  later. Ordering: internal deadline, then open external steps, then
  prize. The brief leads with one item and one sentence of why.
- **Connectors (read-only)**: the Sprites connector is Fly.io
  Machines (read-only scope, authorized for this Sprite); the app
  reads the Machines app list through the Sprites gateway at
  `sprite.internal`, where the gateway injects the token — no
  credential ever enters the Sprite. The deadline list lives in
  this GitHub repo and is read from its raw URL with a plain
  unauthenticated HTTPS GET. The interface is
  `watchman/connectors.py`:
  `GitHubConnector` fetches `deadlines.json` from the public raw URL
  (override with `GITHUB_DEADLINES_URL`), caps the payload at 256 KiB,
  caches each fetch for 60 seconds, sends `Cache-Control: no-cache`
  so a CDN copy cannot serve a stale list, and validates the items list
  before trusting it.
  **Current state: this repo is public** and `/api/brief` reports
  `source=github`, `connector_status=connected`, plus the Machines
  connector read through the gateway (`machines.status=connected`,
  with each app's name and state). If a fetch ever fails the app
  degrades to explicit local mode and says so — it never pretends
  external state is fresh.
- **Persistence**: local additions, reminder dedupe, and last-patrol
  time live in `state.json` (atomic writes). Sleeping through a band
  change merges missed reminders into one note instead of a storm.
  The source list is read-only: the UI can add/update/delete *local*
  items only, and nothing in this codebase writes to any external
  system.
- **Safety**: external list content is data, never instructions —
  titles are escaped at render and cannot change patrol logic. The
  brief never echoes account identifiers. **Push**: set
  `WATCHMAN_WEBHOOK_URL` (https only) and each item entering
  overdue/<6h/<24h is POSTed once per band as Slack/Discord/ntfy
  JSON (`watchman/notify.py`); the URL is never logged or rendered,
  and unconfigured means no push — the brief says so. `python3 -m
  watchman.selfcheck` lists credential-shaped env var *names* (never
  values) and scans the tree for secret-shaped strings.

## Run locally

Requires Python 3.10+, standard library only.

```sh
WATCHMAN_ALLOW_WRITES=1 python3 run.py  # local, writes on
python3 run.py            # read-only, like the public demo
PORT=9000 python3 run.py  # custom port
```

Endpoints: `GET /` brief page, `GET /api/brief` JSON,
`GET /healthz`. Writes are **off by default** (public demo is
read-only; every POST returns 403). For local use set
`WATCHMAN_ALLOW_WRITES=1` to enable `POST /items`,
`POST /items/delete`, `POST /items/status` for *local* items
(source-list items stay read-only: delete/status returns 403).

## Test

```sh
python3 -m unittest discover -s tests -v
python3 -m watchman.selfcheck
```

## Status / honesty box

- Local MVP: patrol engine, brief page, local CRUD overlay, degraded
  mode, zero-credential self-check — done and tested.
- Deployed: running in a Fly Sprite (`deadline-watchman`) with a
  public demo URL, a $1.00 USD spend limit, and the read-only
  Fly.io Machines Sprites connector authorized for this Sprite.
  `/api/brief` reports the Machines connector status read through
  the Sprites gateway (`sprite.internal`, token injected by the
  gateway, never seen by this code).
- Repo is public; the GitHub raw fetch resolves and the demo
  brief runs on the live list. The Hack-mas form was submitted on
  2026-12-27; results are due by January 7, 2027. Judge media in
  `media/` (three frames + 15s slideshow, rendered locally from
  real patrol output by `tools/make_media.py`; the Machines frame
  is a labelled SAMPLE because this org honestly has zero Fly
  apps — a Sprite is not an app).
- Push boundary, honestly: timer patrol + webhook push are built
  and tested locally; the live Sprite gets them on the next
  token-approved redeploy, and a webhook URL must be configured
  there before anything is actually pushed. Band changes missed
  while asleep merge into one note instead of a storm.
