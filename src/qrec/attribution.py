"""Step 4: what happened after each question? Label every ask with the buyer's next add-to-cart and order of THAT item.

  atc      = 1 if the same user added the same item to cart within CFG.atc_window_s after asking
  ordered  = 1 if the same user ordered the same item within CFG.order_window_s (cancelled orders excluded)
  returned = 1 if that order was returned
Each conversation counts a question once (its first occurrence), so a buyer repeating a question does not double count.
Outcome statistics (uplift) use only single-question conversations; all asks still feed popularity and next-question links.

Causal note: "answered vs not answered" askers are compared to estimate what an answer is worth. Askers who get an answer
are not perfectly random (hosts pick questions), so these are observational estimates; the online A/B test (chips shown vs
not, logged through /v1/feedback) is the definitive measurement and can replace them.
"""
import pandas as pd

from .config import CFG


def _next_event(asks, events, window, name):
    ev = events[["user_id", "item_id", "ts"]].rename(columns={"ts": name + "_ts"}).sort_values(name + "_ts")
    a = asks[["ask_id", "user_id", "item_id", "ts"]].sort_values("ts")
    m = pd.merge_asof(a, ev, left_on="ts", right_on=name + "_ts", by=["user_id", "item_id"], direction="forward", allow_exact_matches=True)
    hit = (m[name + "_ts"] - m.ts) <= window
    return m.assign(**{name: hit.astype(int)}).set_index("ask_id")[[name, name + "_ts"]]


def attribute(asks: pd.DataFrame, atc: pd.DataFrame, orders: pd.DataFrame, products: dict, covered: dict, report: dict):
    a = asks.sort_values("ts").drop_duplicates(["conv_key", "question_id"]).copy()
    report["asks_dedup_repeated_in_conversation"] = int(len(asks) - len(a))
    a["ask_id"] = range(1, len(a) + 1)
    a["category"] = a.item_id.map(lambda i: products[i]["category"])
    a["price"] = a.item_id.map(lambda i: products[i]["price"])
    a["covered"] = [int(q in covered.get(i, ())) for i, q in zip(a.item_id, a.question_id)]
    a = a.join(_next_event(a, atc, CFG.atc_window_s, "atc"), on="ask_id")
    a = a.join(_next_event(a, orders, CFG.order_window_s, "ordered"), on="ask_id")
    ret = orders.groupby(["user_id", "item_id", "ts"]).returned.max()
    a["returned"] = [int(ret.get((u, i, t), 0)) if o else 0 for u, i, t, o in zip(a.user_id, a.item_id, a.ordered_ts, a.ordered)]
    a = a.drop(columns=["atc_ts", "ordered_ts"])
    # Outcome statistics use only conversations with ONE distinct question: in multi-question conversations the reply to one
    # question also looks like an answer to the other, and the order caused by one answer gets credited to both (inflates uplift).
    a["single_question_conv"] = (a.groupby("conv_key").question_id.transform("nunique") == 1).astype(int)
    report["asks_usable_for_outcomes"] = round(float(((a.single_question_conv == 1) & (a.covered == 0)).mean()), 4)
    report["asks"] = int(len(a))
    report["asks_answered_rate"] = round(float(a.answered.mean()), 4)
    report["asks_atc_rate"] = round(float(a.atc.mean()), 4)
    report["asks_order_rate"] = round(float(a.ordered.mean()), 4)
    report["asks_already_answered_by_listing"] = round(float(a.covered.mean()), 4)
    return a.reset_index(drop=True)
