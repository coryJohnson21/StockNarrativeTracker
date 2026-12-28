# Murmur

**We don't just summarise the chatter. We measure whether it moves the stock.**

Murmur reads earnings calls, SEC filings, podcasts, finance videos and X, and scores which stocks and themes are gaining narrative momentum. Then it checks itself against prices:

- **The score** is backtested point-in-time against forward returns net of SPY.
- **The sources** each carry a track record on their explicit buy/sell calls, which sets how much their mentions count.
- **The stories** show how the stock moved after they broke, on its own and against SPY.

See the live results at `/about`, or the full detail at `/research`.

## Architecture

```
Frontend (Next.js 14)     Backend (FastAPI)        Database
      │                         │                    │
  Dashboard ──────── REST ────► Ingest Router ──────► PostgreSQL
  Stocks Page                   Stocks Router          + pgvector
  Themes Page                   Themes Router
  Sources Page                  Sources Router
  Ingest Form                      │
                              AI Pipeline:
                              1. yt-dlp download
                              2. Whisper transcription
                              3. GPT-4o extraction
                              4. text-embedding-3-small
                              5. Momentum scoring
```

## Quick Start (Docker)

```bash
# 1. Clone and set up env
cp backend/.env.example backend/.env
# Edit backend/.env and add your OPENAI_API_KEY

# 2. Export key for docker-compose
export OPENAI_API_KEY=sk-...

# 3. Start everything
docker-compose up --build

# Frontend: http://localhost:3000
# Backend API: http://localhost:8000
# API Docs: http://localhost:8000/docs
```

## Local Development

### Backend

