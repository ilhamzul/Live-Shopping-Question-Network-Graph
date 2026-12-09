"""End-to-end and unit tests for the production engine (qrec).  Run: pytest -q"""
import os
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from qrec import store  # noqa: E402
from qrec.attribution import attribute  # noqa: E402
from qrec.clean import normalise  # noqa: E402
from qrec.contracts import ContractError, validate  # noqa: E402
from qrec.pipeline import run  # noqa: E402
from qrec.sources import SampleSource  # noqa: E402


# ------------------------------------------------------------------------------------------------ fixtures
@pytest.fixture(scope="session")
def built(tmp_path_factory):
    d = tmp_path_factory.mktemp("qrec")
    db = str(d / "qrec.db")
    os.environ["QREC_DB_PATH"] = db
    import qrec.config as cfg
    cfg.CFG.db_path = db
    version, report = run(SampleSource(seed=11, n_users=12000, n_sessions=500, n_private=10000), "sample", db_path=db,
                          report_path=d / "report.json", log=lambda *_: None)
    assert version, report.get("quality_gates")
    return dict(db=db, version=version, report=report)


@pytest.fixture(scope="session")
def client(built):
    from fastapi.testclient import TestClient
    import qrec.api as api
    from qrec.ranker import reset_cache
    api._con = store.connect(built["db"])
    reset_cache()
    return TestClient(api.app)


# ------------------------------------------------------------------------------------------------ contracts & cleaning
def test_contract_rejects_missing_column():
    with pytest.raises(ContractError):
        validate("orders", pd.DataFrame({"order_id": [1]}))


def test_contract_coerces_types():
    df = validate("atc_events", pd.DataFrame({"user_id": ["1"], "item_id": [2], "ts": [3.0], "session_id": [None]}))
    assert df.user_id.dtype == "int64" and df.session_id.isna().all()


def test_normalise_masks_pii_and_slang():
    t = normalise("Kak brp ongkirnya? wa aku 0813 9988 7766 ya, email a.b@gmail.com")
    assert "<phone>" in t and "<email>" in t and "berapa" in t and "0813" not in t


def test_cleaning_report(built):
    r = built["report"]
    assert r["live_drop_spam"] > 0 and r["live_drop_duplicate"] > 0 and r["live_tanya_default_show_requests"] > 0
    assert r["private_drop_no_product"] > 0
    assert set(r["live_link_methods"]) == {"pinned_at_time", "bag_number", "product_card"}


def test_attribution_windows():
    asks = pd.DataFrame(dict(conv_key=["a", "b", "c"], question_id=["cod"] * 3, user_id=[1, 2, 3], item_id=[10] * 3, ts=[0, 0, 0],
                             answered=[1, 0, 1], channel=["live"] * 3, msg_id=[1, 2, 3]))
    atc = pd.DataFrame(dict(user_id=[1, 2], item_id=[10, 10], ts=[100, 99999]))          # user 2 adds to cart too late
    orders = pd.DataFrame(dict(user_id=[1, 3], item_id=[10, 11], ts=[500, 500], returned=[1, 0]))  # user 3 orders another item
    prods = {10: dict(category="x", price=1.0), 11: dict(category="x", price=1.0)}
    a = attribute(asks, atc, orders, prods, {}, {}).set_index("user_id")
    assert a.loc[1, "atc"] == 1 and a.loc[1, "ordered"] == 1 and a.loc[1, "returned"] == 1
    assert a.loc[2, "atc"] == 0 and a.loc[3, "ordered"] == 0


# ------------------------------------------------------------------------------------------------ graph quality
def test_holdout_beats_popularity(built):
    h = built["report"]["eval_holdout"]
    assert h["first_question"]["engine"] > h["first_question"]["global_popularity"]
    assert h["followup"]["engine"] > h["followup"]["popularity_only"]


def test_recovers_planted_truth(built):
    t = built["report"]["eval_truth_recovery"]
    assert t["order_uplift_rank_corr"] > 0.3
    assert t["value_captured_pct"]["impact"] > t["value_captured_pct"]["popularity"] + 10
    for seg, d in t["segment_ask_preferences"].items():
        assert len(d["recovered_in_top"]) >= len(d["planted"]) - 1, seg


