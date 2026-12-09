# Live Shopping Question Network Graph

**One-tap question chips for live-shopping viewers, ranked by what actually moves add-to-cart and orders.**

A personal project. This repository contains:
- an interactive story page that explains the idea, with a live demo;
- a production-ready engine: data pipeline, question network graph stored in a database, and a REST API;
- tests that check the engine recovers known effects end to end.

> All data in this repository is **synthetic**. No real platform data is included. The engine reads real tables through the
> data contracts described below, and the sample generator produces data in exactly that shape.

---

## 1. The problem

When a viewer in a live-shopping session has a doubt (size, material, COD, "will it fit my 14-inch laptop?"), asking is hard:

1. **In a typical live-shopping app, the Ask ("Tanya") button pre-fills a fixed request such as "Tolong tampilkan produk ini"** ("please show this product"). To ask a real question, the viewer
   must delete the text, think of a question, type it on a phone keyboard and send it, all while the live keeps moving.
2. **People avoid effort.** Most members of an online community never post: Nielsen's 90-9-1 rule of thumb says about 90%
   only read. Users scan rather than read; Nielsen Norman Group estimates they read at most 28% of the words on a page.
   Krug's *Don't Make Me Think* sums it up: when people have to think, they leave.
3. **Unasked questions cost sales.** In a randomized test on a live-streaming platform, giving viewers the information they
   needed raised sales by about 2.6% (AMCIS 2023). That tool answered questions; ours makes the question one tap.

## 2. The solution

- When a viewer taps **Ask** on a product, they see **3 question chips** picked for that product and that viewer.
  One tap posts the question in the chat, and the host answers it once, on camera.
- **10 seconds after the host pins the product**, the viewer gets **follow-up chips** for 15 seconds. These appear only
  for products the viewer asked about, and only one question can be sent per widget.
- The host gets **no extra widget**: the chip arrives as a normal chat message.
- Chips are ranked by **impact on add-to-cart and orders**, not by popularity. A chip is never shown when the product
  listing already answers the question, or when the viewer already asked or saw it.

## 3. How the engine works

```mermaid
flowchart LR
  S[(9 source tables)] --> C[1 Clean]
  C --> E[2 Extract questions]
  E --> A[3 Attribute outcomes]
  P[(User profiles)] --> SG[4 Segments]
  A --> G[5 Build graph]
  SG --> G
  G --> V{6 Evaluate + quality gates}
  V -->|pass| DB[(Versioned graph DB)]
  DB --> API[7 REST API]
  API -->|impressions / taps| FB[(feedback)]
```

| Step | Module | What it does |
|---|---|---|
| 1 Clean | `qrec/clean.py` | Keeps viewer and buyer messages and masks PII (phone numbers, emails). Normalises slang (`brp` becomes `berapa`). Drops emoji-only messages, the untouched default Ask text, copy-paste spam and double sends. **Links every message to a product** in this order: product card, then a "No.13" reference to the product bag, then the item pinned at that moment. In private chat it uses the shared product card or link, carried to later messages. Detects whether the question was **answered**: in live, a host reply to the user or a pin of the asked item within 3 minutes; in private chat, a seller reply within 1 hour. Every dropped row is counted in the run report. |
| 2 Extract | `qrec/extract.py` | Maps messy text to 47 canonical questions ("intents"). The `rule` backend is the offline default; `claude-api` uses Claude. A product can only get questions its attributes allow, so a lunch bag never gets "is it heat-proof?". The same extractor reads each listing description to find the questions the **listing already answers**. Unmatched question-like messages are saved for taxonomy review. |
| 3 Attribute | `qrec/attribution.py` | For each ask, did the same user add **the same item** to cart within 1 hour, or order it within 24 hours? Cancelled orders are excluded and returns are flagged. Uplift is measured only on **single-question conversations**: in multi-question chats, the reply to one question looks like an answer to the others and inflates uplift. |
| 4 Segments | `qrec/profiles.py` | Puts each buyer into coarse segments: buyer stage (new / casual / loyal), price band (budget / mid / premium), age, gender and city tier. Missing values become `unknown`. Only stage and price are used for ranking. |
| 5 Graph | `qrec/graph_build.py` | Builds the network graph (below). Every rate is shrunk with empirical Bayes from product to category to global to the pooled base rate, so thin data borrows strength instead of producing wild numbers. |
| 6 Evaluate | `qrec/evaluate.py` | Runs a time-split hold-out (hit@3 against popularity baselines). On sample data it also checks recovery of the planted truth. Quality gates must pass before a version is published. |
| 7 Serve | `qrec/ranker.py`, `qrec/api.py` | Holds the active graph version in memory and answers in under 1 ms, about 5 ms including HTTP. It reloads automatically when a new version is activated. |

