"""HTTP API for the question graph.  uvicorn qrec.api:app --port 8000   (interactive docs: /docs, OpenAPI: /openapi.json)

Core
  POST /v1/recommendations              the chips to show: first question (Tanya) or follow-up after the host pins
  POST /v1/feedback                     log impressions / taps / dismissals (input for the online A/B uplift)
Graph queries
  GET  /v1/products/ranking             which products have the most important unanswered questions
  GET  /v1/products/{item_id}/questions most important questions for one product
  GET  /v1/questions                    which questions lift orders / add-to-cart most
  GET  /v1/questions/{question_id}      one question: outcome stats, segments that ask it, products where it matters
  GET  /v1/segments                     viewer segments
  GET  /v1/segments/{segment}/questions best questions for a viewer segment
  GET  /v1/graph                        node-link export of the graph (for visualisation)
Ops
  GET  /health, GET /v1/model, GET /v1/contracts, POST /v1/admin/activate/{version}
"""
import time
from typing import List, Literal, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import __version__, store
from .config import CFG
from .contracts import CONTRACTS
from .ranker import NotFound, get_ranker, reset_cache

app = FastAPI(title="Live shopping question recommendation API", version=__version__,
              description="Recommends the questions a live-shopping viewer should be able to ask with one tap, ranked by their "
                          "measured effect on add-to-cart and orders, personalised by viewer segment. Backed by a question network "
                          "graph (products, questions, segments, outcomes) rebuilt by `python -m qrec.pipeline`.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
_con = None


def con():
    global _con
    if _con is None:
        _con = store.connect()
    return _con


def ranker():
    try:
        return get_ranker(con())
    except RuntimeError as e:
        raise HTTPException(503, str(e))


# ------------------------------------------------------------------------------------------------------------ models
class Profile(BaseModel):
    """Optional explicit profile (used instead of the stored profile of user_id)."""
    orders_365d: Optional[int] = Field(None, ge=0, examples=[0])
    avg_order_value: Optional[float] = Field(None, ge=0, examples=[60000])
    age: Optional[int] = Field(None, ge=0, le=120)
    gender: Optional[str] = None
    city_tier: Optional[str] = None


class RecRequest(BaseModel):
    item_id: int = Field(..., examples=[1000001])
    stage: Literal["first", "followup"] = Field("first", description="first = viewer tapped Tanya; followup = after the host pinned the product")
    user_id: Optional[int] = Field(None, description="viewer id; their stored profile segments personalise the ranking")
    profile: Optional[Profile] = None
    asked: List[str] = Field(default_factory=list, description="question_ids this viewer already asked about this product (oldest first)")
    seen: List[str] = Field(default_factory=list, description="question_ids this viewer already saw answered in chat (not offered again)")
    k: int = Field(3, ge=1, le=10)
    mode: Literal["impact", "gap", "popularity"] = "impact"


class Item(BaseModel):
    position: int
    question_id: str
    text: str
    label: str
    score: float
    ask_share: float
    segment_fit: float
    expected_order_uplift: float
    expected_atc_uplift: float
    confidence: float = Field(..., description="P(order uplift > 0)")
    answered_by_listing: bool
    evidence: dict
    reasons: List[str]


class RecResponse(BaseModel):
    request_id: str
    model_version: str
    item_id: int
    stage: str
    mode: str
    viewer_segments: List[str]
    segment_source: str
    show_after_s: int
    hide_after_s: Optional[int]
    items: List[Item]
    latency_ms: float
    note: Optional[str] = None


class Feedback(BaseModel):
    request_id: str
    user_id: Optional[int] = None
    item_id: int
    stage: Literal["first", "followup"]
    question_id: str
    event: Literal["impression", "tap", "dismiss"]
    position: Optional[int] = None


# ------------------------------------------------------------------------------------------------------------ core
@app.post("/v1/recommendations", response_model=RecResponse, tags=["core"])
def recommendations(req: RecRequest):
    t = time.perf_counter()
    try:
        res = ranker().recommend(req.item_id, req.stage, req.user_id, req.profile.model_dump() if req.profile else None,
                                 req.asked, req.seen, req.k, req.mode)
    except NotFound as e:
        raise HTTPException(404, str(e))
    res["latency_ms"] = round((time.perf_counter() - t) * 1000, 2)
    return res


@app.post("/v1/feedback", tags=["core"])
def feedback(events: List[Feedback]):
    rk = ranker()
    store.log_feedback(con(), [(time.time(), e.request_id, rk.version, e.user_id, e.item_id, e.stage, e.question_id, e.event, e.position)
                               for e in events])
    return {"stored": len(events)}


# ------------------------------------------------------------------------------------------------------------ graph
@app.get("/v1/products/ranking", tags=["graph"])
def product_ranking(limit: int = Query(20, ge=1, le=500), category: Optional[str] = None):
    """Products ordered by the total importance of their questions (share x not answered by listing x value)."""
    rk = ranker()
    rows = [p for p in rk.products.values() if category is None or p["category"] == category]
    rows.sort(key=lambda p: -p["question_importance"])
    return [dict(p, top_questions=rk.product_questions(p["item_id"], 3)) for p in rows[:limit]]


@app.get("/v1/products/{item_id}/questions", tags=["graph"])
def product_questions(item_id: int, limit: int = Query(10, ge=1, le=60)):
    rk = ranker()
    try:
        return dict(item_id=item_id, product=rk.products[item_id], questions=rk.product_questions(item_id, limit))
    except (NotFound, KeyError):
        raise HTTPException(404, f"item {item_id} not in graph")


@app.get("/v1/questions", tags=["graph"])
def questions(sort: Literal["value", "order_uplift", "atc_uplift", "n_asks"] = "value", min_asks: int = 0, limit: int = Query(50, le=200)):
    """Which questions drive orders / add-to-cart. Uplift = P(outcome | answered) - P(outcome | not answered), shrunk."""
    rows = [q for q in ranker().questions.values() if q["n_asks"] >= min_asks]
    return sorted(rows, key=lambda q: -q[sort])[:limit]


@app.get("/v1/questions/{question_id}", tags=["graph"])
def question(question_id: str):
    rk = ranker()
    if question_id not in rk.questions:
        raise HTTPException(404, f"unknown question {question_id}")
    segs = [dict(segment=s, **{k: d[question_id][k] for k in ("ask_lift", "order_uplift", "atc_uplift", "order_uplift_vs_all", "n_asks")})
            for s, d in rk.sq.items() if question_id in d]
    prods = sorted((dict(item_id=pid, name=rk.products[pid]["name"], **{k: r[question_id][k] for k in ("importance", "share", "covered_by_listing", "order_uplift")})
                    for pid, r in rk.pq.items() if question_id in r), key=lambda x: -x["importance"])
    nxt = rk.trans.get("global", {}).get(question_id, {})
    return dict(question=rk.questions[question_id],
                segments_asking_most=sorted(segs, key=lambda x: -x["ask_lift"])[:5],
                segments_converting_most=sorted(segs, key=lambda x: -x["order_uplift_vs_all"])[:5],
                products_where_it_matters=prods[:10],
                next_questions=[dict(question_id=q, n=n) for q, n in sorted(nxt.items(), key=lambda x: -x[1])[:5]])


@app.get("/v1/segments", tags=["graph"])
def segments():
    return sorted(ranker().segments.values(), key=lambda s: (s["family"], s["segment"]))


@app.get("/v1/segments/{segment}/questions", tags=["graph"])
def segment_questions(segment: str, sort: Literal["fit", "ask_lift", "value"] = "fit", min_asks: int = 30, limit: int = Query(10, le=50)):
    """Best questions for a segment. fit = ask_lift x value (asked more by this segment AND converts it)."""
    rk = ranker()
    if segment not in rk.sq:
        raise HTTPException(404, f"unknown segment {segment}; see /v1/segments")
    rows = [dict(r, text=rk.questions[q]["text"], fit=round(r["ask_lift"] * r["value"], 6)) for q, r in rk.sq[segment].items() if r["n_asks"] >= min_asks]
    return sorted(rows, key=lambda r: -r[sort])[:limit]


@app.get("/v1/graph", tags=["graph"])
def graph(max_products: int = Query(100, le=1000), min_next: int = 20):
    """Node-link export: products, categories, questions, segments and the edges between them."""
    rk = ranker()
    nodes, links = [], []
    for q, d in rk.questions.items():
        nodes.append(dict(id=f"q:{q}", type="question", label=d["text"], order_uplift=d["order_uplift"], atc_uplift=d["atc_uplift"], n_asks=d["n_asks"]))
    for c in sorted({p["category"] for p in rk.products.values()}):
        nodes.append(dict(id=f"c:{c}", type="category", label=c))
    for p in sorted(rk.products.values(), key=lambda p: -p["question_importance"])[:max_products]:
        nodes.append(dict(id=f"p:{p['item_id']}", type="product", label=p["name"], category=p["category"]))
        links.append(dict(source=f"p:{p['item_id']}", target=f"c:{p['category']}", type="IN_CATEGORY"))
        for r in rk.product_questions(p["item_id"], 5):
            links.append(dict(source=f"p:{p['item_id']}", target=f"q:{r['question_id']}", type="HAS_QUESTION", importance=r["importance"],
                              share=r["share"], answered_by_listing=bool(r["covered_by_listing"])))
    for s, d in rk.sq.items():
        nodes.append(dict(id=f"s:{s}", type="segment", label=s))
        for q, r in d.items():
            if r["ask_lift"] >= 1.2 or r["order_uplift_vs_all"] >= 0.01:
                links.append(dict(source=f"s:{s}", target=f"q:{q}", type="PREFERS", ask_lift=r["ask_lift"], order_uplift_vs_all=r["order_uplift_vs_all"]))
    for a, d in rk.trans.get("global", {}).items():
        for b, n in d.items():
            if n >= min_next:
                links.append(dict(source=f"q:{a}", target=f"q:{b}", type="NEXT", n=n))
    return dict(model_version=rk.version, nodes=nodes, links=links)


# ------------------------------------------------------------------------------------------------------------ ops
@app.get("/health", tags=["ops"])
def health():
    v = store.active_version(con())
    return {"status": "ok" if v else "no_model", "model_version": v}


@app.get("/v1/model", tags=["ops"])
def model():
    """Active graph version, parameters and the pipeline run report (data quality, evaluation, quality gates)."""
    rk = ranker()
    return rk.info


@app.get("/v1/contracts", tags=["ops"])
def contracts():
    """The 9 input datasets the pipeline expects."""
    return CONTRACTS


@app.post("/v1/admin/activate/{version}", tags=["ops"])
def activate(version: str):
    """Roll forward / back to a stored graph version."""
    try:
        store.activate(con(), version)
    except KeyError:
        raise HTTPException(404, f"unknown version {version}")
    reset_cache()
    return {"active": version}
