"""Chip recommendation engine on top of the question graph.

Stage 1  first_tanya : viewer opens "Tanya" for a product -> chips shown immediately.
         score(q) = (c_product(q) + a * prior_category(q)) / (N_product + a)      [only intents the product has an attribute for]
Stage 2  followup    : chips shown FOLLOWUP_DELAY_S seconds after the host pinned the product (viewer listens to the host first)
                       and hidden again FOLLOWUP_TTL_S seconds later (viewer may move on to other products).
         score(q) = lam * P(q | asked so far)  +  (1-lam) * popularity_followup(q)   with backoff product -> category -> global
Both stages: never recommend an intent the product has no attribute for, never repeat an already asked question,
and optionally replace the last slot by an exploration pick (ranks k..k+2) so new questions can surface.

Ranking modes (rank=...):
  "popularity" : relevance only (how likely viewers are to ask it)
  "gap"        : relevance x listing gap (ablation: only hide what the listing already answers)
  "value"      : relevance x listing gap x value of an answer
                 gap   = 0 if the product listing already answers the question (the answer adds nothing), 1 if not
                 value = estimated order uplift x price x MARGIN  +  estimated return reduction x P(order) x price x RETURN_COST
                 uplift / return reduction are learned in the graph from "answered vs unanswered askers" (quasi-random), shrunk
                 product -> category -> global so thin data backs off to category or global estimates.
"""
import random

from .economics import ASK_RATE, MARGIN, RETURN_COST
from .taxonomy import INTENTS, eligible_intents

FOLLOWUP_DELAY_S = 10
FOLLOWUP_TTL_S = 15  # follow-up chips stay visible this long, then fade so viewers can look at other products