def test_versioning_and_rollback(built, tmp_path):
    con = store.connect(built["db"])
    assert store.active_version(con) == built["version"]
    with pytest.raises(KeyError):
        store.activate(con, "v-does-not-exist")


# ------------------------------------------------------------------------------------------------ API
def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def _items(client, **body):
    r = client.post("/v1/recommendations", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_first_question_rules(client):
    item = client.get("/v1/products/ranking?limit=1").json()[0]["item_id"]
    res = _items(client, item_id=item, k=3)
    assert len(res["items"]) == 3 and res["show_after_s"] == 0
    for it in res["items"]:
        assert not it["answered_by_listing"] and it["reasons"]
    asked = res["items"][0]["question_id"]
    res2 = _items(client, item_id=item, asked=[asked], seen=[res["items"][1]["question_id"]])
    ids = [i["question_id"] for i in res2["items"]]
    assert asked not in ids and res["items"][1]["question_id"] not in ids


def test_followup_timing(client):
    item = client.get("/v1/products/ranking?limit=1").json()[0]["item_id"]
    first = _items(client, item_id=item)["items"][0]["question_id"]
    res = _items(client, item_id=item, stage="followup", asked=[first])
    assert res["show_after_s"] == 10 and res["hide_after_s"] == 15 and first not in [i["question_id"] for i in res["items"]]


def test_segment_personalisation(client):
    """A new, budget buyer should see trust / price questions boosted compared with a loyal premium buyer."""
    prods = client.get("/v1/products/ranking?limit=100").json()
    item = next(p["item_id"] for p in prods if any(q["question_id"] in ("cod", "retur", "voucher") and not q["covered_by_listing"]
                                                  for q in client.get(f"/v1/products/{p['item_id']}/questions?limit=60").json()["questions"]))
    new = _items(client, item_id=item, k=10, profile=dict(orders_365d=0, avg_order_value=50000))
    loyal = _items(client, item_id=item, k=10, profile=dict(orders_365d=20, avg_order_value=400000))
    assert new["viewer_segments"] == ["stage:new", "price:budget"]
    fit = lambda res: {i["question_id"]: i["segment_fit"] for i in res["items"]}
    common = [q for q in ("cod", "retur", "voucher") if q in fit(new) and q in fit(loyal)]
    assert common and all(fit(new)[q] > fit(loyal)[q] for q in common)


def test_modes_differ(client):
    item = client.get("/v1/products/ranking?limit=1").json()[0]["item_id"]
    pop = _items(client, item_id=item, mode="popularity", k=5)
    imp = _items(client, item_id=item, mode="impact", k=5)
    assert [i["question_id"] for i in pop["items"]] != [i["question_id"] for i in imp["items"]]


def test_unknown_item_404(client):
    assert client.post("/v1/recommendations", json={"item_id": 1}).status_code == 404


def test_graph_endpoints(client):
    qs = client.get("/v1/questions?min_asks=100").json()
    assert qs and qs[0]["value"] >= qs[-1]["value"]
    q = client.get(f"/v1/questions/{qs[0]['question_id']}").json()
    assert q["products_where_it_matters"] and q["segments_asking_most"]
    assert client.get("/v1/segments/stage:new/questions").status_code == 200
    g = client.get("/v1/graph").json()
    assert {n["type"] for n in g["nodes"]} == {"question", "category", "product", "segment"}
    assert {l["type"] for l in g["links"]} >= {"HAS_QUESTION", "PREFERS", "NEXT", "IN_CATEGORY"}
    assert client.get("/v1/model").json()["version"]


def test_feedback(client, built):
    res = _items(client, item_id=client.get("/v1/products/ranking?limit=1").json()[0]["item_id"])
    ev = [dict(request_id=res["request_id"], item_id=res["item_id"], stage="first", question_id=i["question_id"], event="impression",
               position=i["position"]) for i in res["items"]]
    assert client.post("/v1/feedback", json=ev).json()["stored"] == len(ev)
    n = store.connect(built["db"]).execute("SELECT COUNT(*) FROM feedback WHERE request_id=?", (res["request_id"],)).fetchone()[0]
    assert n == len(ev)
