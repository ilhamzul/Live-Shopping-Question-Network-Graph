# What makes this worth building: value logic from data → graph → live

Status: draft 2026-12-09. Everything here is a proposal. Numbers in the demo engine come from dummy data; no real-world result is claimed.

## 0. The problem with "popular questions"

The current engine ranks questions by how often they are asked (smoothed by product → category). On the 100 dummy products this gives sensible results for many products, but for others the top 3 is generic:

| Product | Top-3 chips today |
|---|---|
| Tumbler | Dingin tahan berapa jam? · Muat berapa ml? · Bahannya apa? |
| Ransel laptop | Kapasitas berapa liter? · Muat laptop berapa inci? · Bisa COD? |
| Kacamata hitam | Bisa COD? · Ongkirnya berapa? · Ada voucher? |
| Matras yoga | Bahannya apa? · Bisa COD? · Ongkirnya berapa? |

"Bisa COD?", "ongkir?", "voucher?" are asked everywhere. They are cheap to answer from the shop page and rarely change a buying decision. A manager will ask "so what?" The fix is to rank by **value**, not volume.

## 1. What managers pay for (the four value streams)

| Stream | Why it matters | How we'd measure |
|---|---|---|
| 1. Live conversion / basket | more viewers decide inside the live | order rate per viewer, GMV per viewer (A/B) |
| 2. Fewer returns and cancellations | cost, seller trust, buyer trust | return rate by reason code (esp. "size/fit", "not as described") |
| 3. Better listings and less CS load | the same questions asked in chat, PDP Q&A, CS | share of questions already answerable from the listing; CS contacts per order |
| 4. A reusable data asset | question graph also feeds PDP Q&A, search suggestions, chatbot, seller tools | reuse in ≥2 other surfaces |

Streams 2–4 are what turn "a nice chip" into a platform investment, and they don't depend on the live conversion lift being large.

## 2. Data collection: tie every question to money

1. **Question event** (one schema for all sources): viewer, session, product, canonical question, source (chip, typed live, seller private chat, PDP Q&A, CS, review), time, language.
2. **Outcome join**: per viewer × product × session: add-to-cart, order, cancel, return, and the **return reason code**. This is the single most valuable join: it lets us say which questions precede good vs bad outcomes.
3. **Exposure log**: chip impression, tap, dismiss (timeout / user / asked), already designed in the wireframe.
4. **Listing coverage**: for each (product, question), is the answer already in the listing (attribute, description, images)? Compute once per product; refresh when the seller edits.
5. **Host speech** (speech-to-text on the live): which attributes the host has already said and when.
6. **Cold-start sources**: seller private chat, PDP Q&A, reviews, CS tickets, so new products have a question bank before their first live.

Privacy: chat text is personal data; run extraction on masked text, keep only canonical question ids and aggregates in the graph.

## 3. The graph: add outcomes, gaps and similarity

Keep: product/category → question counts, question → next-question transitions.

Add:
- **question → outcome edges**: uplift on order, on return avoided (estimated from the A/B and a small always-on holdout, not from raw correlation, because askers are already high-intent).
- **question → return-reason edges**: e.g. fit/size questions ↔ "size mismatch" returns.
- **information gap score** per (product, question) = ask rate × (1 − answerable from listing) × outcome sensitivity. High score = buyers keep asking and the listing doesn't say.
- **product ↔ product similarity** (co-asked questions, category, attributes) so a new product inherits a sensible question list.
- **time decay and segments** (new vs repeat buyer, price tier) on edge weights.
- **review loop** for free-text questions that map to no canonical question (`candidate_intents`), with embeddings to cluster them.

## 4. Live recommendation: from "popular" to "valuable"

```
score(q | viewer, product, moment) =
      P(tap)                                   # relevance, personalised
    × [ ΔP(order) × margin                     # conversion value
      + ΔP(return avoided) × return_cost ]     # return value
    × (1 − already_answered)                   # not in the listing, not just said by the host, not already in this viewer's chat
    − disruption_cost                          # exposure fatigue, host load
```
Practical logic, in the order I'd add it:

