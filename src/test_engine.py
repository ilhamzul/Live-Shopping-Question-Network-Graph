"""python3 -m unittest src/test_engine.py   (run run_pipeline.py first so the DB exists)"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qengine import db, extract, graph  # noqa: E402
from qengine.evaluate import evaluate_value  # noqa: E402
from qengine.recommend import Engine, FOLLOWUP_DELAY_S, FOLLOWUP_TTL_S  # noqa: E402
from qengine.taxonomy import eligible_intents  # noqa: E402


class T(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.con = db.connect()
        cls.products = db.load_products(cls.con)
        cls.g = graph.load_graph(cls.con)
        cls.eng = Engine(cls.products, cls.g)

    def test_100_products(self):
        self.assertEqual(len(self.products), 100)

    def test_catalog_is_diverse(self):
        ps = list(self.products.values())
        self.assertGreaterEqual(len({p["category"] for p in ps}), 25)
        self.assertEqual(len({p["emoji"] for p in ps}), 100)
        self.assertEqual(len({p["name"] for p in ps}), 100)
        self.assertGreaterEqual(min(len(eligible_intents(p)) for p in ps), 6)   # every product can show chips

    def test_only_eligible_intents_all_products(self):
        for pid, p in self.products.items():
            el = set(eligible_intents(p))
            for it in self.eng.first_tanya(pid, k=6, explore=True, seed=1)["items"]:
                self.assertIn(it["id"], el, (pid, it["id"]))
            for asked in ([], [next(iter(el))]):
                for it in self.eng.followup(pid, asked=asked, k=5, explore=True, seed=2)["items"]:
                    self.assertIn(it["id"], el)

    def test_lunch_bag_never_asked_hot_water(self):
        bags = [p for p in self.products.values() if p["category"] == "lunchbag"]
        self.assertTrue(bags)
        for p in bags:
            ids = {i["id"] for i in self.eng.first_tanya(p["item_id"], k=30)["items"]}
            self.assertNotIn("panas", ids)
            self.assertNotIn("dingin", ids)

    def test_followup_excludes_asked_and_is_delayed_10s(self):
        pid = next(iter(self.products))
        first = self.eng.first_tanya(pid, k=3)["items"][0]["id"]
        r = self.eng.followup(pid, asked=[first], k=5, pin_ts=1000.0)
        self.assertNotIn(first, [i["id"] for i in r["items"]])
        self.assertEqual(r["show_at"], 1000.0 + FOLLOWUP_DELAY_S)
        self.assertEqual(FOLLOWUP_DELAY_S, 10)
        self.assertEqual(r["hide_at"], 1000.0 + FOLLOWUP_DELAY_S + FOLLOWUP_TTL_S)
        self.assertEqual(self.eng.first_tanya(pid)["show_after_s"], 0)

    def test_scores_sorted_and_cold_start_falls_back_to_category(self):
        pid = next(iter(self.products))
        g2 = graph.QGraph()
        for k, v in self.g.ask.items():  # keep only category + global edges, drop all product-level evidence
            if k[0] != "p":
                g2.ask[k] = v
        for k, v in self.g.trans.items():
            if k[0] != "p":
                g2.trans[k] = v
        r = Engine(self.products, g2).first_tanya(pid, k=3)
        sc = [i["score"] for i in r["items"]]
        self.assertEqual(sc, sorted(sc, reverse=True))
        self.assertTrue(all(i["source"] == "category" for i in r["items"]))

    def test_listing_answered_questions_have_no_value(self):
        listing = db.load_listing(self.con)
        eng = Engine(self.products, self.g, listing=listing, rank="value")
        checked = 0
        for pid, p in list(self.products.items())[:40]:
            for it in eng.first_tanya(pid, k=50)["items"]:
                if listing[pid][it["id"]] == 1:
                    self.assertEqual(it["gap"], 0)
                    self.assertEqual(it["val"], 0)
                    checked += 1
        self.assertGreater(checked, 20)

    def test_gap_mode_keeps_listing_answered_questions_out_of_top3(self):
        listing = db.load_listing(self.con)
        eng = Engine(self.products, self.g, listing=listing, rank="gap")
        for pid, p in self.products.items():
            open_ = sum(1 for q in eligible_intents(p) if listing[pid][q] == 0)
            if open_ >= 3:
                self.assertTrue(all(i["gap"] == 1 for i in eng.first_tanya(pid, k=3)["items"]), pid)

    def test_hiding_answered_questions_beats_popularity_in_simulation(self):
        res = evaluate_value(self.products, self.g, db.load_listing(self.con))
        self.assertGreater(res["popularity_hide_answered"], res["popularity"])
        self.assertGreater(res["value"], res["popularity"])
        self.assertGreater(res["spearman_estimated_vs_true_value"], 0.2)

    def test_product_ref_parsing(self):
        self.assertEqual(extract.parse_product_ref("https://shop.example/product/503/1000042"), 1000042)
        self.assertEqual(extract.parse_product_ref("https://shop.example/product/503/1000042?ref=chat"), 1000042)
        self.assertEqual(extract.parse_product_ref("[Produk #1000007] Tumbler X bisa cod?"), 1000007)
        self.assertIsNone(extract.parse_product_ref("bisa cod ga kak"))

    def test_private_chat_thread_inherits_product(self):
        rows = self.con.execute("""SELECT thread_id, count(*) n, count(DISTINCT product_id) d FROM raw_messages
                                   WHERE source='private_chat' AND product_id IS NOT NULL GROUP BY thread_id HAVING n>1 LIMIT 50""").fetchall()
        self.assertTrue(rows)
        self.assertTrue(all(r["d"] == 1 for r in rows))


if __name__ == "__main__":
    unittest.main()