### The question network graph

```mermaid
graph LR
  P[Product] -- IN_CATEGORY --> C[Category]
  P -- "HAS_QUESTION<br/>share, answered by listing?,<br/>order / ATC uplift, importance" --> Q[Question]
  C -- "HAS_QUESTION (backoff)" --> Q
  S[Viewer segment] -- "PREFERS<br/>ask lift, uplift vs all" --> Q
  Q -- "NEXT<br/>asked after" --> Q
  Q -- "DRIVES<br/>uplift + 95% CI, P(uplift>0)" --> O((ATC / Order / Return))
```

The graph answers three questions:
- **Which products have the most important questions?** Importance = ask share × (not answered by listing) × value.
- **Which question has the highest order / add-to-cart factor?** Uplift = P(outcome | answered) − P(outcome | not answered), with a 95% interval and P(uplift > 0).
- **Which question is best for which viewer profile?** Ask lift = how much more a segment asks it; uplift vs all = how much better an answer converts that segment.

### Ranking

```
score(q) = relevance(q) × value(q)

relevance  first chip : share of this product's questions that are q (shrunk to the category)
           follow-up  : 0.65 × P(q | questions already asked) + 0.35 × share        (NEXT edges, product → category → global)
           × segment fit = geometric mean of the viewer's segment ask-lifts for q
value      = order uplift + 0.3 × add-to-cart uplift for this product, adjusted by the viewer's segments (floor 0.002)
rules      drop questions the product cannot get, the listing already answers, or the viewer already asked or saw
```

Modes: `impact` (default), `gap` (relevance only, listing-answered questions hidden), `popularity` (relevance only).
Every chip comes back with human-readable **reasons** and its **evidence**: asks on the product, answered and
unanswered askers, and whether the estimate comes from the product or from its category.

## 4. Results (synthetic sample data)

The sample (`qrec/sample_data.py`) contains 100 products, 20k users, 900 live sessions and 20k private chats, with dirt
added on purpose and **planted** effects. That lets us check that the engine finds what we hid. These numbers show the
logic works; they are not a real-world result.

| Check | Engine | Baseline |
|---|---|---|
| Hold-out hit@3, first question | **0.49** | 0.42 category popularity, 0.38 global popularity |
| Hold-out hit@3, follow-up question | **0.62** | 0.55 popularity only |
| Rank correlation, estimated vs planted order uplift | **0.64** | |
| Share of best possible value captured by the top-3 chips | **90.5%** | 52.7% popularity ranking |
| Planted segment preferences recovered | new: COD / retur / original; budget: voucher / ongkir / COD; premium: garansi / original; loyal: fit / size / stock | |

The full run report is in `data/qrec_report.json`. It covers data-quality counts, extraction coverage, attribution
rates, graph sizes, evaluation results and quality gates.

## 5. Repository layout

```
design/story/index.html     interactive scroll story + embedded demo with a guided tutorial (the presentation)
design/wireframe/           clickable buyer-app + host-app demo (vanilla JS, canvas animation)
src/qrec/                   PRODUCTION ENGINE
  contracts.py              the 9 input datasets (columns, types)
  sources.py, sql/          sample / CSV / SQL (Presto, Hive, Trino) sources + query templates
  clean.py, extract.py, attribution.py, profiles.py, graph_build.py, evaluate.py
  store.py                  versioned graph tables in SQLite (ANSI SQL, portable to Postgres)
  ranker.py, api.py         serving
  pipeline.py               CLI that runs everything
  sample_data.py            synthetic data in contract shape with planted effects
src/qengine/                first prototype (taxonomy + extractors are reused by qrec)
tests/test_qrec.py          16 end-to-end + unit tests
docs/openapi.json           API specification
research/, design/*.md      competitor scan, value logic
```

