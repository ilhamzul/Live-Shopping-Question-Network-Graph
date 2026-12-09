"""Step 2-3: resolve product mentions in private chat, then extract canonical question intents from raw text.

Backends
  rule    : regex/keyword matcher (offline, free, fast; used for the full run and as a fallback)
  claude  : Claude through the local `claude -p` CLI (no API key needed, uses your Claude Code login). Batched per product.
  api     : Claude through the Anthropic HTTP API (needs ANTHROPIC_API_KEY)  [not exercised in this repo's tests]
Every backend only may return intents that are eligible for the product (attribute exists), plus free-text `new`
questions that do not fit the taxonomy; those go to candidate_intents for human review (never straight into chips).
"""
import json
import os
import re
import subprocess
import urllib.request
from collections import defaultdict

from .taxonomy import INTENTS, eligible_intents

REF_LINK = re.compile(r"https?://[^\s/]+/product/(\d+)/(\d+)")
REF_TAG_ID = re.compile(r"\[Produk #(\d+)\]")


def parse_product_ref(text):
    m = REF_LINK.search(text or "")
    if m:
        return int(m.group(2))
    m = REF_TAG_ID.search(text or "")
    return int(m.group(1)) if m else None


def strip_ref(text, product_name=None):
    t = REF_LINK.sub("", text)
    if REF_TAG_ID.search(t):
        t = REF_TAG_ID.sub("", t)
        if product_name:
            t = t.replace(product_name, "")
    return re.sub(r"https?://\S+", "", t).strip()


def resolve_product_refs(con, products):
    """Private chat: product comes from the first mention in the thread; later messages inherit it. Returns (resolved, dropped)."""
    rows = con.execute("SELECT msg_id, thread_id, text, product_ref FROM raw_messages WHERE source='private_chat' ORDER BY ts, msg_id").fetchall()
    thread_pid, order = {}, defaultdict(list)
    for r in rows:
        order[r["thread_id"]].append(r)
        if r["thread_id"] not in thread_pid:
            pid = parse_product_ref(r["product_ref"]) or parse_product_ref(r["text"])
            if pid in products:
                thread_pid[r["thread_id"]] = pid
    for tid, rs in order.items():
        pid = thread_pid.get(tid)
        for r in rs:
            con.execute("UPDATE raw_messages SET product_id=? WHERE msg_id=?", (pid, r["msg_id"]))
    con.commit()
    return len(thread_pid), len(order) - len(thread_pid)


# ------------------------------------------------------------------ rule backend
class RuleExtractor:
    name = "rule"

    def extract(self, rows, product):
        allowed = eligible_intents(product)
        out = {}
        for r in rows:
            t = strip_ref(r["text"], product["name"]).lower()
            hits = [i for i in allowed if any(k.search(t) for k in INTENTS[i]["kw"])]
            out[r["msg_id"]] = dict(intents=hits[:3], new=[])
        return out


# ------------------------------------------------------------------ LLM backends
def _prompt(product, rows):
    allowed = eligible_intents(product)
    tax = "\n".join(f'- {i}: {INTENTS[i]["q"]}' for i in allowed)
    msgs = "\n".join(f'[{k}] {strip_ref(r["text"], product["name"])}' for k, r in enumerate(rows))
    return f"""You label Indonesian buyer messages (slang, typos) about ONE product in a live-shopping chat / seller chat.
Product: {product['name']} (category: {product['category']}).
Allowed question intents (use ONLY these ids):
{tax}

For each numbered message return the intents the buyer is asking about (0-3). Chatter/thanks/greetings with no question -> empty list.
If the buyer asks a real product question that fits none of the allowed intents, put a short Indonesian canonical question in "new".
Reply with ONLY a JSON array, no prose: [{{"i":0,"intents":["cod"],"new":[]}}, ...]

Messages:
{msgs}"""


def _parse_llm_json(text):
    m = re.search(r"\[.*\]", text, re.S)
    return json.loads(m.group(0)) if m else []


