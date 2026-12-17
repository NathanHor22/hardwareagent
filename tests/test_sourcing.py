"""The buy list, listing rules and cart check hold without opening a shop."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import assembly_guide
from hardware_agent import HardwareAgent
import sourcing

PARTS = ["ESP32-S3 board", "I2S microphone", "MAX98357A", "speaker", "button", "breadboard", {"part": "jumper wires", "quantity": 15}]


class Sourcing(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.agent = HardwareAgent(ROOT, folder.name)
        self.addCleanup(self.agent.close)

    def own(self, ident, quantity=1):
        seen = self.agent.record_observation({"description": "A part on the bench"})
        self.agent.confirm_inventory(seen["id"], ident, "The user read the label aloud", quantity)

    def listing(self, line, **changes):
        spec = self.agent.sourcing.specs[line]
        return {"line": line, "url": f"https://shopee.com.my/{line}-i.1.{len(line)}", "shop": "Parts shop", "seller_location": "Selangor",
                "variant": "Standard", "quantity": 1, "price_rm": 10.0, "sold": 500, "rating": 4.9,
                "matched": {fact["id"]: "Shown in the title" for fact in spec["must_match"]}, **changes}

    @staticmethod
    def cart(*listings, **changes):
        return [{**{key: row[key] for key in ("url", "variant", "quantity", "price_rm")}, **changes} for row in listings]

    def mic(self, prices=(9, 10, 10, 11), **changes):
        self.agent.buy_list(["INMP441"], "bot")
        row = self.listing("inmp441-module", **changes)
        self.agent.save_sourcing("bot", prices={"inmp441-module": list(prices)}, listings=[row])
        return row

    def test_shipped_specs_are_valid_and_the_chatbot_is_covered(self):
        self.assertEqual(self.agent.sourcing.errors, [])
        result = self.agent.buy_list(PARTS, "bot")
        self.assertEqual(result["no_spec"], [])
        self.assertEqual({line["id"]: line["to_buy"] for line in result["lines"]},
                         {"esp32-s3-board": 1, "inmp441-module": 1, "max98357a-module": 1, "speaker-4ohm-3w": 1,
                          "push-button-6mm": 2, "breadboard-half": 1, "jumper-wires-mm": 20})

    def test_owned_parts_are_taken_off_the_list(self):
        self.own("inmp441")
        self.own("breadboard-half")
        self.own("jumper-wires-mm", 6)
        lines = {line["id"]: line for line in self.agent.buy_list(PARTS, "bot")["lines"]}
        self.assertEqual((lines["inmp441-module"]["owned"], lines["inmp441-module"]["to_buy"]), (1, 0))
        self.assertEqual(lines["breadboard-half"]["to_buy"], 0)
        self.assertEqual((lines["jumper-wires-mm"]["owned"], lines["jumper-wires-mm"]["to_buy"]), (6, 14))

    def test_an_unknown_part_is_never_bought_by_name(self):
        result = self.agent.buy_list(["INMP441", "laser thing"], "bot")
        self.assertEqual(result["no_spec"], ["laser thing"])
        self.assertIn("Do not buy from the name alone", result["next"])
        spec = {**deepcopy(result["template"]), "id": "laser-thing", "label": "Laser thing", "component_ids": [], "aliases": []}
        drafted = self.agent.buy_list([{"part": "laser thing", "buy_spec": spec}], "bot")
        self.assertEqual(drafted["lines"][0]["origin"], "drafted")
        del spec["must_match"][0]["source_url"]
        with self.assertRaisesRegex(ValueError, "source_url"):
            self.agent.buy_list([{"part": "laser thing", "buy_spec": spec}], "bot")

    def test_cap_is_the_estimate_plus_a_fifth_until_the_user_sets_one(self):
        self.agent.buy_list(["INMP441", "button"], "bot")
        plan = self.agent.save_sourcing("bot", prices={"inmp441-module": [8, 10, 12]})
        self.assertEqual((plan["estimate_rm"], plan["cap_rm"], plan["needs_prices"]), (None, None, ["push-button-6mm"]))
        plan = self.agent.save_sourcing("bot", prices={"push-button-6mm": [0.5]})
        self.assertEqual((plan["estimate_rm"], plan["cap_rm"]), (11.0, 13.2))
        plan = self.agent.save_sourcing("bot", cap_rm=12)
        self.assertEqual((plan["cap_rm"], plan["cap_set_by"]), (12, "user"))

    def test_listing_rules(self):
        spec = self.agent.sourcing.specs["inmp441-module"]
        prices = [4, 9, 10, 11, 12, 40]
        for changes, problem in (({}, None), ({"sold": 100, "rating": None}, None), ({"sold": 10, "rating": 4.5}, None),
                                 ({"sold": 99, "rating": 4.4}, "rating"), ({"sold": 99, "rating": None}, "rating"),
                                 ({"sold": 9, "rating": 5}, "Only 9 sold"), ({"sold": 0}, "Only 0 sold"), ({"sold": None}, "missing"),
                                 ({"price_rm": 4.0}, "below"), ({"price_rm": 40.0}, "above"),
                                 ({"matched": {"chip": "INMP441", "pins": "6 pins"}}, "3.3 V")):
            with self.subTest(changes):
                row = {"pack_size": 1, **self.listing("inmp441-module", **changes)}
                found = sourcing.listing_problems(row, spec, prices)
                self.assertEqual(len(found), int(problem is not None), found)
                if problem:
                    self.assertIn(problem, found[0])
        row = {**self.listing("inmp441-module", price_rm=50.0), "pack_size": 5}
        self.assertEqual(sourcing.listing_problems(row, spec, prices), [], "A pack is judged by the price of one piece")

    def test_matching_cart_passes_and_shows_on_the_parts_page(self):
        row = self.mic()
        result = self.agent.cart_check(self.cart(row, url=row["url"] + "?sp_atk=tracking"), "bot")
        self.assertEqual((result["status"], result["total_rm"]), ("PASS", 10.0), result)
        self.assertIn("Never check out", result["never"])
        self.assertEqual(self.agent.sourcing.panel("bot")["rows"][0],
                         {"label": "INMP441 microphone board", "needed": 1, "owned": 0, "in_cart": 1, "to_buy": 0})

    def test_cart_differences_fail(self):
        row = self.mic()
        for cart, problem in (([], "not in the cart"), (self.cart(row, variant="Other"), "not in the cart"),
                              (self.cart(row, quantity=2), "the cart has 2"), (self.cart(row, price_rm=11.0), "went up"),
                              (self.cart(row, quantity=3), "over the cap")):
            with self.subTest(problem):
                result = self.agent.cart_check(cart, "bot")
                self.assertEqual(result["status"], "FAIL")
                self.assertIn(problem, " ".join(result["problems"]))

    def test_other_cart_items_are_reported_not_judged(self):
        row = self.mic()
        mine = {"url": "https://shopee.com.my/socks-i.9.9", "variant": "", "quantity": 1, "price_rm": 99}
        result = self.agent.cart_check([*self.cart(row), mine], "bot")
        self.assertEqual((result["status"], result["total_rm"], len(result["other_items"])), ("PASS", 10.0, 1))

    def test_import_tax_is_added_once(self):
        row = self.mic(imported=True, url="https://mobile.yangkeduo.com/goods.html?goods_id=5&x=1")
        self.assertEqual(self.agent.cart_check(self.cart(row), "bot")["total_rm"], 11.0)
        self.assertIn("import tax", self.agent.sourcing.panel("bot")["note"])
        row = self.mic(imported=True, tax_included=True)
        self.assertEqual(self.agent.cart_check(self.cart(row), "bot")["total_rm"], 10.0)

    def test_pinduoduo_items_are_told_apart(self):
        row = self.mic(url="https://mobile.yangkeduo.com/goods.html?goods_id=5")
        result = self.agent.cart_check(self.cart(row, url="https://mobile.yangkeduo.com/goods.html?goods_id=6"), "bot")
        self.assertIn("not in the cart", " ".join(result["problems"]))

    def test_changing_the_plan_or_list_asks_for_a_new_cart_check(self):
        row = self.mic()
        self.agent.cart_check(self.cart(row), "bot")
        self.agent.buy_list(["INMP441", "button"], "bot")
        self.assertEqual(self.agent.sourcing.panel("bot")["rows"][0]["in_cart"], 0)

    def test_only_known_shops_are_accepted(self):
        self.agent.buy_list(["INMP441"], "bot")
        for url in ("http://shopee.com.my/a", "https://shopee.com.my.evil.example/a", "https://evilshopee.com.my/a", "javascript:alert(1)"):
            with self.subTest(url), self.assertRaisesRegex(ValueError, "https listing"):
                self.agent.save_sourcing("bot", listings=[self.listing("inmp441-module", url=url)])

    def test_panel_redraws_the_draft_with_the_shopping_rows(self):
        with tempfile.TemporaryDirectory() as out:
            with self.assertRaisesRegex(ValueError, "concept"):
                self.agent.parts_panel("bot", out)
            self.agent.render_assembly_guide({"title": "Bot", "parts": ["Microphone"]}, out, project="bot", stage="concept")
            with self.assertRaisesRegex(ValueError, "buy list"):
                self.agent.parts_panel("bot", out)
            self.agent.buy_list(["INMP441", "laser thing"], "bot")
            page = assembly_guide.shown_pages(self.agent.parts_panel("bot", out)["path"])["pages"][0]
        self.assertEqual([row["to_buy"] for row in page["shopping"]["rows"]], [1, None])

    def test_spec_files_name_themselves(self):
        for path in (ROOT / "data/buy-specs").glob("*.json"):
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["id"], path.stem)


if __name__ == "__main__":
    unittest.main()