class Engine:
    def __init__(self, products, graph, w_live=1.0, w_pc=1.0, alpha=15.0, beta=8.0, gamma=10.0, lam=0.65, listing=None, rank="value"):
        self.products, self.g = products, graph
        self.listing, self.rank, self._vc = listing or {}, rank, {}
        self.w_live, self.w_pc, self.alpha, self.beta, self.gamma, self.lam = w_live, w_pc, alpha, beta, gamma, lam

    # ---------- helpers
    def _c(self, scope, q, live_w=None, pc_w=None):
        d = self.g.ask.get(scope, {}).get(q, {})
        return (self.w_live if live_w is None else live_w) * d.get("live", 0) + (self.w_pc if pc_w is None else pc_w) * d.get("pc", 0)

    def _smoothed(self, p, elig, live_w=None, pc_w=None):
        cat = ("c", p["category"])
        cc = {q: self._c(cat, q, live_w, pc_w) for q in elig}
        tot_c = sum(cc.values())
        prior = {q: (cc[q] + 1) / (tot_c + len(elig)) for q in elig}
        cp = {q: self._c(("p", p["item_id"]), q, live_w, pc_w) for q in elig}
        n = sum(cp.values())
        return {q: (cp[q] + self.alpha * prior[q]) / (n + self.alpha) for q in elig}, cp

    # ---------- value of an answer
    def _gap(self, pid, q):
        a = self.listing.get(pid, {}).get(q)
        return 0.5 if a is None else float(1 - a)      # unknown coverage -> neutral

    @staticmethod
    def _est(d, prior, k):
        """smoothed (P(order|answered), P(order|unanswered), P(return|order,answered), P(return|order,unanswered))"""
        na, nu, oa, ou, ra, ru = (d.get(x, 0) for x in ("na", "nu", "oa", "ou", "ra", "ru"))
        return ((oa + k * prior[0]) / (na + k), (ou + k * prior[1]) / (nu + k), (ra + k * prior[2]) / (oa + k), (ru + k * prior[3]) / (ou + k))

    def _value(self, p, q):
        key = (p["item_id"], q)
        if key not in self._vc:
            o = self.g.out
            ge = self._est(o.get(("g",), {}).get(q, {}), (.06, .06, .06, .06), 20)                 # global, weak prior
            ce = self._est(o.get(("c", p["category"]), {}).get(q, {}), ge, 60)                      # category backs off to global
            pe = self._est(o.get(("p", p["item_id"]), {}).get(q, {}), ce, 40)                       # product backs off to category
            upl, rr, price = pe[0] - pe[1], pe[3] - pe[2], p["price"]
            self._vc[key] = dict(upl=upl, rr=rr, V=max(0.0, upl) * price * MARGIN + max(0.0, rr) * pe[0] * price * RETURN_COST)
        return self._vc[key]

    def _item(self, p, q, score, evidence=None, explore=False, pop=0.0):
        d, info, gap = INTENTS[q], self._value(p, q), self._gap(p["item_id"], q)
        return dict(id=q, label=d["label"], q=d["q"], score=round(score, 4), explore=explore, ans=d["ans"](p),
                    evidence=evidence or {}, source="product" if (evidence or {}).get("n", 0) > 0 else "category",
                    pop=round(pop, 4), gap=gap, upl=round(info["upl"] * 100, 2),
                    val=round(1000 * ASK_RATE * pop * gap * info["V"], 1))   # expected money per 1,000 viewers if this chip is shown

    def _pick(self, ranked, k, explore, rng):
        """ranked: list of (q, score). Keep top k-1 and fill the last slot by exploration from the next 3 (score-weighted)."""
        if not explore or len(ranked) <= k:
            return [(q, s, False) for q, s in ranked[:k]]
        head = [(q, s, False) for q, s in ranked[:k - 1]]
        pool = [(q, s + 1e-12) for q, s in ranked[k - 1:k + 2]]
        x, tot = rng.random() * sum(s for _, s in pool), 0
        for q, s in pool:
            tot += s
            if x <= tot:
                return head + [(q, s, q != ranked[k - 1][0])]
        return head + [(pool[0][0], pool[0][1], False)]

    # ---------- stage 1
    def first_tanya(self, pid, k=3, explore=False, seed=None, exclude=(), rank=None):
        p = self.products[pid]
        elig = [q for q in eligible_intents(p) if q not in exclude]
        sm, cp = self._smoothed(p, elig)
        mode = rank or self.rank
        scored = ({q: sm[q] * self._gap(pid, q) * self._value(p, q)["V"] for q in elig} if mode == "value"
                  else {q: sm[q] * self._gap(pid, q) for q in elig} if mode == "gap" else sm)
        ranked = sorted(scored.items(), key=lambda kv: (-kv[1], -sm[kv[0]]))
        rng = random.Random(seed)
        items = [self._item(p, q, s, dict(n=cp[q]), ex, pop=sm[q]) for q, s, ex in self._pick(ranked, k, explore, rng)]
        return dict(stage="first_tanya", show_after_s=0, items=items)

    # ---------- stage 2
    def _trans_row(self, p, a, E):
        def row(scope, backoff, strength):
            d = self.g.trans.get(scope, {}).get(a, {})
            tot = sum(d.get(q, 0) for q in E)
            return {q: (d.get(q, 0) + strength * backoff[q]) / (tot + strength) for q in E}
        flat = {q: 1 / len(E) for q in E}
        glob = row(("g",), flat, 0.1 * len(E))
        cat = row(("c", p["category"]), glob, self.gamma)
        return row(("p", p["item_id"]), cat, self.beta)

    def followup(self, pid, asked=(), k=3, explore=False, seed=None, pin_ts=None, delay=FOLLOWUP_DELAY_S, rank=None):
        p = self.products[pid]
        asked = list(asked)
        E = [q for q in eligible_intents(p) if q not in asked]
        if not E:
            return dict(stage="followup", show_after_s=delay, show_at=None, hide_after_s=FOLLOWUP_TTL_S, items=[])
        pop, cp = self._smoothed(p, E, live_w=1.0, pc_w=0.5)
        z = sum(pop.values())
        pop = {q: v / z for q, v in pop.items()}
        score = dict(pop)
        if asked:
            T = {q: 0.0 for q in E}
            wts = [0.5 ** (len(asked) - 1 - i) for i in range(len(asked))]  # most recent question counts most
            for a, w in zip(asked, wts):
                row = self._trans_row(p, a, E)
                for q in E:
                    T[q] += w * row[q] / sum(wts)
            score = {q: self.lam * T[q] + (1 - self.lam) * pop[q] for q in E}
        mode = rank or self.rank
        if mode == "value":
            score = {q: score[q] * self._gap(pid, q) * self._value(p, q)["V"] for q in E}
        elif mode == "gap":
            score = {q: score[q] * self._gap(pid, q) for q in E}
        ranked = sorted(score.items(), key=lambda kv: (-kv[1], -pop[kv[0]]))
        rng = random.Random(seed)
        items = [self._item(p, q, s, dict(n=cp[q]), ex, pop=pop[q]) for q, s, ex in self._pick(ranked, k, explore, rng)]
        return dict(stage="followup", show_after_s=delay, show_at=(pin_ts + delay) if pin_ts is not None else None,
                    hide_after_s=FOLLOWUP_TTL_S, hide_at=(pin_ts + delay + FOLLOWUP_TTL_S) if pin_ts is not None else None, items=items)