## 6. Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cd src
python -m qrec.pipeline --source sample          # build the graph (about 35 s) -> data/qrec.db + data/qrec_report.json
uvicorn qrec.api:app --port 8000                 # API; interactive docs at http://localhost:8000/docs
cd .. && pytest -q                               # 16 tests (about 25 s)
```

### Open the HTML story and demo

**Live:** https://ilhamzul.github.io/Live-Shopping-Question-Network-Graph/ (GitHub Pages)

The story page embeds the demo in an iframe, so serve the folder over HTTP:

```bash
python3 -m http.server 8080
# story + guided tutorial: http://localhost:8080/design/story/index.html
# demo on its own:         http://localhost:8080/design/wireframe/index.html
```

Opening `design/story/index.html` directly from disk also works in Chrome and Firefox. The demo runs fully offline with
its own simulated data in `design/wireframe/data.js`, and the tutorial starts with the **Start tutorial** button above the
two phones. It has been tested with Playwright in Chrome, Firefox and at mobile width.

## 7. Running on real data

1. Export the 9 datasets, one file per contract: `<name>.csv` or `<name>.parquet`.

   | dataset | key columns |
   |---|---|
   | `products` | item_id, shop_id, name, category, price, stock, attributes_json, description |
   | `live_sessions` | session_id, shop_id, start_ts, end_ts |
   | `live_session_items` | session_id, item_id, display_no (the "No.13" viewers see) |
   | `live_pins` | session_id, item_id, pin_ts, unpin_ts |
   | `live_chat` | msg_id, session_id, user_id, role (viewer / host / system), ts, text, ref_item_id |
   | `private_chat` | msg_id, conversation_id, shop_id, user_id, sender (buyer / seller), ts, text, mentioned_item_id |
   | `atc_events` | user_id, item_id, ts, session_id |
   | `orders` | order_id, user_id, item_id, ts, gmv, status (completed / cancelled / returned), session_id |
   | `user_profiles` | user_id, gender, age, orders_365d, avg_order_value, city_tier |

   Full types: `GET /v1/contracts`. To see the exact format, run
   `python -m qrec.pipeline --source sample --write-sample exports/`.

2. Run `python -m qrec.pipeline --source csv --input-dir exports/`. Alternatively, use `SqlSource` with a DB-API
   connection; the templates are in `src/qrec/sql/`, and the table names are placeholders to fill in.
3. Every parameter (time windows, shrinkage strengths, ATC weight, follow-up delay) is in `src/qrec/config.py` and can be
   overridden with an environment variable `QREC_<NAME>`, for example `QREC_ORDER_WINDOW_S=172800`.

The pipeline exits with code 2 and does **not** publish if a quality gate fails: too few asks, too few products, or hit@3
below 0.25.

## 8. API reference

Base URL `http://localhost:8000`. Interactive docs at `/docs`; the specification is in `docs/openapi.json`.

| Method | Path | Purpose |
|---|---|---|
| POST | `/v1/recommendations` | **The chips to show**: first question (Ask button) or follow-up after the host pins |
| POST | `/v1/feedback` | Log chip `impression` / `tap` / `dismiss` events (input for the online A/B uplift) |
| GET | `/v1/products/ranking?limit=&category=` | Products with the most important unanswered questions, each with its top 3 |
| GET | `/v1/products/{item_id}/questions` | All questions of one product: share, listing coverage, uplift, importance, rank |
| GET | `/v1/questions?sort=value\|order_uplift\|atc_uplift\|n_asks` | Which questions drive orders and add-to-cart (uplift, 95% CI, P>0) |
| GET | `/v1/questions/{question_id}` | One question: outcome stats, segments that ask it most or convert best, products where it matters, next questions |
| GET | `/v1/segments` | Viewer segments with user and ask counts |
| GET | `/v1/segments/{segment}/questions?sort=fit\|ask_lift\|value` | Best questions for a segment, e.g. `stage:new`, `price:budget` |
| GET | `/v1/graph` | Node-link export of the graph (products, categories, questions, segments, edges) |
| GET | `/health`, `/v1/model`, `/v1/contracts` | Health, active version and run report, input contracts |
| POST | `/v1/admin/activate/{version}` | Roll forward or back to a stored graph version |

