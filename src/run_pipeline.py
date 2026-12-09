"""End-to-end run.  python3 src/run_pipeline.py [--llm-sample N]

1 generate 100 dummy products and dummy question sources (live follow-ups + seller private chat) -> SQLite
2 resolve product mentions/links in private chat
3 extract canonical questions (rule backend on everything; optional Claude CLI on a sample, compared with ground truth)
4 build the question graph -> graph_edges + data/graph.json
5 offline hold-out evaluation of the recommender
6 export data/*.js for the wireframe
"""
import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qengine import catalog, db, extract, graph, outcomes, simulate  # noqa: E402
from qengine.evaluate import evaluate, evaluate_value  # noqa: E402
from qengine.export import export_wireframe  # noqa: E402
from qengine.taxonomy import INTENTS  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm-sample", type=int, default=0, help="also run the Claude CLI extractor on N random resolved messages")
    a = ap.parse_args()

    con = db.connect()
    db.reset(con)
    prods = catalog.generate_products()
    db.save_products(con, prods)
    msgs = simulate.simulate(prods)
    simulate.save(con, msgs)
    products = db.load_products(con)
    print(f"products={len(products)} raw_messages={len(msgs)} "
          f"(live={sum(m['source']=='live_followup' for m in msgs)}, private_chat={sum(m['source']=='private_chat' for m in msgs)})")

    ok, dropped = extract.resolve_product_refs(con, products)
    print(f"private chat threads: product resolved={ok}, dropped (no usable mention)={dropped}")

    extract.extract_all(con, products, extract.RuleExtractor())
    print("rule extractor vs ground truth:", extract.extraction_accuracy(con, "rule"))

    if a.llm_sample:
        ids = [r["msg_id"] for r in con.execute("SELECT msg_id FROM raw_messages WHERE product_id IS NOT NULL")]
        sample = set(random.Random(3).sample(ids, a.llm_sample))
        extract.extract_all(con, products, extract.ClaudeCLIExtractor(), msg_ids=sample)
        print("claude (sample) vs ground truth:", extract.extraction_accuracy(con, "claude", sample))
        print("rule   (same sample)           :", extract.extraction_accuracy(con, "rule", sample))

    SCALE = 20   # outcome draws per thread: a stand-in for real volume (the toy chat data is tiny)
    n_cov, n_out = outcomes.simulate_outcomes(con, products, scale=SCALE)
    listing = db.load_listing(con)
    print(f"simulated outcomes (planted effects): {n_out} outcome rows (x{SCALE} volume), listing coverage rows={n_cov}")

    g = graph.build_graph(con, products, "rule", listing=listing)
    n_edges = graph.save_edges(con, g)
    nn, nl = graph.export_node_link(g, products, INTENTS, ROOT / "data" / "graph.json")
    print(f"graph: {n_edges} stored edges; graph.json nodes={nn} links={nl}")

    print("\nhold-out evaluation (hit@3, higher is better):")
    for k, v in evaluate(con, products, "rule").items():
        print(f"  {k:34s} {v['hit_at_k']:.3f}  (n={v['n']})")

    print("\nvalue-aware ranking vs popularity (expected money per 1,000 viewers, TRUE planted effects; simulation only):")
    ev = evaluate_value(products, g, listing)
    for k_, v in ev.items():
        print(f"  {k_:34s} {v}")
    print("\nwhen does value ranking pay off? share of the best possible value captured (simulation only):")
    for world in ("aligned", "independent"):
        outcomes.use_world(world)
        for sc in (5, 20, 60):
            outcomes.simulate_outcomes(con, products, scale=sc)
            gs = graph.build_graph(con, products, "rule", listing=listing)
            r_ = evaluate_value(products, gs, listing)["pct_of_best_possible"]
            print(f"  world={world:11s} volume x{sc:<3d} popularity {r_['popularity']:5.1f}% | hide-answered {r_['popularity_hide_answered']:5.1f}% | value {r_['value']:5.1f}%")
    outcomes.use_world("aligned")
    outcomes.simulate_outcomes(con, products, scale=SCALE)   # restore the default volume for the export
    export_wireframe(products, g, ROOT / "design" / "wireframe" / "data.js", listing=listing)
    print("\nwrote design/wireframe/data.js")


if __name__ == "__main__":
    main()