1. **Suppress what is already answered**: by the listing (information gain), by the host's last 30 s of speech, and by what this viewer already saw in chat (already built per viewer).
2. **Penalise generic shop-level questions** unless the shop really doesn't answer them; show a product-specific question first.
3. **Outcome-aware ranking**: use measured uplift and return-avoidance per question (start with category-level estimates, move to product-level as data grows).
4. **Personalisation with little data**: viewer segment and history (if they previously bought size M in this category, skip "size chart"; first-time buyers get trust questions like return policy).
5. **Exploration via a bandit** (Thompson sampling with guardrails) instead of a random slot, so the system learns which question actually helps.
6. **Timing**: wait for the host to start explaining (already +10 s), skip viewers who already added to cart, avoid flash-sale peaks, cap exposures per session (widget already closes after one question).
7. **Cold start**: product-similarity backoff, then category prior (already built).

## 5. Seller and host value (without cluttering the host app)

- **Post-live report** per seller: top unanswered questions per product, and "your listing doesn't say X" with a one-tap suggestion. This improves conversion on the listing outside live, which is why managers outside the live team should care.
- **Host coaching** after the live, not during: "the 3 questions that came up most for products you showed".
- The host app stays free of question widgets, as decided; the signal reaches hosts through chat and the post-live report.

## 6. Where else the graph pays off

PDP Q&A suggestions, search query suggestions, chatbot first answers, CS deflection, seller listing quality score, ad creative ("buyers ask about battery life" in the copy).

## 7. What to build first (and what would stop us)

| Phase | Build | Proves | Risk |
|---|---|---|---|
| 1 (no user-facing change) | question events + outcome join + information-gap and return-reason report | how much demand is unanswered; links questions to returns | needs access to chat and return reasons |
| 2 | value-aware ranker + live A/B (arms: current Tanya / chips / chips + value ranking) | conversion and return effect; value ranking beats popularity | host load, overload |
| 3 | bandit, personalisation, host-speech suppression, seller report, reuse in PDP | compounding value, reuse | engineering effort |

Stop / rethink if: unanswered-in-listing share is small (little headroom), questions show no relation to returns or conversion after matching, or chips raise chat volume without raising orders.

## 8. What the demo now shows (simulation only)

The engine has three ranking modes (switch in the page: "Ranking"): **popularity**, **hide what the listing already answers** (default), and **value** (order uplift and return reduction learned from "answered vs unanswered askers"). Outcomes are simulated with planted effects; nothing here is a real-world result.

Share of the best possible value captured (value = expected money per 1,000 viewers from the 3 chips shown; "best possible" knows the planted truth):

| Simulated world | Popularity | Hide answered | Value |
|---|---|---|---|
| Helpful questions are also the most asked ("aligned") | 73% | **99%** | 89–91% |
| Helpful questions are unrelated to popularity ("independent") | 67% | 87% | **88–95%** |

(Value varies from run to run because the uplift estimate is noisy; the ranges are over outcome volumes x5, x20, x60.)

What this says:
1. **Hiding what the listing already answers is the big, cheap win**: +26 points (aligned) and +20 points (independent) over popularity, and it needs no outcome data, only listing coverage per question.
2. **The value model helps on top only if what helps is not what is popular**, and it needs lots of data: with the toy volume its estimates barely track the truth (rank correlation 0.4–0.6), and in the aligned world it does worse than the simple filter because estimation noise reshuffles near-equal questions.
3. **So the order to build is**: listing-coverage + gap filter first; measure in real data whether question popularity and question uplift line up; add the value model only if they do not, and only for products/categories with enough volume (it falls back from product to category to global estimates).

Why the simulation favours the gap filter: I planted 85% of shop-level questions (COD, ongkir, voucher...) as already answered by the listing and made them very popular. Whether real listings behave that way is exactly what the Phase 1 report measures. Treat these numbers as a demonstration of mechanics and of the logic's sensitivity, not as an estimate of impact.

Assumptions (all in `src/qengine/economics.py`, replace with finance's numbers): contribution margin 8% of price, return cost 20% of price, 5% of viewers ask something.
