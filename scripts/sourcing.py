"""Buy lists, chosen listings and the cart check.

Sunday holds the rules: what to buy, what counts as a match and what is a sensible price. The host's
browser agent does the browsing and adds to the cart. Nothing here opens a shop, checks out or pays.
"""
import hashlib
import json
import math
from pathlib import Path
from statistics import median, quantiles
from urllib.parse import urlsplit

from assembly_guide import slug

SPEC_SCHEMA = "sunday.buy-spec/v1"
LIST_SCHEMA = "sunday.buy-list/v1"
PLAN_SCHEMA = "sunday.cart-plan/v1"
MARKETS = {"shopee": ("shopee.com.my",), "pinduoduo": ("pinduoduo.com", "yangkeduo.com"), "aliexpress": ("aliexpress.com",)}
HEADROOM = 1.2          # the default cap is the estimate plus 20%
IMPORT_TAX = 0.10       # Malaysian sales tax on low-value imports
WELL_SOLD, FEW_SOLD, GOOD_RATING = 100, 10, 4.5
MIN_PRICES = 4          # fewer prices than this do not show a middle
NEVER = "Add to the cart only. Never check out, pay, or type a password or payment details."


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _number(value, low=0):
    return type(value) in (int, float) and math.isfinite(value) and value >= low


def _count(value):
    return type(value) is int and value >= 1


def spec_errors(spec):
    """What is wrong with a buy spec, as plain sentences."""
    if not isinstance(spec, dict) or spec.get("schema") != SPEC_SCHEMA:
        return [f"schema must be {SPEC_SCHEMA}"]
    found = [f"{key} must be text" for key in ("id", "label") if not _text(spec.get(key))]
    if _text(spec.get("id")) and spec["id"] != slug(spec["id"]):
        found.append("id must be a lowercase hyphenated slug")
    for key in ("avoid", "photo_clues", "aliases", "component_ids"):
        if not isinstance(spec.get(key, []), list) or not all(_text(row) for row in spec.get(key, [])):
            found.append(f"{key} must be a list of text")
    terms = spec.get("search_terms")
    if (not isinstance(terms, dict) or not terms.get("shopee") or not set(terms) <= set(MARKETS)
            or any(not isinstance(rows, list) or not all(_text(row) for row in rows) for rows in terms.values())):
        found.append("search_terms needs a shopee list and may add " + ", ".join(m for m in MARKETS if m != "shopee"))
    if type(spec.get("spares", 0)) is not int or spec.get("spares", 0) < 0:
        found.append("spares must be a whole number")
    facts = spec.get("must_match")
    if not isinstance(facts, list) or not facts:
        return [*found, "must_match needs at least one fact"]
    seen = set()
    for i, fact in enumerate(facts):
        if not isinstance(fact, dict) or not all(_text(fact.get(key)) for key in ("id", "need", "why")):
            found.append(f"must_match[{i}] needs an id, need and why")
            continue
        if fact["id"] in seen:
            found.append(f"must_match[{i}] repeats {fact['id']}")
        seen.add(fact["id"])
        if fact.get("basis") not in ("sourced", "project"):
            found.append(f"must_match[{i}].basis must be sourced or project")
        elif fact["basis"] == "sourced" and not str(fact.get("source_url", "")).startswith("https://"):
            found.append(f"must_match[{i}] is sourced, so it needs a source_url")
    return found


def market_of(url):
    parts = urlsplit(url) if isinstance(url, str) else None
    host = (parts.hostname or "").lower() if parts and parts.scheme == "https" else ""
    return next((name for name, hosts in MARKETS.items()
                 if any(host == known or host.endswith("." + known) for known in hosts)), "")


def _listing_key(row):
    """The same listing and variant, ignoring tracking text. Pinduoduo keeps its item number in the query."""
    parts = urlsplit(row["url"])
    item = next((piece for piece in parts.query.split("&") if piece.startswith("goods_id=")), "")
    return (parts.hostname or "").lower(), parts.path.rstrip("/"), item, " ".join(str(row.get("variant", "")).lower().split())


def _row_cost(row):
    """What one cart row costs, with import tax when the shop has not already added it."""
    price = row["price_rm"] * row["quantity"]
    return price * (1 + IMPORT_TAX) if row.get("imported") and not row.get("tax_included") else price


