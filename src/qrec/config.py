"""All tunable parameters in one place. Every value can be overridden with an environment variable QREC_<NAME>."""
import os
from dataclasses import dataclass, field, fields
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _env(name, default):
    v = os.environ.get("QREC_" + name.upper())
    if v is None:
        return default
    return type(default)(v) if not isinstance(default, bool) else v.lower() in ("1", "true", "yes")


@dataclass
class Config:
    # ---- storage
    db_path: str = str(ROOT / "data" / "qrec.db")

    # ---- linking a live chat message to a product
    pin_grace_s: int = 30            # a message up to 30s after unpin still refers to the pinned product (chat lag)

    # ---- "was the question answered?"
    live_answer_window_s: int = 180  # host replied in chat or pinned the asked product within 3 min
    pc_answer_window_s: int = 3600   # seller replied in private chat within 1 h

    # ---- outcome attribution windows (same user, same item, after the question)
    atc_window_s: int = 3600         # add-to-cart within 1 h
    order_window_s: int = 86400      # order within 24 h (common 24h direct attribution window)

    # ---- cleaning
    dup_window_s: int = 60           # same user + same normalised text within 60 s = duplicate
    spam_min_users: int = 8          # identical text posted by >= 8 users in one session = spam/copy-paste
    min_question_chars: int = 4

    # ---- graph statistics (empirical-Bayes shrinkage strengths, in pseudo-observations)
    k_share_product: float = 15.0    # product question share -> category share
    k_share_segment: float = 50.0    # segment question share -> overall share
    k_rate_global: float = 20.0      # global outcome rates -> overall base rate
    k_rate_category: float = 60.0    # category -> global
    k_rate_product: float = 40.0     # product -> category
    k_rate_segment: float = 80.0     # segment uplift -> question's global uplift
    k_next_product: float = 8.0
    k_next_category: float = 10.0

    # ---- ranking
    atc_weight: float = 0.3          # value = order_uplift + atc_weight * atc_uplift  (ATC is a leading indicator; orders count most)
    min_value: float = 0.002         # floor so a question with no measured uplift can still be shown when it is very relevant
    followup_lambda: float = 0.65    # follow-up = lambda * P(next | asked) + (1-lambda) * popularity
    followup_delay_s: int = 10
    followup_ttl_s: int = 15
    min_evidence_product: int = 5    # below this many asks on a product, the product layer is reported as "backed off to category"

    # ---- economics (assumptions, replace with finance numbers)
    margin: float = 0.08
    return_cost: float = 0.20

    def __post_init__(self):
        for f in fields(self):
            setattr(self, f.name, _env(f.name, getattr(self, f.name)))


CFG = Config()