class _LLMBase:
    chunk = 40

    def _call(self, prompt):
        raise NotImplementedError

    def extract(self, rows, product):
        allowed = set(eligible_intents(product))
        out = {}
        for s in range(0, len(rows), self.chunk):
            part = rows[s:s + self.chunk]
            try:
                arr = _parse_llm_json(self._call(_prompt(product, part)))
            except Exception as e:  # keep the pipeline alive; caller can fall back to rule backend
                print(f"  [{self.name}] batch failed for product {product['item_id']}: {e}")
                arr = []
            for item in arr:
                k = item.get("i")
                if isinstance(k, int) and 0 <= k < len(part):
                    out[part[k]["msg_id"]] = dict(intents=[i for i in item.get("intents", []) if i in allowed][:3],
                                                  new=[str(x)[:120] for x in item.get("new", [])][:2])
        return out


class ClaudeCLIExtractor(_LLMBase):
    name = "claude"

    def __init__(self, model="haiku", timeout=180):
        self.model, self.timeout = model, timeout

    def _call(self, prompt):
        r = subprocess.run(["claude", "-p", prompt, "--model", self.model, "--output-format", "text"],
                           capture_output=True, text=True, timeout=self.timeout)
        if r.returncode:
            raise RuntimeError(r.stderr.strip()[:200])
        return r.stdout


class AnthropicAPIExtractor(_LLMBase):
    name = "api"

    def __init__(self, model="claude-haiku-5-5"):
        self.model, self.key = model, os.environ["ANTHROPIC_API_KEY"]

    def _call(self, prompt):
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", method="POST",
                                     headers={"x-api-key": self.key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                                     data=json.dumps({"model": self.model, "max_tokens": 4000, "messages": [{"role": "user", "content": prompt}]}).encode())
        with urllib.request.urlopen(req, timeout=120) as resp:
            return json.loads(resp.read())["content"][0]["text"]


def extract_all(con, products, extractor, msg_ids=None, verbose=True):
    """Run an extractor over messages that have a resolved product and store rows in `extractions`."""
    q = "SELECT msg_id, source, thread_id, user_id, ts, text, product_id FROM raw_messages WHERE product_id IS NOT NULL"
    rows = [dict(r) for r in con.execute(q)]
    if msg_ids is not None:
        keep = set(msg_ids)
        rows = [r for r in rows if r["msg_id"] in keep]
    con.execute("DELETE FROM extractions WHERE backend=?", (extractor.name,))
    con.execute("DELETE FROM candidate_intents WHERE backend=?", (extractor.name,))
    by_p = defaultdict(list)
    for r in rows:
        by_p[r["product_id"]].append(r)
    n_ext = 0
    for pid, rs in by_p.items():
        res = extractor.extract(rs, products[pid])
        for mid, d in res.items():
            for i in d["intents"]:
                con.execute("INSERT INTO extractions VALUES(?,?,?)", (mid, i, extractor.name))
                n_ext += 1
            for t in d["new"]:
                con.execute("INSERT INTO candidate_intents VALUES(?,?,?)", (extractor.name, pid, t))
    con.commit()
    if verbose:
        print(f"[{extractor.name}] {len(rows)} messages -> {n_ext} intent rows")
    return n_ext


def extraction_accuracy(con, backend, msg_ids=None):
    """Compare against simulation ground truth (micro precision/recall/F1 on message-intent pairs)."""
    gt = {r["msg_id"]: set(json.loads(r["intents_json"])) for r in con.execute(
        "SELECT g.msg_id, g.intents_json FROM gt_intents g JOIN raw_messages m USING(msg_id) WHERE m.product_id IS NOT NULL")}
    pred = defaultdict(set)
    for r in con.execute("SELECT msg_id, intent_id FROM extractions WHERE backend=?", (backend,)):
        pred[r["msg_id"]].add(r["intent_id"])
    ids = [m for m in gt if (msg_ids is None or m in msg_ids)]
    tp = sum(len(gt[m] & pred[m]) for m in ids)
    fp = sum(len(pred[m] - gt[m]) for m in ids)
    fn = sum(len(gt[m] - pred[m]) for m in ids)
    p, r_ = tp / max(tp + fp, 1), tp / max(tp + fn, 1)
    return dict(n=len(ids), precision=round(p, 3), recall=round(r_, 3), f1=round(2 * p * r_ / max(p + r_, 1e-9), 3))