### `POST /v1/recommendations`

Request body:

| field | type | meaning |
|---|---|---|
| `item_id` | int, required | product the viewer is asking about |
| `stage` | `first` \| `followup` | `first` = viewer tapped Ask; `followup` = after the host pinned the product |
| `user_id` | int | the viewer's stored profile personalises the ranking |
| `profile` | object | explicit profile instead of the stored one: `orders_365d`, `avg_order_value`, `age`, `gender`, `city_tier` |
| `asked` | list of question ids | already asked by this viewer about this product (oldest first); drives follow-ups |
| `seen` | list of question ids | already seen answered in chat, so not offered again |
| `k` | 1–10, default 3 | number of chips |
| `mode` | `impact` \| `gap` \| `popularity` | ranking objective |

```bash
curl -s localhost:8000/v1/recommendations -H 'content-type: application/json' \
  -d '{"item_id": 1000029, "profile": {"orders_365d": 0, "avg_order_value": 50000}, "k": 3}'
```

```jsonc
{
  "request_id": "8a3edd73bf52", "model_version": "v20261209-174837-890",
  "item_id": 1000029, "stage": "first", "mode": "impact",
  "viewer_segments": ["stage:new", "price:budget"], "segment_source": "profile",
  "show_after_s": 0, "hide_after_s": null, "latency_ms": 0.26,
  "items": [
    { "position": 1, "question_id": "retur", "text": "Bisa retur kalau tidak cocok?",
      "score": 0.10625, "ask_share": 0.1824, "segment_fit": 1.172,
      "expected_order_uplift": 0.1538, "expected_atc_uplift": 0.3465, "confidence": 0.993,
      "answered_by_listing": false,
      "evidence": { "asks_on_product": 115, "answered_askers": 34, "unanswered_askers": 23, "estimate_level": "product" },
      "reasons": [ "18% of questions about this product",
                   "An answer lifts orders by +15.4 pts and add-to-cart by +34.6 pts (P>0: 99%)",
                   "New buyers (stage) ask this 1.6x more",
                   "Not answered in the product listing" ] }
    // ... 2 more
  ]
}
```

(Values come from synthetic data with deliberately large planted effects.)

For a follow-up, send `"stage": "followup", "asked": ["retur"]`. The response then carries `show_after_s: 10` and
`hide_after_s: 15`, so the client shows the chips 10 s after the pin and hides them 15 s later.

### `POST /v1/feedback`

```bash
curl -s localhost:8000/v1/feedback -H 'content-type: application/json' -d '[
  {"request_id": "8a3edd73bf52", "user_id": 10000050, "item_id": 1000029, "stage": "first",
   "question_id": "retur", "event": "tap", "position": 1}]'
# {"stored": 1}
```

## 9. Production notes

- **Versioning and rollback.** Each run writes a complete new version in one transaction, then switches it on. The API
  serves only the active version and reloads within 10 s. `POST /v1/admin/activate/{version}` rolls back. The last 3
  versions are kept.
- **Causality.** "Answered vs not answered" askers is an observational estimate: hosts choose which questions to answer.
  The pipeline limits bias by measuring only single-question conversations and only questions the listing does not already
  answer, and it reports confidence. The definitive number comes from the online A/B test: chips shown vs not, logged
  through `/v1/feedback`.
- **Privacy.** Phone numbers and emails are masked at ingestion. Segments are coarse and the profile fields are minimal,
  and chat text needs a privacy review before real use.
- **Scale.** The sample run takes about 35 s on a laptop for 90k asks. For full production volume, run steps 1–3 as SQL or
  Spark jobs (they are joins and windowed aggregations) and feed the aggregates to `graph_build.py`. Serving is in-memory
  and stateless, so it scales horizontally.
- **Known limits.** The rule extractor covers 47 canonical questions; `claude-api` raises recall on messy text but has not
  been benchmarked at scale. Product attribute names must be mapped to the taxonomy for real categories. Hosts often answer
  by voice, so chat-based answer detection undercounts answers.
