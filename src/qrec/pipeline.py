"""Batch pipeline: sources -> clean -> extract -> attribute -> segments -> graph -> evaluate -> publish.

  python -m qrec.pipeline --source sample                         # synthetic data (default)
  python -m qrec.pipeline --source csv --input-dir exports/        # one <dataset>.csv / .parquet per contract
  python -m qrec.pipeline --source sample --write-sample exports/  # also dump the sample as CSVs (shows the input format)

Writes the graph as a new active version into the database (QREC_DB_PATH, default data/qrec.db) and a run report
(data-quality counts, extraction coverage, attribution stats, evaluation) to data/qrec_report.json.
Exit code 2 if a quality gate fails (the new version is then NOT activated).
"""
import argparse
import dataclasses
import json
import sys
import time
from pathlib import Path

from . import store
from .attribution import attribute
from .clean import clean_all
from .config import CFG, ROOT
from .evaluate import holdout, truth_recovery
from .extract import eligible_map, extract_questions, listing_coverage
from .graph_build import build
from .profiles import user_segments
from .sources import CsvSource, SampleSource, write_csv

GATES = {"min_asks": 1000, "min_products_with_asks": 10, "min_first_question_hit3": 0.25}


def run(source, source_name, db_path=None, extractor="rule", do_eval=True, write_sample=None, report_path=None, log=print):
    t0 = time.time()
    data = source.load()
    if write_sample:
        write_csv(data, write_sample)
        log(f"sample inputs written to {write_sample}")
    log("loaded: " + ", ".join(f"{k}={len(v):,}" for k, v in data.items()))
    c, report = clean_all(data)
    log(f"clean: {len(c['messages']):,} buyer messages linked to a product (live {report['live_clean']:,}, private {report['private_clean']:,})")
    asks, unmapped = extract_questions(c["messages"], c["products"], extractor)
    report["extract_messages_with_question"] = int(asks.msg_id.nunique())
    report["extract_question_rate"] = round(asks.msg_id.nunique() / max(1, len(c["messages"])), 4)
    report["extract_unmapped_questions"] = int(len(unmapped))
    log(f"extract ({extractor}): {len(asks):,} question mentions from {asks.msg_id.nunique():,} messages; {len(unmapped):,} unmapped for review")
    covered, eligible = listing_coverage(c["products"]), eligible_map(c["products"])
    A = attribute(asks, c["atc"], c["orders"], c["products"], covered, report)
    log(f"attribute: {len(A):,} asks; answered {report['asks_answered_rate']:.0%}, ATC {report['asks_atc_rate']:.0%}, "
        f"order {report['asks_order_rate']:.0%}; usable for uplift {report['asks_usable_for_outcomes']:.0%}")
    us = user_segments(c["profiles"])
    G = build(A, c["products"], eligible, covered, us)
    report["graph"] = {k: int(len(v)) for k, v in G.items()}
    log("graph: " + ", ".join(f"{k}={v:,}" for k, v in report["graph"].items()))

    if do_eval:
        report["eval_holdout"] = holdout(A, c["products"], eligible, covered, us)
        log(f"eval hold-out hit@3: {report['eval_holdout']}")
        if source_name == "sample":
            report["eval_truth_recovery"] = truth_recovery(G, c["products"], us)
            log(f"eval truth recovery (sample only): {json.dumps(report['eval_truth_recovery'])}")

    gates = {"asks": len(A) >= GATES["min_asks"],
             "products_with_asks": int((G["product_nodes"].n_asks > 0).sum()) >= GATES["min_products_with_asks"]}
    if do_eval:
        gates["first_question_hit3"] = report["eval_holdout"]["first_question"]["engine"] >= GATES["min_first_question_hit3"]
    report["quality_gates"] = gates
    report["runtime_s"] = round(time.time() - t0, 1)
    rp = Path(report_path or ROOT / "data" / "qrec_report.json")
    rp.parent.mkdir(parents=True, exist_ok=True)
    unmapped.head(500).to_csv(rp.with_name("qrec_unmapped_questions.csv"), index=False)
    if not all(gates.values()):
        rp.write_text(json.dumps(report, indent=1, default=str))
        log(f"QUALITY GATE FAILED {gates}: version not published")
        return None, report
    con = store.connect(db_path)
    version = store.publish(con, G, source_name, report, dataclasses.asdict(CFG))
    report["version"] = version
    rp.write_text(json.dumps(report, indent=1, default=str))
    log(f"published graph version {version} -> {db_path or CFG.db_path}  ({report['runtime_s']}s); report -> {rp}")
    return version, report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=["sample", "csv"], default="sample")
    ap.add_argument("--input-dir", help="folder with <dataset>.csv/.parquet (for --source csv)")
    ap.add_argument("--db", default=None, help="SQLite path (default QREC_DB_PATH or data/qrec.db)")
    ap.add_argument("--extractor", choices=["rule", "claude-api"], default="rule")
    ap.add_argument("--no-eval", action="store_true")
    ap.add_argument("--write-sample", help="also write the loaded inputs as CSVs to this folder")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args(argv)
    src = SampleSource(seed=a.seed) if a.source == "sample" else CsvSource(a.input_dir)
    version, _ = run(src, a.source, a.db, a.extractor, not a.no_eval, a.write_sample)
    return 0 if version else 2


if __name__ == "__main__":
    sys.exit(main())
