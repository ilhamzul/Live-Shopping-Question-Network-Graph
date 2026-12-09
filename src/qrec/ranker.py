"""Step 7: serve recommendations from the stored graph (in memory, read from the active version).

score(q) = relevance(q | product, stage, asked, viewer segments) x value(q | product, viewer segments)

relevance
  first question : share of buyers of THIS product who ask q (shrunk to the category when the product has little data)
  follow-up      : lambda * P(q | questions already asked) + (1-lambda) * share     (next-question edges, product -> category -> global)
  x segment fit  : geometric mean of the viewer's segment ask-lifts for q ("new buyers ask COD 1.5x more")
value
  order uplift + atc_weight x add-to-cart uplift of an answer for this product, adjusted by the viewer's segments
  (floored at min_value so a very relevant but unmeasured question can still appear)
rules
  never a question the product cannot get (taxonomy eligibility, already in the graph), never one the listing already
  answers (mode=impact/gap), never one already asked or already seen by this viewer.
modes: impact (default) | gap (relevance only, still hides listing-answered) | popularity (relevance only, nothing hidden)
"""
import math
import threading
import time
import uuid
from collections import defaultdict

from . import store
from .config import CFG
from .profiles import RANKING_FAMILIES, segments_of

MODES = ("impact", "gap", "popularity")


class NotFound(KeyError):
    pass