```bash
cd backend

# Install deps (requires Python 3.11+)
pip install -r requirements.txt

# Install ffmpeg (required for yt-dlp audio extraction)
brew install ffmpeg   # macOS
# apt install ffmpeg  # Ubuntu

# Copy and fill in env
cp .env.example .env
# Set DATABASE_URL and OPENAI_API_KEY

# Start PostgreSQL with pgvector (via Docker)
docker run -d \
  --name narrativetracker-db \
  -e POSTGRES_USER=narrativetracker \
  -e POSTGRES_PASSWORD=narrativetracker \
  -e POSTGRES_DB=narrativetracker \
  -p 5432:5432 \
  pgvector/pgvector:pg16

# Run migrations (or let FastAPI auto-create on startup)
alembic upgrade head

# Start server
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Migrations are the source of truth for the schema. The app also runs `Base.metadata.create_all` on startup as a dev convenience, but that only adds missing tables and never alters existing ones — every model change still needs a migration. If a database was bootstrapped by `create_all` alone (no `alembic_version` table), mark it as current before upgrading:

```bash
alembic stamp head
```

### Operational notes

- **Auto-ingest** (`ENABLE_AUTO_INGEST=true`) runs podcast/YouTube polling hourly, Reddit every two hours, a market-data refresh every six, and the research refresh daily. Each periodic task sleeps one interval before its first run so dev reloads don't fire them.
- **Catching up after downtime.** Pollers only take the newest few items since their last poll. To fill a gap: `POST /api/podcasts/poll-all?since=YYYY-MM-DD&max_new=15`, `POST /api/sec/scan?since=YYYY-MM-DD`, and `POST /api/reddit/{id}/poll` (Reddit has no history; hot posts are whatever is hot now).
- **Reloads kill background jobs.** The dev server runs `uvicorn --reload`; saving any backend file while an ingest is running makes uvicorn wait for that job before restarting (the API stops answering) or, if the worker is killed, leaves sources stuck in `pending`/`processing`. Recover with `docker compose exec backend python -m app.tasks.reprocess_stuck`. For a long backfill, run it as a detached process rather than through an endpoint.
- **Reddit** blocks `www.reddit.com/*.json` for non-browser clients; the client uses `api.reddit.com`, which serves the same JSON to a descriptive User-Agent.

### Newsletters by email

Newsletters are ingested like any other source (`source.type = "newsletter"`, counted under News). Forwarding headers and footers are stripped, and the same issue arriving twice is ingested once. All `NEWSLETTER_*` settings go in `backend/.env`.

#### Gmail inbox (no public URL needed)

Murmur reads a dedicated Gmail account over IMAP every 30 minutes (`NEWSLETTER_POLL_INTERVAL_MINUTES`).

1. Create a new Gmail account just for newsletters. Nearly everything in its inbox gets ingested, so don't use your own.
2. Turn on 2-Step Verification for it: Google Account → Security.
3. Create an app password at <https://myaccount.google.com/apppasswords>.
4. Add both to `backend/.env`:

   ```
   NEWSLETTER_EMAIL=your-newsletter-inbox@gmail.com
   NEWSLETTER_EMAIL_PASSWORD=<the 16-letter app password>
   ```

5. Restart the backend: `docker compose restart backend`.
6. Subscribe to newsletters with that address, or forward them to it. Confirmation emails still have to be clicked in Gmail.

Check now instead of waiting (this also works with `ENABLE_AUTO_INGEST` off, which stops the periodic check):

```bash
docker compose exec backend python -m app.tasks.newsletter_poll
```

Mail is never deleted or marked read. Handled messages get a Gmail label: `murmur-ingested`, or `murmur-skipped` for mail that is too short, too large (over 10 MB), unreadable, from a sender not on the allowlist, sent by Google itself (`@google.com` or `@accounts.google.com`, such as security alerts), or that failed processing five times. Remove the label to have Murmur try that message again. To ingest something Google sent, such as a Google Alert, forward it from another account. Each check takes the 10 oldest unlabelled messages, so a backlog clears over several checks. Only the inbox is read: rescue newsletters from Spam, and don't archive them before they are labelled.

#### Webhook (needs a public URL)

1. Set `NEWSLETTER_WEBHOOK_SECRET` to a long random string of letters and digits. Without it the endpoint answers 503.
2. In Postmark (inbound stream) or SendGrid (Inbound Parse, with "POST the raw, full MIME message" **off**), set the webhook URL to `https://murmur:<secret>@<your-host>/api/newsletters/inbound`. An `X-Webhook-Secret` header works too.

The rest of the API has no authentication, so expose only `/api/newsletters/inbound` to the internet, not the whole backend.

#### Who can submit

Optionally set `NEWSLETTER_ALLOWED_SENDERS` (comma-separated addresses or `@domains`); it applies to both routes. A manual forward comes from your address; direct subscriptions and a mail filter's auto-forward keep the newsletter's. Empty accepts anyone who knows the address.

### Backend tests

```bash
cd backend
pip install -r requirements-dev.txt
pytest
```

### Frontend

```bash
cd frontend

# Install deps
npm install

# Copy env
cp .env.local.example .env.local

# Start dev server
npm run dev
# Open http://localhost:3000
```

## Database Schema

| Table | Description |
|-------|-------------|
| `sources` | YouTube videos and uploaded transcripts |
| `transcripts` | Full text + 1536-dim pgvector embedding |
| `stocks` | Unique tickers extracted across all sources |
| `themes` | Investment themes (AI, Nuclear, etc.) |
| `stock_mentions` | Per-source stock mentions with sentiment |
| `theme_mentions` | Per-source theme mentions with sentiment |
| `stock_momentum` | Computed momentum scores for stocks |
| `theme_momentum` | Computed momentum scores for themes |
| `stories` | One development about a stock; members via `stock_mentions.story_id` |
| `alert_events` | In-app notifications (story spreading, signal change, divergence) |

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/ingest/youtube` | Submit YouTube URL for processing |
| POST | `/api/ingest/transcript` | Upload pre-transcribed text |
| POST | `/api/newsletters/inbound` | Inbound-email webhook for forwarded newsletters (Postmark or SendGrid) |
| GET | `/api/stocks/trending` | Trending stocks by momentum score |
| GET | `/api/stocks/{ticker}/mentions` | All mentions for a stock |
| GET | `/api/themes/trending` | Trending themes by momentum score |
| GET | `/api/themes/{name}/mentions` | All mentions for a theme |
| GET | `/api/sources` | List all ingested sources |
| DELETE | `/api/sources/{id}` | Delete a source and its data |
| GET | `/api/dashboard/stats` | Summary stats for dashboard |
| GET | `/api/stocks/{ticker}/calls` | Explicit buy/sell/hold calls made about a stock |
| POST | `/api/research/refresh` | Pull daily prices (+ SPY) and rebuild point-in-time momentum snapshots |
| GET | `/api/research/backtest` | Forward returns by score quintile and rank IC per factor (`horizon`, `buckets`, `min_mentions_7d`) |
| GET | `/api/research/status` | Snapshot and price coverage |
| GET | `/api/research/reliability` | Per-channel track record on explicit calls and the resulting mention weight |
| POST | `/api/research/reliability/recompute` | Re-score channels from stored calls and prices (`horizon`) |
| POST | `/api/research/backfill-embeddings` | Embed past mention contexts and score novelty (one-time, oldest first) |
| GET | `/api/stocks/{ticker}/stories` | The stock's stories in the window: first source, spread, price reaction, coverage (`days`, `limit`) |
| GET | `/api/alerts` | Notifications, newest first (`scope=all\|watchlist`, `kind=story\|signal\|label`, `unread_only`, `before`) |
| GET | `/api/alerts/unread-count` | Unread counts, overall and for watchlist names |
| POST | `/api/alerts/{id}/read` / `/api/alerts/read-all` | Mark one, or everything in a `scope`, read |
| POST | `/api/alerts/evaluate` | Run the watchlist divergence detectors now |
| GET | `/api/themes/{name}/index` | Equal-weight basket index of a theme's co-mentioned stocks vs. weekly narrative, with lead/lag (`days`) |

Full interactive docs at: `http://localhost:8000/docs`

## Momentum Score (0–100)

Scores are computed as a weighted combination:

| Factor | Weight | Description |
|--------|--------|-------------|
| Share of voice | 30% | Percentile rank of this entity's share of all mentions in the last 30 days — relative attention that doesn't inflate just because more sources were ingested that week |
| Growth | 30% | Last 7 days vs. the *preceding* 23 days (non-overlapping baseline), as a log-ratio shrunk toward "no change" with pseudo-counts so a single mention can't register as a spike |
| Sentiment | 25% | Mention-weighted average sentiment relative to the universe-wide average, shrunk toward neutral for small samples |
| Cross-source diversity | 15% | Unique sources mentioning this entity (saturates at 5) |

Self-mentions (a company discussed in its own filing) are down-weighted to 0.3 in every component. Each result also carries a `confidence` of `low` / `medium` / `high` derived from mention count and source diversity — treat `low` sentiment readings as anecdotes, not signals.

Scores refresh automatically after each source is processed, or on demand via `POST /api/ingest/refresh-momentum`.

## Does the score predict anything?

The Research page (`/research`) is the honest answer. `POST /api/research/refresh` pulls a year of daily closes for every tracked stock plus SPY, then rebuilds a **point-in-time** momentum snapshot for every stock-day since the first mention — each day's score uses only mentions published on or before that day. `GET /api/research/backtest?horizon=20` joins those snapshots to forward returns and reports:

- mean and median SPY-excess return by score quintile, with hit rate and the top-minus-bottom spread;
- the rank correlation (information coefficient) between forward return and the score and each of its components (sentiment, 7-day mentions, share of voice);
- the mean of per-day ICs and its t-stat, so a single lucky week can't carry a factor.

A positive, significant IC on sentiment means narrative leads price. A negative one means attention peaks late and the signal is contrarian. Treat anything under a few hundred observations across 20+ days as a hypothesis. With `ENABLE_AUTO_INGEST=true` the refresh runs daily.

### Is anyone saying anything new?

Ten sources repeating one headline is one signal, not ten. Each mention's context is embedded (`text-embedding-3-small`, stored in pgvector on `stock_mentions.embedding`) and given a **novelty** score: one minus its cosine similarity to the closest thing any *other* source said about the same stock in the preceding 30 days. Echoes land near 0, new angles near 1, and the first mention in a window is unmeasured (`NULL` at ingest, `1.0` after backfill). The trending table tags each stock's week as **new** or **echo** from the 7-day mean (`novelty_7d`). Run `POST /api/research/backfill-embeddings` once to cover mentions ingested before this existed — cents, not dollars.

### Did the theme narrative lead or chase the basket?

Each theme page builds a daily-rebalanced **equal-weight index** (base 100) of the theme's most co-mentioned stocks from stored closes — a stock with a gap sits out that day rather than breaking the series — and lines it up week by week with the theme's mention volume and mention-weighted sentiment. Three rank correlations per factor answer the lead/lag question: this week's narrative against *next* week's basket return (narrative **leads**), the same week (**coincident**), or *last* week's (narrative **chases** price). A verdict needs six overlapping weeks and |ρ| ≥ 0.3, and is labeled as a hypothesis — weekly buckets over a quarter are a small sample.

### Where do the sources disagree?

The stock page surfaces three divergences, each a pure function over already-aggregated numbers (`services/signals.py`) so the thresholds are tested:

- **Management vs. market** — the latest filing's guidance direction against media tone (raised guidance with negative coverage, or a cut with bullish coverage, is an alert), or a ≥30-point sentiment gap between filings and outside coverage.
- **Narrative vs. price** — a ≥20-point week-over-prior sentiment shift against a ≥5% move in the opposite direction over the last 20 trading days. Early recognition or a trap; the backtest's sentiment IC says which has been more common.
- **Crowding** — top-quintile attention this week, sentiment beyond ±50, and novelty ≤ 0.3: everyone saying the same thing about a stale story. The attention literature finds this is where continuation gives way to reversal.

Every detector requires a minimum sample and returns nothing rather than guessing when an input is missing.

### What's the story, and is it spreading?

A mention count can't say *what* is being discussed. Each embedded mention joins a **story** -- one underlying development (an earnings report, a CEO leaving, a deal) or one recurring line of commentary -- stored in `stories` and linked by `stock_mentions.story_id` (`services/stories.py`). Matching is two-stage, because embeddings alone can't draw the line: on NVDA's November coverage, mentions of the same CEO scandal had a median similarity of 0.64 while unrelated generic mentions reached 0.77. So a mention joins one of the stock's stories active within the last 7 days outright only at cosine >= 0.75 to its centroid; otherwise `gpt-4o-mini` decides whether it's the same development as one of those stories, or names a new one and tags it **event** or **commentary**. Counts, who broke it and the spread are always derived from member mentions, so reprocessing a source can't leave a story stale.

The stock page's **Stories** panel shows each story with who reported it first, how many distinct outlets carried it, how fast it reached three, and the stock's move since the last close before it broke (raw and net of SPY).

**Notifications** (`/notifications`, `services/alerts.py`) are raised when:

- an **event** story about any stock reaches three distinct outlets within 72 hours of its first mention (outlets, not mentions: a subreddit or X account counts once). Its headline is rewritten from several members at that point;
- a **watchlist** name's signal label changes;
- a divergence detector (above) starts firing for a **watchlist** name -- re-run after each source, the insider scan and the research refresh, at most once per 14 days per signal.

Each alert has a unique `dedupe_key`, so evaluators can run as often as they like. To group mentions ingested before this existed, run detached: `docker compose exec -d backend python -m app.tasks.backfill_stories --days 30` (`--ticker`, `--reset`, `--no-model` available).

### Who is actually right?

Every explicit buy/sell/avoid call from a **media** source is judged against the stock's SPY-excess return over the next 20 trading days (hold and watch take no side and aren't scored; SEC filings never produce calls — a company's own 10-Q is not a recommendation). Calls are grouped by channel — the podcast, YouTube channel, or subreddit, falling back to source type — and each channel gets a **reliability weight** of `0.5 + shrunk hit rate`, where the hit rate is pulled toward a coin flip by ten pseudo-calls. A channel with no record is exactly 1.0; one that's right 70% of the time over a real sample is about 1.2; 3-for-3 is about 1.1, because three lucky calls aren't skill. That weight multiplies the channel's mentions in the live momentum score, so a bullish take from a source with a good record counts for more than the same words from one that's usually wrong. It is deliberately *not* used in the point-in-time snapshots — a track record is built from outcomes that happen after each snapshot day, and using it there would be look-ahead bias.

## AI Pipeline

1. **Audio extraction** — `yt-dlp` downloads audio from YouTube at 64kbps MP3 (max 25MB for Whisper)
2. **Transcription** — OpenAI Whisper API converts audio to text
3. **Entity extraction** — GPT-4o in JSON mode extracts:
   - Stock tickers + company names + sentiment (-100 to +100)
   - Investment themes + sentiment + context
   - 2–3 sentence investment summary
4. **Embedding** — `text-embedding-3-small` generates 1536-dim vector stored in pgvector
5. **Momentum refresh** — Scores recomputed for all stocks/themes after each ingestion

## Deployment

### Vercel (Frontend)
```bash
cd frontend
vercel deploy
# Set NEXT_PUBLIC_API_URL to your Railway backend URL
```

### Railway (Backend)
1. Create a new Railway project
2. Add a PostgreSQL service and enable the pgvector extension
3. Deploy from `./backend` directory
4. Set `DATABASE_URL` and `OPENAI_API_KEY` environment variables
5. The `Dockerfile` handles ffmpeg installation

## Roadmap

### Phase 1 — MVP (current)
- [x] YouTube ingestion + Whisper transcription
- [x] GPT-4o entity extraction (stocks, themes, sentiment)
- [x] Momentum scoring algorithm
- [x] Trending stocks and themes dashboards
- [x] Source management with status tracking

### Phase 2 — Growth
- [ ] Bulk YouTube playlist/channel ingestion
- [ ] Scheduled re-scoring (cron)
- [x] In-app notifications for spreading stories and watchlist signal changes
- [ ] Email/Slack delivery for notifications
- [ ] Semantic search across transcripts (pgvector)
- [ ] Per-ticker detail page with mention history chart

### Phase 3 — Scale
- [ ] Celery + Redis for async job queue
- [ ] Multi-user with auth
- [ ] Custom watchlists
- [ ] Export to CSV/PDF
- [ ] API rate limiting and usage tracking
# Murmur