def listing_problems(listing, spec, prices):
    """Why a listing should not go in the cart. An empty list means it is a match."""
    found = []
    matched = listing.get("matched") if isinstance(listing.get("matched"), dict) else {}
    for fact in spec["must_match"]:
        if not _text(matched.get(fact["id"])):
            found.append(f"The listing does not show: {fact['need']}.")
    sold, rating = listing.get("sold"), listing.get("rating")
    if not _number(sold):
        found.append("The number sold is missing.")
    elif sold < FEW_SOLD:
        found.append(f"Only {sold} sold. Pick one with at least {FEW_SOLD}.")
    elif sold < WELL_SOLD and not (_number(rating) and rating >= GOOD_RATING):
        found.append(f"{sold} sold needs a rating of {GOOD_RATING} or more.")
    if len(prices) >= MIN_PRICES:
        low, _, high = quantiles(prices, n=4, method="inclusive")
        each = listing["price_rm"] / listing["pack_size"]
        if not low - .005 <= each <= high + .005:
            found.append(f"RM {each:.2f} each is {'below' if each < low else 'above'} the middle of the prices seen "
                         f"(RM {low:.2f} to RM {high:.2f}).")
    return found


class Sourcing:
    def __init__(self, root, state_dir, lock, write_json, now):
        self.folder = Path(state_dir) / "projects"
        self._lock, self._write, self._now = lock, write_json, now
        self.specs, self.errors = {}, []
        for path in sorted((Path(root) / "data" / "buy-specs").glob("*.json")):
            try:
                spec = json.loads(path.read_text(encoding="utf-8"))
            except ValueError as exc:
                self.errors.append(f"buy spec {path.name}: {exc}")
                continue
            found = spec_errors(spec)
            if not found and spec["id"] != path.stem:
                found.append("id must match the file name")
            self.errors += [f"buy spec {path.name}: {text}" for text in found]
            if not found:
                self.specs[spec["id"]] = spec

    def _path(self, project, kind):
        key = hashlib.sha256(project.encode("utf-8")).hexdigest()[:16]
        return self.folder / f"{slug(project)[:60]}-{key}.{kind}.json"

    def _read(self, project, kind, schema):
        path = self._path(project, kind)
        if not path.is_file():
            return None
        saved = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(saved, dict) or saved.get("schema") != schema:
            raise ValueError(f"The saved {kind.replace('-', ' ')} for {project} is damaged: schema must be {schema}.")
        return saved

    def _need_list(self, project):
        saved = self._read(project, "buy-list", LIST_SCHEMA)
        if saved is None:
            raise ValueError("Make the buy list first with find_part/buy_list.")
        return saved

    def find_spec(self, name):
        wanted = slug(name)
        return next((spec for spec in self.specs.values()
                     if wanted in {spec["id"], *spec.get("component_ids", []), slug(spec["label"]),
                                   *(slug(alias) for alias in spec.get("aliases", []))}), None)

    # ---- what to buy

    def buy_list(self, project, parts, inventory):
        """Work out what to buy for a build, after what the user already owns."""
        if not isinstance(parts, list) or not parts:
            raise ValueError("parts must list each part with a quantity")
        wanted, no_spec = {}, []
        for i, part in enumerate(parts):
            part = {"part": part} if isinstance(part, str) else part
            if not isinstance(part, dict) or not (_text(part.get("part")) or isinstance(part.get("buy_spec"), dict)):
                raise ValueError(f"parts[{i}] needs a part name")
            quantity = part.get("quantity", 1)
            if not _count(quantity):
                raise ValueError(f"parts[{i}].quantity must be a whole number of 1 or more")
            spec, origin = part.get("buy_spec"), "drafted"
            if spec is not None:
                if found := spec_errors(spec):
                    raise ValueError(f"parts[{i}].buy_spec: " + "; ".join(found))
                if spec["id"] in self.specs:
                    raise ValueError(f"parts[{i}].buy_spec: {spec['id']} is already a shipped buy spec. Use its name instead.")
            else:
                spec, origin = self.find_spec(part["part"]), "shipped"
            if spec is None:
                no_spec.append(part["part"])
                continue
            row = wanted.setdefault(spec["id"], {"spec": spec, "origin": origin, "needed": 0})
            if row["spec"] != spec:
                raise ValueError(f"parts[{i}].buy_spec: {spec['id']} is used for two different specs")
            row["needed"] += quantity
        lines = []
        for ident, row in wanted.items():
            spec = row["spec"]
            same = {ident, *spec.get("component_ids", [])}
            owned = sum(item["quantity"] for item in inventory if item["component_id"] in same)
            short = max(0, row["needed"] - owned)
            lines.append({"id": ident, "label": spec["label"], "needed": row["needed"], "owned": min(owned, row["needed"]),
                          "to_buy": short + spec.get("spares", 0) if short else 0, "origin": row["origin"], "spec": spec})
        saved = {"schema": LIST_SCHEMA, "project": project, "made_at": self._now(), "lines": lines, "no_spec": no_spec}
        with self._lock(".projects.lock"):
            plan = self._read(project, "cart-plan", PLAN_SCHEMA)
            self._write(self._path(project, "buy-list"), saved)
            if plan:   # keep prices and choices that still apply, and ask for a fresh cart check
                kept = {line["id"] for line in lines}
                plan.update(prices={key: seen for key, seen in plan["prices"].items() if key in kept},
                            listings=[row for row in plan["listings"] if row["line"] in kept], checked=None)
                self._write(self._path(project, "cart-plan"), plan)
        result = {**saved, "rules": self.rules()}
        if no_spec:
            result["next"] = ("No buy spec for " + ", ".join(no_spec) + ". Research each one and pass a buy_spec with it, "
                              "or ask the user to pick the part. Do not buy from the name alone.")
            result["template"] = self.specs.get("inmp441-module")
        return result

    @staticmethod
    def rules():
        return {"markets_in_order": list(MARKETS), "listing": f"Prefer {WELL_SOLD} or more sold. Accept {FEW_SOLD} or more with a "
                f"rating of {GOOD_RATING} or above. Pick from the middle of the prices of matching listings.", "never": NEVER}

    # ---- chosen listings

    def save_plan(self, project, prices=None, listings=None, cap_rm=None):
        """Save the prices seen, the chosen listings or the user's spending cap."""
        buy = self._need_list(project)
        lines = {line["id"]: line for line in buy["lines"]}
        with self._lock(".projects.lock"):
            plan = self._read(project, "cart-plan", PLAN_SCHEMA) or {
                "schema": PLAN_SCHEMA, "project": project, "prices": {}, "listings": [], "cap_rm": None, "checked": None}
            if prices is not None:
                if not isinstance(prices, dict) or not prices:
                    raise ValueError("prices must map a buy-list line to the RM prices seen for one piece")
                for ident, seen in prices.items():
                    if ident not in lines:
                        raise ValueError(f"Unknown buy-list line: {ident}. Lines: {', '.join(lines)}.")
                    if not isinstance(seen, list) or not seen or not all(_number(p, .01) for p in seen):
                        raise ValueError(f"prices.{ident} must list RM prices above zero, each for one piece")
                    plan["prices"][ident] = seen
            if cap_rm is not None:
                if not _number(cap_rm, .01):
                    raise ValueError("cap_rm must be an amount in RM")
                plan["cap_rm"] = cap_rm
            if listings is not None:
                plan["listings"] = self._listings(listings, lines)
            if prices is not None or listings is not None or cap_rm is not None:
                plan.update(saved_at=self._now(), checked=None)   # a changed plan needs a fresh cart check
                self._write(self._path(project, "cart-plan"), plan)
        return {**plan, **self._budget(buy, plan), "problems": self._line_problems(buy, plan), "never": NEVER}

    @staticmethod
    def _listings(listings, lines):
        if not isinstance(listings, list):
            raise ValueError("listings must be a list")
        rows = []
        for i, row in enumerate(listings):
            where = f"listings[{i}]"
            if not isinstance(row, dict) or row.get("line") not in lines:
                raise ValueError(f"{where}.line must be one of " + ", ".join(lines))
            row = {"pack_size": 1, **row}
            if not market_of(row.get("url")):
                raise ValueError(f"{where}.url must be an https listing on " + ", ".join(MARKETS))
            if not _text(row.get("shop")) or not _text(row.get("seller_location")):
                raise ValueError(f"{where} needs a shop and seller_location")
            if not isinstance(row.get("variant", ""), str):
                raise ValueError(f"{where}.variant must be text")
            if not _count(row.get("quantity")) or not _count(row["pack_size"]):
                raise ValueError(f"{where} needs a whole-number quantity and pack_size")
            if not _number(row.get("price_rm"), .01):
                raise ValueError(f"{where}.price_rm must be the price of one pack in RM")
            if any(not isinstance(row.get(key, False), bool) for key in ("imported", "tax_included")):
                raise ValueError(f"{where}.imported and tax_included must be true or false")
            rows.append(row)
        keys = [_listing_key(row) for row in rows]
        if len(set(keys)) != len(keys):
            raise ValueError("The same listing and variant appears twice. Use one row with the full quantity.")
        return rows

    @staticmethod
    def _budget(buy, plan):
        """Estimate from the middle price seen for each line. No estimate until every line to buy has a price."""
        buying = [line for line in buy["lines"] if line["to_buy"]]
        missing = [line["id"] for line in buying if not plan["prices"].get(line["id"])]
        estimate = None if missing else round(sum(median(plan["prices"][line["id"]]) * line["to_buy"] for line in buying), 2)
        by_user = plan["cap_rm"] is not None
        cap = plan["cap_rm"] if by_user else None if estimate is None else round(estimate * HEADROOM, 2)
        return {"estimate_rm": estimate, "cap_rm": cap, "cap_set_by": "user" if by_user else "estimate plus 20%",
                "needs_prices": missing}

    @staticmethod
    def _line_problems(buy, plan):
        problems = {}
        for line in buy["lines"]:
            rows = [row for row in plan["listings"] if row["line"] == line["id"]]
            found = [text for row in rows for text in listing_problems(row, line["spec"], plan["prices"].get(line["id"], []))]
            pieces = sum(row["quantity"] * row["pack_size"] for row in rows)
            if pieces < line["to_buy"]:
                found.append(f"{pieces} of {line['to_buy']} chosen.")
            if rows and not line["to_buy"]:
                found.append("The user already owns enough of this.")
            if found:
                problems[line["id"]] = found
        return problems

    # ---- the cart, as read back from the shop

    def cart_check(self, project, cart):
        """Compare the cart read back from the shop with the chosen listings, the buy list and the cap."""
        buy = self._need_list(project)
        if not isinstance(cart, list):
            raise ValueError("cart must list every row read back from the shop's cart")
        for i, row in enumerate(cart):
            if (not isinstance(row, dict) or not market_of(row.get("url")) or not _count(row.get("quantity"))
                    or not _number(row.get("price_rm"), .01) or not isinstance(row.get("variant", ""), str)):
                raise ValueError(f"cart[{i}] needs the https url, variant, quantity and price_rm shown in the cart")
        with self._lock(".projects.lock"):
            plan = self._read(project, "cart-plan", PLAN_SCHEMA)
            if plan is None:
                raise ValueError("Save the chosen listings first with my_parts/sourcing.")
            found = [f"{ident}: {text}" for ident, texts in self._line_problems(buy, plan).items() for text in texts]
            found += [f"{name}: no buy spec, so it is not in the cart." for name in buy["no_spec"]]
            seen = {}
            for row in cart:
                seen.setdefault(_listing_key(row), []).append(row)
            total, in_cart = 0, {}
            for listing in plan["listings"]:
                rows = seen.pop(_listing_key(listing), [])
                name = f"{listing['line']} ({listing['shop']})"
                count = sum(row["quantity"] for row in rows)
                if not rows:
                    found.append(f"{name}: not in the cart with the chosen variant.")
                    continue
                if count != listing["quantity"]:
                    found.append(f"{name}: the cart has {count}, the plan says {listing['quantity']}.")
                if any(row["price_rm"] > listing["price_rm"] + .005 for row in rows):
                    found.append(f"{name}: the price went up from RM {listing['price_rm']:.2f}.")
                total += sum(_row_cost({**listing, "quantity": row["quantity"], "price_rm": row["price_rm"]}) for row in rows)
                in_cart[listing["line"]] = in_cart.get(listing["line"], 0) + count * listing["pack_size"]
            budget = self._budget(buy, plan)
            total = round(total, 2)
            if budget["cap_rm"] is None:
                found.append("There is no spending cap yet. Save the prices seen for: " + ", ".join(budget["needs_prices"]) + ".")
            elif total > budget["cap_rm"]:
                found.append(f"RM {total:.2f} is over the cap of RM {budget['cap_rm']:.2f}. Ask the user before raising it.")
            status = "FAIL" if found else "PASS"
            plan["checked"] = {"status": status, "at": self._now(), "total_rm": total, "in_cart": in_cart}
            self._write(self._path(project, "cart-plan"), plan)
        result = {"project": project, "status": status, "problems": found, "total_rm": total, **budget,
                  "not_included": "Shipping and vouchers are not in this total.",
                  "other_items": [{"url": row["url"], "quantity": row["quantity"]} for rows in seen.values() for row in rows],
                  "never": NEVER}
        if result["other_items"]:
            result["other_items_note"] = "These were not chosen for this build. Leave them alone and tell the user."
        return result

    # ---- the guide's parts page

    def panel(self, project):
        """Owned, in the cart and still to buy, for the parts page. None until there is a buy list."""
        buy = self._read(project, "buy-list", LIST_SCHEMA)
        if buy is None:
            return None
        plan = self._read(project, "cart-plan", PLAN_SCHEMA) or {"listings": [], "checked": None}
        checked = plan["checked"] or {"in_cart": {}, "total_rm": 0, "status": ""}
        rows = []
        for line in buy["lines"]:
            carted = min(checked["in_cart"].get(line["id"], 0), line["to_buy"])
            rows.append({"label": line["label"], "needed": line["needed"], "owned": line["owned"], "in_cart": carted,
                         "to_buy": line["to_buy"] - carted})
        rows += [{"label": name, "needed": None, "owned": 0, "in_cart": 0, "to_buy": None} for name in buy["no_spec"]]
        imported = any(row.get("imported") for row in plan["listings"] if row["line"] in checked["in_cart"])
        return {"rows": rows, "total_rm": checked["total_rm"], "cart_status": checked["status"],
                "note": "Includes 10% import tax where the shop has not added it. Parts from abroad take longer." if imported else ""}