class Ranker:
    def __init__(self, con, version=None):
        self.con = con
        self.version = version or store.active_version(con)
        if not self.version:
            raise RuntimeError("no active graph version: run `python -m qrec.pipeline` first")
        r = lambda n: store.read(con, n, self.version)
        self.questions = {x["question_id"]: x for x in r("question_nodes").to_dict("records")}
        self.products = {x["item_id"]: x for x in r("product_nodes").to_dict("records")}
        self.pq = defaultdict(dict)
        for x in r("product_question").to_dict("records"):
            self.pq[x["item_id"]][x["question_id"]] = x
        self.cq = defaultdict(dict)
        for x in r("category_question").to_dict("records"):
            self.cq[x["category"]][x["question_id"]] = x
        self.sq = defaultdict(dict)
        for x in r("segment_question").to_dict("records"):
            self.sq[x["segment"]][x["question_id"]] = x
        self.segments = {x["segment"]: x for x in r("segment_nodes").to_dict("records")}
        self.trans = defaultdict(lambda: defaultdict(dict))
        for x in r("transitions").to_dict("records"):
            self.trans[x["scope"]][x["from_q"]][x["to_q"]] = x["n"]
        us = r("user_segments")
        self.user_seg = us.groupby("user_id").segment.apply(list).to_dict()
        self.info = store.model_info(con, self.version)

    # ------------------------------------------------------------------ helpers
    def viewer_segments(self, user_id=None, profile=None):
        if profile:
            segs, how = segments_of(profile), "profile"
        elif user_id is not None and user_id in self.user_seg:
            segs, how = self.user_seg[user_id], "user_id"
        else:
            return [], "none"
        return [s for s in segs if s.split(":")[0] in RANKING_FAMILIES and not s.endswith(":unknown")], how

    def _next_prob(self, item_id, asked, cands):
        cat = self.products[item_id]["category"]

        def row(scope, a, backoff, k):
            d = self.trans.get(scope, {}).get(a, {})
            tot = sum(d.get(q, 0) for q in cands)
            return {q: (d.get(q, 0) + k * backoff[q]) / (tot + k) for q in cands}
        flat = {q: 1 / len(cands) for q in cands}
        T = {q: 0.0 for q in cands}
        w = [0.5 ** (len(asked) - 1 - i) for i in range(len(asked))]      # most recent question weighs most
        for a, wi in zip(asked, w):
            g = row("global", a, flat, 0.1 * len(cands))
            c = row(f"category:{cat}", a, g, CFG.k_next_category)
            p = row(f"product:{item_id}", a, c, CFG.k_next_product)
            for q in cands:
                T[q] += wi * p[q] / sum(w)
        return T

    # ------------------------------------------------------------------ main entry
    def recommend(self, item_id, stage="first", user_id=None, profile=None, asked=(), exclude=(), k=3, mode="impact"):
        if item_id not in self.pq:
            raise NotFound(f"item {item_id} is not in the graph")
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        asked, exclude = list(dict.fromkeys(asked)), set(exclude)
        rows = self.pq[item_id]
        cands = [q for q in rows if q not in asked and q not in exclude and (mode == "popularity" or not rows[q]["covered_by_listing"])]
        segs, seg_source = self.viewer_segments(user_id, profile)
        rid = uuid.uuid4().hex[:12]
        base = dict(request_id=rid, model_version=self.version, item_id=item_id, stage=stage, mode=mode, viewer_segments=segs,
                    segment_source=seg_source)
        if stage == "followup":
            base.update(show_after_s=CFG.followup_delay_s, hide_after_s=CFG.followup_ttl_s)
        else:
            base.update(show_after_s=0, hide_after_s=None)
        if not cands:
            return dict(base, items=[], note="no eligible question left for this product")

        z = sum(rows[q]["share"] for q in cands)
        rel = {q: rows[q]["share"] / z for q in cands}
        if stage == "followup" and asked:
            known = [a for a in asked if a in self.questions]
            if known:
                T = self._next_prob(item_id, known, cands)
                rel = {q: CFG.followup_lambda * T[q] + (1 - CFG.followup_lambda) * rel[q] for q in cands}
        out = []
        for q in cands:
            r = rows[q]
            lifts = [self.sq[s][q]["ask_lift"] for s in segs if q in self.sq.get(s, {})]
            seg_fit = math.exp(sum(map(math.log, lifts)) / len(lifts)) if lifts else 1.0
            d_order = sum(self.sq[s][q]["order_uplift_vs_all"] for s in segs if q in self.sq.get(s, {})) / max(1, len(segs))
            d_atc = sum(self.sq[s][q]["atc_uplift_vs_all"] for s in segs if q in self.sq.get(s, {})) / max(1, len(segs))
            o_up, a_up = r["order_uplift"] + d_order, r["atc_uplift"] + d_atc
            value = max(CFG.min_value, max(0.0, o_up) + CFG.atc_weight * max(0.0, a_up))
            relevance = rel[q] * seg_fit
            score = relevance * value if mode == "impact" else relevance
            out.append((score, q, dict(relevance=relevance, seg_fit=seg_fit, o_up=o_up, a_up=a_up, value=value)))
        out.sort(key=lambda x: (-x[0], x[1]))
        items = []
        for pos, (score, q, m) in enumerate(out[:k], 1):
            r, qn = rows[q], self.questions[q]
            scope = "product" if r["n_asks"] >= CFG.min_evidence_product else "category"
            items.append(dict(
                position=pos, question_id=q, text=qn["text"], label=qn["label"], score=round(score, 6),
                ask_share=round(r["share"], 4), segment_fit=round(m["seg_fit"], 3),
                expected_order_uplift=round(m["o_up"], 4), expected_atc_uplift=round(m["a_up"], 4),
                confidence=round(r["order_prob_positive"], 3), answered_by_listing=bool(r["covered_by_listing"]),
                evidence=dict(asks_on_product=int(r["n_asks"]), answered_askers=int(r["n_answered"]), unanswered_askers=int(r["n_unanswered"]),
                              estimate_level=scope),
                reasons=self._reasons(q, r, m, segs, scope, stage, asked)))
        return dict(base, items=items)

    def _reasons(self, q, r, m, segs, scope, stage, asked):
        why = []
        if stage == "followup" and asked:
            why.append(f"Often asked after “{self.questions[asked[-1]]['text']}”" if asked[-1] in self.questions else "Follows the last question")
        why.append(f"{r['share'] * 100:.0f}% of questions about this product" if scope == "product"
                   else f"Common for this category ({r['share'] * 100:.0f}% share, product has little data)")
        if m["o_up"] > 0:
            why.append(f"An answer lifts orders by {m['o_up'] * 100:+.1f} pts and add-to-cart by {m['a_up'] * 100:+.1f} pts "
                       f"(P>0: {r['order_prob_positive'] * 100:.0f}%)")
        for s in segs:
            x = self.sq.get(s, {}).get(q)
            if x and x["ask_lift"] >= 1.2:
                why.append(f"{s.split(':')[1].capitalize()} buyers ({s.split(':')[0]}) ask this {x['ask_lift']:.1f}x more")
        if not r["covered_by_listing"]:
            why.append("Not answered in the product listing")
        return why

    # ------------------------------------------------------------------ graph queries
    def product_questions(self, item_id, limit=10):
        if item_id not in self.pq:
            raise NotFound(item_id)
        rows = sorted(self.pq[item_id].values(), key=lambda r: -r["importance"])[:limit]
        return [dict(question_id=r["question_id"], text=self.questions[r["question_id"]]["text"], **{k: r[k] for k in (
            "rank", "importance", "share", "n_asks", "n_live", "n_private", "covered_by_listing", "order_uplift", "atc_uplift",
            "return_reduction", "order_prob_positive", "extra_orders_per_1000_askers")}) for r in rows]


_lock = threading.Lock()
_cache = {"ranker": None, "checked": 0.0}


def get_ranker(con, max_age_s=10):
    """Process-wide ranker; reloads automatically when a new graph version is activated."""
    with _lock:
        now = time.time()
        rk = _cache["ranker"]
        if rk is None or (now - _cache["checked"] > max_age_s and store.active_version(con) != rk.version):
            _cache["ranker"] = Ranker(con)
        _cache["checked"] = now
        return _cache["ranker"]


def reset_cache():
    with _lock:
        _cache["ranker"], _cache["checked"] = None, 0.0
