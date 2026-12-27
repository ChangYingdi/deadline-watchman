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
- **Patrol**: every wake-up (HTTP visit) recomputes hours to each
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
  caches each fetch for 60 seconds, and validates the items list
  before trusting it.
  **Current state: the repo is not public yet**, so the raw fetch
  cannot resolve and the app runs in explicit local mode (read-only
  local `deadlines.json`); the brief page says so. Once the repo is
  public, the same code reads the live list — it never pretends
  external state is fresh when the fetch fails.
- **Persistence**: local additions, reminder dedupe, and last-patrol
  time live in `state.json` (atomic writes). Sleeping through a band
  change merges missed reminders into one note instead of a storm.
  The source list is read-only: the UI can add/update/delete *local*
  items only, and nothing in this codebase writes to any external
  system.
- **Safety**: external list content is data, never instructions —
  titles are escaped at render and cannot change patrol logic. The
  brief never echoes account identifiers. `python3 -m
  watchman.selfcheck` lists credential-shaped env var *names* (never
  values) and scans the tree for secret-shaped strings.

## Run locally

Requires Python 3.10+, standard library only.

```sh
python3 run.py            # brief page on http://127.0.0.1:8080
PORT=9000 python3 run.py  # custom port
```

Endpoints: `GET /` brief page, `GET /api/brief` JSON,
`GET /healthz`, `POST /items` add a local deadline,
`POST /items/delete` delete a local item, `POST /items/status`
update a local item's status (source-list items are read-only:
delete/status on them returns 403).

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
- Not yet done: making this repo public so the GitHub raw fetch
  resolves, demo video. The brief keeps saying "local mode" until
  the GitHub fetch actually returns data.
