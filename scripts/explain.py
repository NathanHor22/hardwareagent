"""Why-cards: plain reasons and metaphors for checks, rules and concepts.

Every physics result and guide step can carry a card so the chat (and the 3D guide's "Why?" panel)
can say *why* something works or fails, plainly or as a metaphor with an explicit mapping table.
Content lives in data/explanations.json; this module resolves topics and fits a card to a verdict.
"""

from __future__ import annotations

import json
import re
from pathlib import Path


STOP = {"why", "what", "how", "can", "cant", "can't", "t", "i", "just", "a", "an", "the", "do", "does", "is", "are", "to", "of",
        "and", "or", "my", "it", "this", "that", "we", "you", "need", "must", "in", "on", "for", "with", "be", "so", "not", "s"}


class Explainer:
    def __init__(self, root):
        path = Path(root) / "data" / "explanations.json"
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"cards": {}}
        self.cards = data["cards"]
        self.aliases = {k.lower(): v for k, v in data.get("aliases", {}).items()}
        bad = [a for a, t in self.aliases.items() if t not in self.cards]
        if bad:
            raise ValueError(f"explanations.json aliases point at missing cards: {bad}")

    def resolve(self, topic):
        t = str(topic or "").strip().lower()
        if t in self.cards:
            return t
        if t in self.aliases:
            return self.aliases[t]
        padded = f" {re.sub(r'[^a-z0-9.²-]+', ' ', t)} "
        hits = [a for a in self.aliases if f" {a} " in padded]
        if hits:  # a known phrase anywhere in the question wins, longest first
            return self.aliases[max(hits, key=len)]
        words = set(re.split(r"[^a-z0-9²]+", t)) - {""} - STOP
        best, score = None, 0
        for key, card in self.cards.items():
            hay = set(re.split(r"[^a-z0-9²]+", (key.replace("_", " ") + " " + card["question"]).lower())) - STOP
            s = len(words & hay)
            if s > score:
                best, score = key, s
        return best if score >= 2 or (score == 1 and len(words) == 1) else None

    def card(self, topic, style="both", outcome=""):
        key = self.resolve(topic)
        if not key:
            return {"topic": topic, "found": False, "available": sorted(self.cards),
                    "instruction": "No card yet: explain from the tool results and sheets only, and say it is a general explanation."}
        c = self.cards[key]
        out = {"topic": key, "found": True, "question": c["question"]}
        if style in ("plain", "both"):
            out["plain"] = c["plain"]
        if style in ("metaphor", "both"):
            out["metaphor"], out["mapping"] = c["metaphor"], c.get("mapping", [])
        if outcome in ("", "works"):
            out["works"] = c.get("works")
        if outcome in ("", "fails"):
            out["fails"] = c.get("fails")
        if c.get("mixups"):
            out["mixups"] = c["mixups"]
        out["metaphor_note"] = "Metaphors explain the idea, not the numbers: numbers come only from sheets and tools."
        return out

    def for_result(self, check, result):
        """Short card attached to a physics result, focused on why it passed or failed."""
        key = self.resolve(check)
        if not key:
            return None
        verdicts = result.get("verdicts") or []
        failed = [v["check"] for v in verdicts if isinstance(v, dict) and v.get("pass") is False]
        outcome = "fails" if failed else "works" if verdicts and all(v.get("pass") is True for v in verdicts) else "info"
        c = self.cards[key]
        because = c.get("works") if not verdicts else c.get(outcome)
        return {"topic": key, "plain": c["plain"], "metaphor": c["metaphor"], "mapping": c.get("mapping", []),
                "outcome": outcome, "because": because, "failed_verdicts": failed}

    def fill_steps(self, spec):
        """Resolve step.why_topic into step.why (plain, metaphor, mapping, works, fails) for the guide's Why? panel."""
        spec = json.loads(json.dumps(spec))
        missing = []
        for i, step in enumerate(spec.get("steps", [])):
            topic = step.get("why_topic")
            if topic and not step.get("why"):
                key = self.resolve(topic)
                if not key:
                    missing.append({"step": i + 1, "why_topic": topic})
                    continue
                c = self.cards[key]
                step["why"] = {k: c.get(k) for k in ("plain", "metaphor", "mapping", "works", "fails")}
        return spec, missing
