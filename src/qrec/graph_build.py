"""Step 5: build the question network graph.

Nodes   product, category, question, segment
Edges   product  -[HAS_QUESTION]-> question   how often buyers of this product ask it (share), whether the listing already
                                               answers it, and what an answer does to add-to-cart / order for this product
        category -[HAS_QUESTION]-> question   same, pooled over the category (backoff for products with little data)
        question -[DRIVES]-> outcome          global add-to-cart / order uplift of getting an answer, with confidence
        segment  -[PREFERS]-> question        how much more this segment asks it (ask lift) and how well it converts them
        question -[NEXT]-> question           "buyers who asked A next asked B" (global / category / product scope)

Statistics: every rate is shrunk (empirical Bayes) product -> category -> global -> pooled base rate, so a product with three
asks borrows strength from its category instead of producing a wild estimate. Uplift = P(outcome | answered) - P(outcome | not
answered), computed only on asks the listing did NOT already answer (when the listing answers it, an answer adds nothing).
prob_positive = P(uplift > 0) under a normal approximation.
"""
import math
from collections import Counter, defaultdict

import pandas as pd

from .config import CFG
from .extract import question_catalog
from .profiles import FAMILIES

METRICS = ("atc", "ordered", "returned")


def _phi(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def _arms(df, by):
    """Aggregate answered (a) / unanswered (u) arms: n_a n_u atc_a atc_u ordered_a ordered_u returned_a returned_u"""
    g = df.groupby(by + ["answered"]).agg(n=("ask_id", "size"), atc=("atc", "sum"), ordered=("ordered", "sum"), returned=("returned", "sum"))
    g = g.unstack("answered", fill_value=0)
    g.columns = [f"{m}_{'a' if a == 1 else 'u'}" for m, a in g.columns]
    for c in ("n_a", "n_u", "atc_a", "atc_u", "ordered_a", "ordered_u", "returned_a", "returned_u"):
        if c not in g:
            g[c] = 0
    return g


def _shrink(x, n, prior, k):
    return (x + k * prior) / (n + k)


def _est(row, prior, k):
    """Shrunk arm rates for one cell. prior: dict like {'atc_a':..,'atc_u':..,'ordered_a':..,...} (returned is per order)."""
    out = {}
    for m in ("atc", "ordered"):
        for arm in ("a", "u"):
            out[f"{m}_{arm}"] = _shrink(row.get(f"{m}_{arm}", 0), row.get(f"n_{arm}", 0), prior[f"{m}_{arm}"], k)
    for arm in ("a", "u"):
        out[f"returned_{arm}"] = _shrink(row.get(f"returned_{arm}", 0), row.get(f"ordered_{arm}", 0), prior[f"returned_{arm}"], k)
    out["n_a"], out["n_u"] = row.get("n_a", 0), row.get("n_u", 0)
    return out


def _uplifts(e, k):
    na, nu = e["n_a"] + k, e["n_u"] + k
    res = {}
    for m, name in (("atc", "atc"), ("ordered", "order")):
        a, u = e[f"{m}_a"], e[f"{m}_u"]
        se = math.sqrt(max(a * (1 - a), 1e-9) / na + max(u * (1 - u), 1e-9) / nu)
        res[f"{name}_rate_answered"] = round(a, 5)
        res[f"{name}_rate_unanswered"] = round(u, 5)
        res[f"{name}_uplift"] = round(a - u, 5)
        res[f"{name}_uplift_ci_low"] = round(a - u - 1.96 * se, 5)
        res[f"{name}_uplift_ci_high"] = round(a - u + 1.96 * se, 5)
        res[f"{name}_prob_positive"] = round(_phi((a - u) / se), 4)
    res["return_reduction"] = round(e["returned_u"] - e["returned_a"], 5)
    res["n_answered"], res["n_unanswered"] = int(e["n_a"]), int(e["n_u"])
    return res


def _value(order_up, atc_up):
    return max(CFG.min_value, max(0.0, order_up) + CFG.atc_weight * max(0.0, atc_up))


def build(asks: pd.DataFrame, products: dict, eligible: dict, covered: dict, user_seg: pd.DataFrame):
    qcat = question_catalog()
    A = asks
    O = A[(A.covered == 0) & (A.single_question_conv == 1)]  # outcome statistics: answer can matter + clean attribution
    pooled = {f"{m}_{arm}": (O[m].sum() + 1) / (len(O) + 2) for m in ("atc", "ordered") for arm in ("a", "u")}
    pooled.update({f"returned_{arm}": (O.returned.sum() + 1) / (O.ordered.sum() + 2) for arm in ("a", "u")})

    # ---------------- question -> outcome (global)
    g_arms = _arms(O, ["question_id"])
    g_est = {q: _est(r, pooled, CFG.k_rate_global) for q, r in g_arms.to_dict("index").items()}
    n_q = A.groupby("question_id").size()
    n_qp = A.groupby("question_id").item_id.nunique()
    questions = []
    for q, d in qcat.items():
        e = g_est.get(q) or _est({}, pooled, CFG.k_rate_global)
        u = _uplifts(e, CFG.k_rate_global)
        questions.append(dict(question_id=q, label=d["label"], text=d["text"], n_asks=int(n_q.get(q, 0)), n_products=int(n_qp.get(q, 0)), **u,
                              value=round(_value(u["order_uplift"], u["atc_uplift"]), 5)))
    questions = pd.DataFrame(questions).sort_values("value", ascending=False)

    # ---------------- category -> question
    c_arms = _arms(O, ["category", "question_id"]).to_dict("index")
    c_asks = A.groupby(["category", "question_id"]).size()
    c_est = {}
    cat_rows = []
    cats = sorted({p["category"] for p in products.values()})
    cat_elig = defaultdict(set)
    for pid, el in eligible.items():
        cat_elig[products[pid]["category"]].update(el)
    for c in cats:
        tot = sum(c_asks.get((c, q), 0) for q in cat_elig[c])
        for q in sorted(cat_elig[c]):
            ge = g_est.get(q) or _est({}, pooled, CFG.k_rate_global)
            e = _est(c_arms.get((c, q), {}), ge, CFG.k_rate_category)
            c_est[(c, q)] = e
            u = _uplifts(e, CFG.k_rate_category)
            n = int(c_asks.get((c, q), 0))
            cat_rows.append(dict(category=c, question_id=q, n_asks=n, share=round((n + 1) / (tot + len(cat_elig[c])), 5),
                                 order_uplift=u["order_uplift"], atc_uplift=u["atc_uplift"], order_prob_positive=u["order_prob_positive"]))
    category_question = pd.DataFrame(cat_rows)
    cshare = {(r.category, r.question_id): r.n_asks for r in category_question.itertuples()}

    # ---------------- product -> question
    p_arms = _arms(O, ["item_id", "question_id"]).to_dict("index")
    p_asks = A.groupby(["item_id", "question_id", "channel"]).size()
    pq = []
    for pid, el in eligible.items():
        p = products[pid]
        c = p["category"]
        n_by_q = {q: int(p_asks.get((pid, q, "live"), 0) + p_asks.get((pid, q, "private"), 0)) for q in el}
        N = sum(n_by_q.values())
        prior_den = sum(cshare.get((c, q), 0) + 1 for q in el)
        for q in el:
            prior = (cshare.get((c, q), 0) + 1) / prior_den
            share = (n_by_q[q] + CFG.k_share_product * prior) / (N + CFG.k_share_product)
            e = _est(p_arms.get((pid, q), {}), c_est.get((c, q)) or _est({}, pooled, CFG.k_rate_global), CFG.k_rate_product)
            u = _uplifts(e, CFG.k_rate_product)
            cov = int(q in covered.get(pid, ()))
            val = _value(u["order_uplift"], u["atc_uplift"])
            pq.append(dict(item_id=pid, question_id=q, n_asks=n_by_q[q], n_live=int(p_asks.get((pid, q, "live"), 0)),
                           n_private=int(p_asks.get((pid, q, "private"), 0)), share=round(share, 5), covered_by_listing=cov,
                           order_uplift=u["order_uplift"], atc_uplift=u["atc_uplift"], return_reduction=u["return_reduction"],
                           order_prob_positive=u["order_prob_positive"], n_answered=u["n_answered"], n_unanswered=u["n_unanswered"],
                           value=round(val, 5), importance=round(share * (1 - cov) * val, 6),
                           extra_orders_per_1000_askers=round(1000 * share * (1 - cov) * max(0.0, u["order_uplift"]), 3)))
    product_question = pd.DataFrame(pq)
    product_question["rank"] = product_question.groupby("item_id").importance.rank(ascending=False, method="first").astype(int)

    prod_nodes = []
    for pid, p in products.items():
        sub = product_question[product_question.item_id == pid]
        prod_nodes.append(dict(item_id=pid, name=p["name"], category=p["category"], price=p["price"], n_asks=int(sub.n_asks.sum()),
                               n_eligible_questions=len(sub), n_answered_by_listing=int(sub.covered_by_listing.sum()),
                               question_importance=round(float(sub.importance.sum()), 6),
                               top_question=(sub.sort_values("importance", ascending=False).question_id.iloc[0] if len(sub) else None)))
    product_nodes = pd.DataFrame(prod_nodes).sort_values("question_importance", ascending=False)

    # ---------------- segment -> question
    AS = A.merge(user_seg, on="user_id", how="left")
    AS["segment"] = AS.segment.fillna("profile:unknown")
    p_q = (n_q + 1) / (len(A) + len(qcat))
    seg_tot = AS.groupby("segment").size()
    seg_q = AS.groupby(["segment", "question_id"]).size()
    OS = AS[(AS.covered == 0) & (AS.single_question_conv == 1)]
    s_arms = _arms(OS, ["segment", "question_id"]).to_dict("index")
    seg_rows = []
    for s, N_s in seg_tot.items():
        for q in qcat:
            pq_ = float(p_q.get(q, 1 / (len(A) + len(qcat))))
            n = int(seg_q.get((s, q), 0))
            share = (n + CFG.k_share_segment * pq_) / (N_s + CFG.k_share_segment)
            r = s_arms.get((s, q), {})
            ge = g_est.get(q) or _est({}, pooled, CFG.k_rate_global)
            gu = {m: ge[f"{m}_a"] - ge[f"{m}_u"] for m in ("atc", "ordered")}
            shr = {}
            for m in ("atc", "ordered"):
                na, nu = r.get("n_a", 0), r.get("n_u", 0)
                if na and nu:
                    raw = r[f"{m}_a"] / na - r[f"{m}_u"] / nu
                    neff = 1 / (1 / na + 1 / nu)
                else:
                    raw, neff = 0.0, 0.0
                shr[m] = (neff * raw + CFG.k_rate_segment * gu[m]) / (neff + CFG.k_rate_segment)
            if n == 0 and not r:
                continue
            seg_rows.append(dict(segment=s, question_id=q, n_asks=n, share=round(share, 5), ask_lift=round(share / pq_, 4),
                                 order_uplift=round(shr["ordered"], 5), atc_uplift=round(shr["atc"], 5),
                                 order_uplift_vs_all=round(shr["ordered"] - gu["ordered"], 5),
                                 atc_uplift_vs_all=round(shr["atc"] - gu["atc"], 5),
                                 value=round(_value(shr["ordered"], shr["atc"]), 5)))
    segment_question = pd.DataFrame(seg_rows)
    us = user_seg.groupby("segment").user_id.nunique()
    segment_nodes = pd.DataFrame([dict(segment=s, family=s.split(":")[0], n_users=int(us.get(s, 0)), n_asks=int(n))
                                  for s, n in seg_tot.items()])

    # ---------------- question -> next question
    trans = Counter()
    for (conv, pid), g in A.sort_values("ts").groupby(["conv_key", "item_id"]):
        seq = [q for k, q in enumerate(g.question_id) if k == 0 or q != g.question_id.iloc[k - 1]]
        c = products[pid]["category"]
        for x, y in zip(seq, seq[1:]):
            if x != y:
                for sc in ("global", f"category:{c}", f"product:{pid}"):
                    trans[(sc, x, y)] += 1
    transitions = pd.DataFrame([dict(scope=s, from_q=x, to_q=y, n=n) for (s, x, y), n in trans.items()],
                               columns=["scope", "from_q", "to_q", "n"])

    return dict(question_nodes=questions, product_nodes=product_nodes, segment_nodes=segment_nodes, product_question=product_question,
                category_question=category_question, segment_question=segment_question, transitions=transitions,
                user_segments=user_seg[user_seg.segment.str.split(":").str[0].isin(FAMILIES)])
