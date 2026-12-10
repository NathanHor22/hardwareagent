"""Dependency-free component retrieval and bench memory for the Hardware Agent skill.

The chat host supplies the model, web research, image understanding and voice.
Optional webcam snapshots use the camera adapter only when explicitly enabled.
This module does not call an LLM or operate EasyEDA. Use mcp_server.py to expose
the operations and actual snapshot image content with the official SDK.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing, contextmanager
from copy import deepcopy
from datetime import date, datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from urllib.parse import urlparse
import uuid
from engineering import EngineeringLibrary, calculate_design
import sheets as part_sheets
import assembly_guide
import mechanics
import physics_ledger
import citations
import explain
from bench_camera import BenchCamera
from bench_session import BenchSession
from device_knowledge import RETRIEVAL_STATES, evidence_summary, validate_finished_device, device_guide

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.19.0"
ENTITY_TYPES = {"exact_part", "family", "module", "development_board"}
EVIDENCE_LEVELS = {"manufacturer_documented", "supplier_documented"}


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, value):
    """Atomic replacement; never leave half a state file on interruption."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".hardware-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def _guide_spec(spec, spec_file):
    if spec_file:
        if spec is not None:
            raise ValueError("Pass either spec or spec_file.")
        return read_json(Path(spec_file))
    return deepcopy(spec)


def _build_project(project, spec):
    embedded = spec.get("project") if isinstance(spec, dict) else None
    return str(project or embedded or "default")


def _part_to_gate(item):
    if isinstance(item, str):
        return {"part": item, "category": "generic", "purpose": ""}
    name = next((item[key] for key in ("part", "part_number", "name", "label", "model", "id") if item.get(key)), "")
    return {"part": name, "category": item.get("category") or "generic",
            "purpose": item.get("purpose") or item.get("role") or ""}


def _concept_parts_to_gate(bom, parts):
    import parts3d

    items = bom or parts
    entries = parts3d.registry() if any(isinstance(item, dict) and item.get("model") for item in items) else {}
    result = []
    for part in items:
        if isinstance(part, str):
            result.append(_part_to_gate(part))
            continue
        if part.get("qty", 1) == 0:
            continue
        metadata = parts3d.part_metadata(part, entries)
        exact = entries.get(part.get("model"), {}).get("label")
        result.append(_part_to_gate({
            **part, "label": exact or metadata["label"], "category": metadata["category"],
            "purpose": part.get("purpose") or part.get("role") or metadata["label"] or part.get("part") or part.get("name"),
        }))
    return result


def _main_models_below_lod(spec, models, lod):
    import mates

    return {part["id"]: lod[part["id"]] for part in spec["parts"] if lod[part["id"]] < 2
            and mates.requires_detailed_model(part, models.get(mates.model_key(part), {}))}


def normalize(value):
    return unicodedata.normalize("NFKC", str(value)).casefold()


def valid_url(url):
    if not isinstance(url, str):
        return False
    parsed = urlparse(url)
    return parsed.scheme in {"https", "http"} and bool(parsed.netloc) and not parsed.username


def source_errors(sources, context):
    errors = []
    if not isinstance(sources, list) or not sources:
        return [f"{context}: at least one source is required"]
    for source in sources:
        if not isinstance(source, dict):
            errors.append(f"{context}: source must be an object")
            continue
        if not valid_url(source.get("url")):
            errors.append(f"{context}: invalid source URL")
        if not source.get("title") or not source.get("kind"):
            errors.append(f"{context}: source title and kind are required")
        if not isinstance(source.get("supports"), list) or not source.get("supports"):
            errors.append(f"{context}: source must identify the claims it supports")
        if source.get('retrieval_status') is not None and (not isinstance(source['retrieval_status'], str) or source['retrieval_status'] not in RETRIEVAL_STATES):
            errors.append(f"{context}: unsupported source retrieval_status")
        try:
            date.fromisoformat(source.get("accessed_on", ""))
        except (TypeError, ValueError):
            errors.append(f"{context}: invalid source accessed_on date")
    return errors


def validate_catalog(document, context="catalogue"):
    errors = []
    if not isinstance(document, dict):
        return [f"{context}: expected an object"]
    if document.get("schema_version") != 1:
        errors.append(f"{context}: schema_version must be 1")
    if not document.get("domain"):
        errors.append(f"{context}: domain is required")
    try:
        date.fromisoformat(document.get("reviewed_on", ""))
    except (TypeError, ValueError):
        errors.append(f"{context}: reviewed_on must be an ISO date")
    components = document.get("components")
    if not isinstance(components, list) or not components:
        return errors + [f"{context}: components must be a nonempty list"]
    seen = set()
    for item in components:
        if not isinstance(item, dict):
            errors.append(f"{context}: component must be an object")
            continue
        ident = item.get("id", "")
        label = f"{context}/{ident or '<missing-id>'}"
        if not isinstance(ident, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", ident):
            errors.append(f"{label}: invalid id")
        if ident in seen:
            errors.append(f"{label}: duplicate id")
        seen.add(ident)
        for field in ("name", "manufacturer", "category", "description", "package_notes"):
            if not isinstance(item.get(field), str) or not item.get(field):
                errors.append(f"{label}: {field} must be a nonempty string")
        for field in ("aliases", "ecosystem_tags", "interfaces"):
            if not isinstance(item.get(field), list) or any(not isinstance(x, str) for x in item.get(field, [])):
                errors.append(f"{label}: {field} must be a string list")
        if item.get("entity_type") not in ENTITY_TYPES:
            errors.append(f"{label}: unsupported entity_type")
        if item.get("evidence_level") not in EVIDENCE_LEVELS:
            errors.append(f"{label}: unsupported evidence_level")
        if not isinstance(item.get("specs"), dict):
            errors.append(f"{label}: specs must be an object")
        sourcing = item.get("sourcing", {})
        if not isinstance(sourcing, dict):
            errors.append(f"{label}: sourcing must be an object")
        else:
            for field in ("channels", "search_terms"):
                if not isinstance(sourcing.get(field), list):
                    errors.append(f"{label}: sourcing.{field} must be a list")
            if sourcing.get("availability") != "not_checked" and not sourcing.get("checked_on"):
                errors.append(f"{label}: availability assertions require checked_on")
        connections = item.get("connections", {})
        if not isinstance(connections, dict):
            errors.append(f"{label}: connections must be an object")
        else:
            for field in ("summary", "required_external_parts", "pitfalls"):
                if not isinstance(connections.get(field), list):
                    errors.append(f"{label}: connections.{field} must be a list")
            if connections.get("pinout_status") != "datasheet_required":
                errors.append(f"{label}: this schema requires exact pin validation before wiring")
        identification = item.get("identification", {})
        if not isinstance(identification, dict) or identification.get("requires_confirmation") is not True:
            errors.append(f"{label}: visual identity must require confirmation")
        errors.extend(source_errors(item.get("sources"), label))
        errors.extend(f'{label}: {error}' for error in validate_finished_device(item, valid_url))
    patterns = document.get("connection_patterns", [])
    if not isinstance(patterns, list):
        errors.append(f"{context}: connection_patterns must be a list")
    else:
        pattern_ids = set()
        for pattern in patterns:
            if not isinstance(pattern, dict):
                errors.append(f"{context}: connection pattern must be an object")
                continue
            ident = pattern.get("id", "")
            label = f"{context}/pattern/{ident}"
            if not isinstance(ident, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", ident):
                errors.append(f"{label}: invalid id")
            if ident in pattern_ids:
                errors.append(f"{label}: duplicate pattern id")
            pattern_ids.add(ident)
            if not pattern.get("title"):
                errors.append(f"{label}: title is required")
            for field in ("applies_to", "prerequisites", "connections", "checks", "pitfalls"):
                if not isinstance(pattern.get(field), list):
                    errors.append(f"{label}: {field} must be a list")
            for wire in pattern.get("connections", []):
                if not isinstance(wire, dict) or not wire.get("from") or not wire.get("to"):
                    errors.append(f"{label}: connection requires from/to")
            errors.extend(source_errors(pattern.get("sources"), label))
    return errors


class HardwareAgent:
    def __init__(self, root=ROOT, state_dir=None):
        self.root = Path(root).resolve()
        self.state_dir = Path(state_dir or os.environ.get("HARDWARE_AGENT_STATE", Path.cwd() / "work" / "hardware-agent-state")).resolve()
        self.components = {}
        self.patterns = {}
        self.documents = []
        self.errors = []
        for path in sorted((self.root / "data").glob("*.json")):
            doc = read_json(path)
            if not isinstance(doc, dict) or "components" not in doc:
                continue
            self.documents.append((path, doc))
            doc_errors = validate_catalog(doc, path.name)
            self.errors.extend(doc_errors)
            if doc_errors:
                continue
            for item in doc.get("components", []):
                if item["id"] in self.components:
                    self.errors.append(f"duplicate component id across files: {item['id']}")
                self.components[item["id"]] = item
            for pattern in doc.get("connection_patterns", []):
                if pattern["id"] in self.patterns:
                    self.errors.append(f"duplicate pattern id across files: {pattern['id']}")
                self.patterns[pattern["id"]] = pattern
        if not self.documents:
            self.errors.append("No component catalogue documents found")
        for pattern in self.patterns.values():
            for ident in pattern.get("applies_to", []):
                if ident not in self.components:
                    self.errors.append(f"pattern {pattern['id']} references missing component {ident}")
        self.registry = self._optional("source-registry.json", {"sources": []})
        self.taxonomy = self._optional("taxonomy.json", {"categories": []})
        self.recipes = self._optional("build-recipes.json", {"recipes": []})
        self.catalog_audit = self._optional('catalog-audit.json', {'checks':[]})
        self.engineering = EngineeringLibrary(self.root)
        self.errors.extend(self.engineering.errors)
        self.sheets = part_sheets.SheetStore(self.root, self.state_dir / "sheets")
        self.errors.extend(self.sheets.errors)
        self.physics = physics_ledger.PhysicsLedger(self.state_dir)
        self.explainer = explain.Explainer(self.root)
        self.camera = BenchCamera(self.state_dir)
        self.bench_sessions = BenchSession(self.state_dir, lock_factory=self._directory_lock)
        self._buffered_camera = None
        self._buffer_init_lock = threading.Lock()
        self._camera_start_lock = threading.Lock()
        self._camera_lifecycle_lock = threading.RLock()
        self._camera_session_id = None

    def _optional(self, name, default):
        path = self.root / "data" / name
        return read_json(path) if path.exists() else default

    def _require_valid(self):
        if self.errors:
            raise ValueError("Catalogue validation failed: " + "; ".join(self.errors[:8]))

    def stats(self):
        urls = {s["url"] for c in self.components.values() for s in c.get("sources", [])}
        urls.update(s["url"] for p in self.patterns.values() for s in p.get("sources", []))
        engineering_urls = {s["url"] for collection in (self.engineering.blocks,self.engineering.checklists)
                            for item in collection.values() for s in item.get("sources",[]) if isinstance(s,dict) and s.get("url")}
        engineering_urls.update(url for b in self.engineering.boards.values() for url in b.get("source_urls",[]))
        return {
            "version": VERSION, "display_name":"Sunday", "components": len(self.components),
            "connection_patterns": len(self.patterns), "build_recipes": len(self.recipes["recipes"]),
            "unique_component_and_connection_sources": len(urls),
            "unique_engineering_source_links": len(engineering_urls),
            "unique_all_data_source_links": len(urls | engineering_urls),
            "source_directory_entries": len(self.registry["sources"]),
            "by_category": dict(sorted(Counter(c["category"] for c in self.components.values()).items())),
            "by_entity_type": dict(Counter(c["entity_type"] for c in self.components.values())),
            "by_evidence_level": dict(Counter(c["evidence_level"] for c in self.components.values())),
            "manufacturers": sorted({c["manufacturer"] for c in self.components.values()}),
            "review_dates": sorted({doc["reviewed_on"] for _, doc in self.documents}),
            "engineering": {"circuit_blocks": len(self.engineering.blocks), "board_profiles": len(self.engineering.boards),
                            "engineering_checklists": len(self.engineering.checklists),
                            "physical_gpio_profile_entries": sum(len(b["pins"]) for b in self.engineering.boards.values())},
            "part_sheets": {"sheets": len(self.sheets.sheets), "fingerprint": self.sheets.fingerprint,
                            "rules": len(part_sheets.RULES),
                            "values": sum(c["values"] for c in self.sheets.coverage.values()),
                            "unknown_values": sum(c["unknown"] for c in self.sheets.coverage.values())},
            "validation_errors": self.errors,
            "finished_device_guides":sum(bool(c.get('finished_device')) for c in self.components.values()),
            "evidence":{'provisional_source_access_records':sum(evidence_summary(c,self.catalog_audit)['provisional'] for c in self.components.values()),
                        'audit_scope':self.catalog_audit.get('scope','not audited'),
                        'exhaustive_factual_verification':False},
            "capabilities": {"local_retrieval": True, "inventory_and_project_memory": True,
                             "live_web_search": False, "camera_capture": True,
                             "camera_adapter_configured": os.environ.get("HARDWARE_AGENT_CAMERA_ENABLED") == "1",
                             "camera_authorization_required": True,
                             "continuous_video": False, "host_vision_required": True,
                             "bench_session_management": True, "background_scanning": False,
                             "opt_in_memory_camera_buffer":True, "multi_frame_inspection":True,
                             "automatic_background_model_analysis":False,
                             "host_voice_required": True, "image_recognition_model": False,
                             "easyeda_control": False},
            "scope": "Researched seed library; full package pinouts, stock, and prices require current verification.",
        }

    @staticmethod
    def _score(query, item):
        q = normalize(query).strip()
        if not q:
            return 1
        label = normalize(" ".join(str(item.get(x, "")) for x in ("id", "name", "title", "manufacturer", "category")))
        aliases = normalize(" ".join(item.get("aliases", [])))
        body = normalize(json.dumps(item, ensure_ascii=False))
        tokens = re.findall(r"[a-z0-9]+(?:[-_.][a-z0-9]+)*|[\u3400-\u9fff]+", q)
        score = (100 if q in label else 0) + (70 if q in aliases else 0) + (12 if q in body else 0)
        stop = {"a", "an", "the", "for", "with", "and", "or", "to", "i", "need", "want", "me", "of", "in", "is", "build", "use"}
        for token in set(tokens) - stop:
            score += 15 if token in label else 8 if token in aliases else 2 if token in body else 0
        return score

    def search_components(self, query="", category="", manufacturer="", limit=10):
        self._require_valid()
        limit = self._limit(limit)
        pool = [c for c in self.components.values()
                if (not category or normalize(category) == normalize(c["category"]))
                and (not manufacturer or normalize(manufacturer) in normalize(c["manufacturer"]))]
        ranked = [(self._score(query, c), c) for c in pool]
        ranked = sorted((x for x in ranked if x[0] > 0), key=lambda x: (-x[0], x[1]["id"]))
        return {"query": query, "matches": len(ranked), "results": [
            {k: c[k] for k in ("id", "name", "manufacturer", "entity_type", "category", "description", "interfaces", "evidence_level")}
            | {"source_urls": [s["url"] for s in c["sources"]], "availability": c["sourcing"]["availability"],
               'evidence_summary':evidence_summary(c,self.catalog_audit),
               'finished_device_guide_available':bool(c.get('finished_device'))}
            for _, c in ranked[:limit]], "ranking": "Lexical relevance, not engineering suitability; fetch full records and verify requirements."}

    @staticmethod
    def _limit(limit):
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("limit must be an integer from 1 to 50")
        return limit

    def get_component(self, component_id):
        self._require_valid()
        if component_id not in self.components:
            raise ValueError(f"Unknown component id: {component_id}. Use search_components first.")
        item = self.components[component_id]
        return item | {'evidence_summary':evidence_summary(item,self.catalog_audit)}

    def search_finished_devices(self, query='', limit=10):
        self._require_valid()
        limit = self._limit(limit)
        ranked = sorted([(self._score(query,c),c) for c in self.components.values() if c.get('finished_device')],
                        key=lambda x:(-x[0],x[1]['id']))
        return {'query':query,'results':[{'id':c['id'],'name':c['name'],
                 'identity':c['finished_device']['identity'],'variant_checks':c['finished_device']['variant_checks'],
                 'evidence_summary':evidence_summary(c,self.catalog_audit)} for score,c in ranked if score>0][:limit],
                'status':'candidate_retrieval_only_not_image_identification',
                'next_step':'Confirm exact markings/revision, then get_device_guide. Do not infer identity from lexical score or appearance alone.'}

    def get_device_guide(self, component_id, workflow='overview'):
        return device_guide(self.get_component(component_id), workflow)

    def get_catalog_audit(self):
        return self.catalog_audit | {'exhaustive_factual_verification':False,
              'current_provisional_record_ids':[c['id'] for c in self.components.values() if evidence_summary(c,self.catalog_audit)['provisional']]}

    def compare_components(self, component_ids):
        if not isinstance(component_ids, list) or not 2 <= len(component_ids) <= 8:
            raise ValueError("Provide 2 to 8 component ids")
        return {"components": [self.get_component(x) for x in component_ids],
                "note": "These are sourced candidates, not pin-compatible substitutes or an automatic recommendation."}

    def find_connection_patterns(self, query="", component_id="", limit=8):
        self._require_valid()
        limit = self._limit(limit)
        if component_id:
            self.get_component(component_id)
        scored = [(self._score(query, p), p) for p in self.patterns.values()
                  if not component_id or component_id in p.get("applies_to", [])]
        results = [p for score, p in sorted(scored, key=lambda x: (-x[0], x[1]["id"])) if score > 0][:limit]
        return {"patterns": results, "status": "logical_templates_require_exact_pin_and_electrical_validation"}

    def find_build_recipes(self, query="", limit=5):
        self._require_valid()
        limit = self._limit(limit)
        ranked = sorted([(self._score(query, r), r) for r in self.recipes["recipes"]], key=lambda x: (-x[0], x[1]["id"]))
        return {"recipes": [r for score, r in ranked if score > 0][:limit],
                "status": "Architecture suggestions; not completed or tested designs."}

    def find_sources(self, query="", limit=10):
        limit = self._limit(limit)
        ranked = sorted([(self._score(query, s), s) for s in self.registry["sources"]], key=lambda x: (-x[0], x[1]["id"]))
        return {"sources": [s for score, s in ranked if score > 0][:limit],
                "note": "Source directory and access dates, not current inventory or authorization to scrape."}

    def research_component(self, query):
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query is required")
        return {
            "query": query,
            "cached_candidates": self.search_components(query, limit=5)["results"],
            "source_directory": self.find_sources(query, limit=8)["sources"],
            "queries": [f"{query} datasheet reference schematic manufacturer", f"{query} 数据手册 原厂 参考设计", f"{query} 立创商城 型号 封装", f"{query} 模块 原理图 引脚 定义 淘宝"],
            "capture_fields": ["full manufacturer part number and suffix", "IC/module/board revision", "recommended supply and signal levels", "pin and connector mapping", "support components and reference circuit", "SDK/driver and firmware compatibility", "dated listing, seller, stock, quantity break, and currency"],
            "status": "research_plan_only_no_live_search_performed",
        }

    @staticmethod
    def check_logic_connection(driver, receiver, common_ground_confirmed=None):
        """Evaluate only supplied static voltage limits; never claim circuit safety."""
        if not isinstance(driver, dict) or not isinstance(receiver, dict):
            raise ValueError("driver and receiver must be objects")
        checks = []
        def add(name, passed, detail):
            checks.append({"check": name, "status": "unknown" if passed is None else "pass" if passed else "fail", "detail": detail})
        def number(obj, key):
            value = obj.get(key)
            if value is None:
                return None
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError(f"{key} must be a finite number or omitted")
            return float(value)
        def compare(name, dkey, rkey, predicate):
            left, right = number(driver, dkey), number(receiver, rkey)
            add(name, None if left is None or right is None else predicate(left, right),
                {"driver_field": dkey, "driver_value_v": left, "receiver_field": rkey, "receiver_value_v": right})
        def ordered(obj, keys, label):
            known = [(key, number(obj, key)) for key in keys if obj.get(key) is not None]
            if any(left[1] > right[1] for left, right in zip(known, known[1:])):
                raise ValueError(f"Inconsistent {label} voltage contract; expected {' <= '.join(keys)}")
        ordered(driver, ["output_min_v", "vol_max_v", "voh_min_v", "output_max_v"], "driver")
        ordered(receiver, ["input_min_v", "vil_max_v", "vih_min_v", "input_max_v"], "receiver")
        if common_ground_confirmed is not None and type(common_ground_confirmed) is not bool:
            raise ValueError("common_ground_confirmed must be true, false, or omitted")
        compare("maximum_output_within_recommended_input", "output_max_v", "input_max_v", lambda a, b: a <= b)
        compare("minimum_output_within_recommended_input", "output_min_v", "input_min_v", lambda a, b: a >= b)
        compare("high_level_margin", "voh_min_v", "vih_min_v", lambda a, b: a >= b)
        compare("low_level_margin", "vol_max_v", "vil_max_v", lambda a, b: a <= b)
        add("common_signal_reference", common_ground_confirmed, "For directly coupled signals; isolated interfaces need separate analysis.")
        for name, obj in (("driver", driver), ("receiver", receiver)):
            evidence = obj.get("evidence_urls", [])
            add(f"{name}_evidence", None if not evidence else all(valid_url(url) for url in evidence),
                "URLs are provenance supplied by the caller; this function does not verify their contents.")
        statuses = {c["status"] for c in checks}
        status = "fails_supplied_static_checks" if "fail" in statuses else "incomplete" if "unknown" in statuses else "passes_supplied_static_checks"
        return {"status": status, "checks": checks,
                "not_checked": ["datasheet extraction correctness", "supply/temperature/load conditions", "power-off tolerance and injection current", "timing and slew", "source/sink current", "open-drain bus and pull-ups", "pin multiplexing", "complete circuit behavior"],
                "note": "Use recommended input limits, not absolute maximum ratings. This result is not a wiring approval."}

    @staticmethod
    def check_i2c_pullups(pullup_voltage_v, vol_max_v, sink_current_ma, bus_capacitance_pf, rise_time_ns, resistor_ohms=None):
        values = [pullup_voltage_v, vol_max_v, sink_current_ma, bus_capacitance_pf, rise_time_ns]
        if any(type(x) not in (int, float) or not math.isfinite(x) for x in values):
            raise ValueError("All inputs must be finite numbers")
        if min(pullup_voltage_v, sink_current_ma, bus_capacitance_pf, rise_time_ns) <= 0 or not 0 <= vol_max_v < pullup_voltage_v:
            raise ValueError("Positive inputs and 0 <= VOL < pull-up voltage are required")
        if resistor_ohms is not None and (type(resistor_ohms) not in (int, float) or not math.isfinite(resistor_ohms) or resistor_ohms <= 0):
            raise ValueError("resistor_ohms must be positive and finite")
        lower = (pullup_voltage_v - vol_max_v) / (sink_current_ma / 1000)
        upper = (rise_time_ns * 1e-9) / (0.8473 * bus_capacitance_pf * 1e-12)
        return {"r_min_ohms": round(lower, 3), "r_max_ohms": round(upper, 3), "feasible": lower <= upper,
                "chosen_resistor_within_range": None if resistor_ohms is None else lower <= resistor_ohms <= upper,
                "assumptions": "First-order RC rise time; use worst-case device sink capability, total bus capacitance and equivalent parallel pull-ups. Does not validate voltage translation or complete bus timing.",
                "sources": ["https://www.ti.com/lit/an/slva689/slva689.pdf", "https://www.nxp.com/docs/en/user-guide/UM10204.pdf"]}

    def _state(self):
        path = self.state_dir / "bench.json"
        return read_json(path) if path.exists() else {"schema_version": 1, "observations": [], "inventory": []}

    @contextmanager
    def _directory_lock(self, lock_name=".bench.lock"):
        """OS-released cross-process lock for one state transaction."""
        self.state_dir.mkdir(parents=True, exist_ok=True)
        lock_path = self.state_dir / lock_name
        with lock_path.open("a+b") as stream:
            stream.seek(0, os.SEEK_END)
            if stream.tell() == 0:
                stream.write(b"0")
                stream.flush()
            deadline = time.monotonic() + 8
            locked = False
            try:
                while not locked:
                    stream.seek(0)
                    try:
                        if os.name == "nt":
                            import msvcrt
                            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                        else:
                            import fcntl
                            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        locked = True
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise OSError(f"Bench state is busy: {self.state_dir}. Retry after the active writer finishes.")
                        time.sleep(0.02)
                yield
            finally:
                if locked:
                    stream.seek(0)
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

    @contextmanager
    def _bench_transaction(self):
        with self._directory_lock():
            state = self._state()
            yield state
            write_json(self.state_dir / "bench.json", state)

    @staticmethod
    def _now():
        return datetime.now(timezone.utc).isoformat()

    def record_observation(self, observation):
        if not isinstance(observation, dict) or not str(observation.get("description", "")).strip():
            raise ValueError("observation.description is required")
        if len(json.dumps(observation)) > 50000:
            raise ValueError("Observation is too large; store image files separately")
        candidates = observation.get("candidate_component_ids", [])
        if not isinstance(candidates, list):
            raise ValueError("candidate_component_ids must be a list")
        for ident in candidates:
            self.get_component(ident)
        item = {"id": uuid.uuid4().hex, "recorded_at": self._now(), "status": "unconfirmed",
                "description": observation["description"],
                "text_markings": observation.get("text_markings", []),
                "candidate_component_ids": candidates,
                "evidence_refs": observation.get("evidence_refs", []),
                "notes": observation.get("notes", "")}
        # Caller confidence or a suggested identity never promotes to inventory.
        with self._bench_transaction() as state:
            state["observations"].append(item)
        return item

    def confirm_inventory(self, observation_id, component_id, confirmation_note, quantity=1):
        self.get_component(component_id)
        if not isinstance(confirmation_note, str) or len(confirmation_note.strip()) < 8:
            raise ValueError("Describe the user's confirmation or matching label/document evidence")
        if type(quantity) is not int or quantity < 1 or quantity > 1000000:
            raise ValueError("quantity must be a positive integer at most 1000000")
        with self._bench_transaction() as state:
            observation = next((o for o in state["observations"] if o["id"] == observation_id), None)
            if observation is None:
                raise ValueError("Unknown observation id")
            if observation["status"] == "confirmed":
                existing = next(i for i in state["inventory"] if i["observation_id"] == observation_id)
                if existing["component_id"] != component_id or existing["quantity"] != quantity:
                    raise ValueError("Observation already confirmed differently; record a correction as a new observation")
                return existing
            item = {"id": uuid.uuid4().hex, "observation_id": observation_id, "component_id": component_id,
                    "quantity": quantity, "confirmation_note": confirmation_note, "confirmed_at": self._now(),
                    "status": "identity_confirmed_electrically_untested"}
            observation["status"] = "confirmed"
            state["inventory"].append(item)
        return item

    def list_inventory(self, include_observations=True):
        state = self._state()
        result = {"inventory": state["inventory"], "note": "Identity confirmation does not verify electrical condition or wiring."}
        if include_observations:
            result["unconfirmed_observations"] = [o for o in state["observations"] if o["status"] != "confirmed"]
        return result

    def save_project(self, project_id, project):
        if not isinstance(project_id, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", project_id):
            raise ValueError("project_id must be a lowercase hyphenated slug")
        if not isinstance(project, dict) or not project.get("requirements"):
            raise ValueError("project.requirements is required")
        if len(json.dumps(project)) > 200000:
            raise ValueError("Project is too large; link external design files")
        for ident in project.get("component_ids", []):
            self.get_component(ident)
        folder = self.state_dir / "projects" / project_id
        # Append-only revisions preserve previous decisions and unresolved items.
        with self._directory_lock(".projects.lock"):
            previous = [read_json(path) for path in folder.glob("*.json")]
            sequence = max((item.get("revision_sequence",0) for item in previous), default=0)+1
            revision = f"{sequence:08d}-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid.uuid4().hex[:6]
            item = {"project_id": project_id, "revision": revision, "revision_sequence":sequence, "saved_at": self._now(), "project": project}
            write_json(folder / f"{revision}.json", item)
        return {"project_id": project_id, "revision": revision, "path": str(folder / f"{revision}.json")}

    def get_project(self, project_id):
        if not isinstance(project_id, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", project_id):
            raise ValueError("Invalid project id")
        paths = sorted((self.state_dir / "projects" / project_id).glob("*.json"))
        if not paths:
            raise ValueError("Project not found")
        revisions = [read_json(path) for path in paths]
        return max(revisions,key=lambda item:(item.get("revision_sequence",0),item["saved_at"],item["revision"])) | {"revision_count": len(paths)}

    def import_catalog(self, path, name):
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
            raise ValueError("Import name must be a lowercase hyphenated slug")
        doc = read_json(Path(path))
        errors = validate_catalog(doc, str(path))
        if errors:
            raise ValueError("Import rejected: " + "; ".join(errors))
        new_ids = {x.get("id") for x in doc.get("components", [])}
        for ident in new_ids & self.components.keys():
            errors.append(f"Component id already exists: {ident}")
        all_ids = new_ids | self.components.keys()
        for p in doc.get("connection_patterns", []):
            if p["id"] in self.patterns:
                errors.append(f"Pattern id already exists: {p['id']}")
            for ident in p.get("applies_to", []):
                if ident not in all_ids:
                    errors.append(f"Unknown pattern component: {ident}")
        if errors:
            raise ValueError("Import rejected: " + "; ".join(errors))
        target = self.root / "data" / f"custom-{name}.json"
        if target.exists():
            raise ValueError("Import destination exists; choose a new name")
        write_json(target, doc)
        return {"path": str(target), "components_imported": len(doc["components"]),
                "content_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                "note": "Schema validation is not independent verification of the imported claims."}

    def list_board_profiles(self):
        self._require_valid()
        return self.engineering.list_board_profiles()

    def get_board_profile(self, board_id):
        self._require_valid()
        return self.engineering.get_board_profile(board_id)

    def plan_gpio(self, board_id, signals, reserved_gpios=None, preserve_resources=None, allow_special_pins=False):
        self._require_valid()
        return self.engineering.plan_gpio(board_id, signals, reserved_gpios, preserve_resources, allow_special_pins)

    def find_circuit_blocks(self, query="", limit=5):
        self._require_valid()
        return self.engineering.find_circuit_blocks(query, limit)

    def get_circuit_block(self, block_id):
        self._require_valid()
        return self.engineering.get_circuit_block(block_id)

    def instantiate_circuit_block(self, block_id, instance_id="block", channels=1, include_conditional_refs=None):
        self._require_valid()
        return self.engineering.instantiate_circuit_block(block_id, instance_id, channels, include_conditional_refs)

    def calculate_design(self, calculation, parameters):
        return calculate_design(calculation, parameters)

    def get_engineering_guide(self, topic):
        return self.engineering.get_engineering_guide(topic)

    def camera_status(self):
        status = self.camera.camera_status()
        status['adapter_enabled'] = status.pop('enabled')
        status['device_opened_by_this_call'] = status.pop('device_opened')
        status['physical_device_state'] = 'not_observed_by_status_call'
        return status | {'camera_authorization_required':True, 'authorization_command':'camera on',
                         'revoke_command':'camera off', 'note':'Adapter availability does not authorize camera access. Each runtime/session starts without consent.'}

    def setup_camera_support(self):
        """Install optional camera support in private state without opening or authorizing a device."""
        target = self.state_dir / "extras"
        command = ["uv", "pip", "install", "--target", str(target), "--python", sys.executable,
                   "-r", str(self.root / "requirements-camera.txt")]
        try:
            with self._directory_lock(".camera-extras.lock"):
                result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                                        errors="replace", timeout=300)
        except FileNotFoundError:
            return {"status": "INSTALL_FAILED", "detail": "Install uv and call setup_camera_support again."}
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"status": "INSTALL_FAILED", "detail": str(exc)}
        if result.returncode:
            return {"status": "INSTALL_FAILED", "detail": (result.stderr or result.stdout).strip()[-2000:]}
        self.camera.add_extras_path()
        return {"status": "INSTALLED", "path": str(target), "adapter_enabled": self.camera.camera_status()["enabled"],
                "detail": "Camera support installed. Camera access still requires explicit Camera on for each session."}

    def list_cameras(self, session_id, max_index=2):
        session = self.bench_sessions.authorize_camera_access(session_id)
        def still_authorized():
            self._check_camera_authorization(session)
        result = self.camera.list_cameras(max_index, before_capture=still_authorized)
        self._check_camera_authorization(session)
        return result

    def _check_camera_authorization(self, expected):
        current = self.bench_sessions.get_session(expected['session_id'])
        if (not current['camera_authorized'] or current['privacy_version'] != expected['privacy_version']
                or current['mode_version'] != expected['mode_version']):
            raise ValueError('Camera authorization changed or expired; no new image is returned. Say camera on again when needed.')
        return current

    def capture_bench(self, session_id, camera_index, width=1280, height=720):
        session = self.bench_sessions.authorize_camera_access(session_id)
        if session['camera_index'] is not None and session['camera_index'] != camera_index:
            raise ValueError('This session selected another camera; select the new device and explicitly authorize camera on again.')
        result = self.camera.capture_bench(camera_index, width, height)
        self._check_camera_authorization(session)
        return result

    def crop_bench(self, capture_id, left, top, right, bottom):
        return self.camera.crop_bench(capture_id, left, top, right, bottom)

    def get_bench_capture(self, capture_id):
        return self.camera.get_capture(capture_id)

    def begin_bench_session(self, project_id=None, idle_timeout_seconds=300):
        return self.bench_sessions.begin_session(project_id, idle_timeout_seconds)

    def get_bench_session(self, session_id):
        return self.bench_sessions.get_session(session_id)

    def camera_control(self, session_id, command):
        session = self.bench_sessions.camera_control(session_id, command)
        if not session['camera_authorized']:
            self._stop_buffer_for(session_id, 'camera_off')
        return session

    def _buffer(self):
        with self._buffer_init_lock:
            if self._buffered_camera is None:
                from buffer_camera import BufferedBenchCamera
                self._buffered_camera = BufferedBenchCamera(self.state_dir)
        return self._buffered_camera

    def buffered_camera_status(self):
        if self._buffered_camera is None:
            return {'active':False, 'device_opened_by_this_call':False,
                    'buffer_frames':0, 'memory_bytes':0, 'continuous_model_awareness':False}
        return self._buffered_camera.status() | {'device_opened_by_this_call':False,
                                                'continuous_model_awareness':False}

    def _stop_buffer_for(self, session_id, reason):
        if self._buffered_camera is not None:
            if self._buffered_camera.matches_session(session_id):
                return self._buffered_camera.stop(reason=reason)

    def close(self):
        if self._buffered_camera is not None:
            self._buffered_camera.stop(reason='controller_closed')

    def start_camera_session(self, command, camera_index=0, project_id=None,
                             idle_timeout_seconds=300, width=1280, height=720,
                             buffer_seconds=7, fps=3, cue=True):
        """One setup call only after the actual human says Camera on.

        This deliberately opens the webcam; unlike camera_control it starts
        an explicitly requested memory buffer. App approval remains separate.
        """
        with self._camera_start_lock:
            return self._start_camera_session(command, camera_index, project_id, idle_timeout_seconds,
                                               width, height, buffer_seconds, fps, cue)

    def _start_camera_session(self, command, camera_index, project_id, idle_timeout_seconds,
                              width, height, buffer_seconds, fps, cue):
        if not isinstance(command,str) or ' '.join(command.casefold().split()) != 'camera on':
            raise ValueError('Starting the camera session requires the actual explicit Camera on command.')
        buffer = self._buffer()
        with self._camera_lifecycle_lock:
            status = buffer.cached_status()
            if status.get('active'):
                raise ValueError('A camera session is already active in this controller; inspect it or explicitly turn it off first.')
            if self._camera_session_id:
                self.bench_sessions.camera_control(self._camera_session_id, 'camera off')
            session = self.bench_sessions.begin_session(project_id, idle_timeout_seconds)
            ident = session['session_id']
            self._camera_session_id = ident
            self.bench_sessions.set_mode(ident, 'identify', camera_index, project_id)
            self.bench_sessions.camera_control(ident, 'camera on')
            authorized = self.bench_sessions.authorize_inspection(ident)
        try:
            camera = buffer.start(authorized, width=width, height=height,
                         buffer_seconds=buffer_seconds, fps=fps, cue=cue)
            current = self._check_camera_authorization(authorized)
            return {'session':current, 'camera':camera,
                    'status':'camera_session_started_no_model_inspection_yet',
                    'continuous_model_awareness':False,
                    'note':'Only the local camera buffer is running. The host must call inspect_camera_session to obtain and interpret images.'}
        except Exception:
            self.bench_sessions.camera_control(ident, 'camera off')
            self._stop_buffer_for(ident, 'start_failed')
            raise

    def stop_camera_session(self, command='camera off'):
        """Stop this controller's pending/current session without knowing its ID."""
        if not isinstance(command,str) or ' '.join(command.casefold().split()) != 'camera off':
            raise ValueError('command must be exactly camera off')
        with self._camera_lifecycle_lock:
            ident = self._camera_session_id
            if ident is None and self._buffered_camera is not None:
                ident = self._buffered_camera.cached_status().get('session_id')
            session = self.bench_sessions.camera_control(ident, 'camera off') if ident else None
            if self._buffered_camera is not None:
                camera = self._buffered_camera.stop(reason='explicit_camera_off')
            else:
                camera = {'active':False,'buffer_frames':0,'memory_bytes':0}
        return {'session':session,'camera':camera,'camera_authorized':False,
                'device_opened_by_this_call':False,
                'note':'Camera access is revoked; buffered acquisition is stopped and temporary frame memory is cleared. Previously delivered or explicitly saved evidence is separate.'}

    def inspect_camera_session(self, session_id, duration_seconds=2, max_frames=3, lookback_seconds=3):
        session = self.bench_sessions.authorize_inspection(session_id)
        status = self.buffered_camera_status()
        if not status.get('active') or status.get('session_id') != session_id:
            raise ValueError('No active camera buffer for this session. A new explicit Camera on command must start_camera_session; a look request cannot re-arm it.')
        if type(lookback_seconds) not in (int,float) or not math.isfinite(lookback_seconds) or not 0<=lookback_seconds<=7:
            raise ValueError('lookback_seconds must be finite and between 0 and 7')
        actual_lookback = min(lookback_seconds, status.get('buffer_seconds',7))
        scan = self._buffer().inspect(session, duration_seconds=duration_seconds,
                                      max_frames=max_frames, lookback_seconds=actual_lookback)
        current = self._check_camera_authorization(session)
        frames = scan.get('frames', [])
        if not frames:
            raise ValueError('The buffered inspection returned no image; do not describe the bench.')
        if sum(len(p['jpeg_bytes']) for p in frames) > 8 * 1024 * 1024:
            raise ValueError('Selected frames exceed the total 8 MiB delivery limit; use fewer or smaller frames.')
        captures = []
        try:
            for packet in frames:
                self._check_camera_authorization(session)
                captures.append(self.camera._store(packet['jpeg_bytes'], packet['metadata']))
            current = self._check_camera_authorization(session)
        except Exception:
            self.discard_inspection_captures(captures)
            raise
        return {k:v for k,v in scan.items() if k != 'frames'} | {
            'session':current, 'captures':captures,
            'requested_lookback_seconds':lookback_seconds, 'effective_lookback_seconds':actual_lookback,
            'inspection_status':'selected_frames_obtained_requires_host_vision',
            'note':'Only selected inspection frames are saved as evidence. Buffer frames otherwise remain in memory. A capture cue is not confirmation of board identity, pin choice or electrical continuity.'}

    def discard_inspection_captures(self, captures):
        """Remove only generated captures from a failed, unreturned inspection."""
        for capture in captures:
            for path in self.camera._paths(capture['capture_id']):
                if path.parent != self.camera.camera_dir:
                    raise ValueError('Refusing to remove a capture outside the camera state directory')
                path.unlink(missing_ok=True)

    def set_bench_mode(self, session_id, mode, camera_index=None, project_id=None):
        session = self.bench_sessions.set_mode(session_id, mode, camera_index, project_id)
        if not session['camera_authorized']:
            self._stop_buffer_for(session_id, 'phase_or_device_changed')
        if session.get('capture_on_transition'):
            return self.inspect_bench_session(session_id)
        return {'session': session, 'inspection_status': 'not_requested_by_transition', 'capture': None}

    def inspect_bench_session(self, session_id):
        status = self.buffered_camera_status()
        if status.get('active') and status.get('session_id') == session_id:
            result = self.inspect_camera_session(session_id, duration_seconds=2, max_frames=1, lookback_seconds=1)
            return {'session':result['session'], 'inspection_status':'snapshot_obtained_requires_host_vision',
                    'capture':result['captures'][0]}
        session = self.bench_sessions.authorize_inspection(session_id)
        try:
            capture = self.camera.capture_bench(session['camera_index'])
        except (ValueError, OSError) as error:
            return {'session': self.bench_sessions.get_session(session_id), 'inspection_status':'camera_unavailable',
                    'capture':None, 'camera_error':str(error),
                    'note':'No image was obtained; do not describe the table or claim inspection.'}
        current = self.bench_sessions.get_session(session_id)
        if (not current['camera_required'] or not current['camera_authorized']
                or current['privacy_version'] != session['privacy_version']
                or current['mode_version'] != session['mode_version']
                or current['camera_index'] != session['camera_index']):
            return {'session':current, 'inspection_status':'discarded_after_session_change', 'capture':None,
                    'note':'The session paused, expired, stopped or changed during capture. No image is returned for inspection.'}
        return {'session':current, 'inspection_status':'snapshot_obtained_requires_host_vision', 'capture':capture}

    # ---- sourced part sheets, rules and designers (scripts/sheets.py)

    def list_part_sheets(self, category=""):
        return {"sheets": self.sheets.list(category), "fingerprint": self.sheets.fingerprint,
                "labels": list(part_sheets.LABELS)}

    def get_part_sheet(self, sheet_id, section=""):
        node = self.sheets.node(sheet_id, section) if section else self.sheets.require(sheet_id)
        return {"sheet": sheet_id, "section": section or "all", "content": node,
                "sources": self.sheets.require(sheet_id)["sources"]}

    def query_part_value(self, sheet_id, path, condition="", unit=""):
        value = self.sheets.value(sheet_id, path, condition)
        result = {"sheet": sheet_id, "path": path, "value": value, "evidence": part_sheets.evidence_ref(value),
                  "label": part_sheets.KIND_LABEL[value["kind"]]}
        if unit:
            result["converted"] = part_sheets.value_to_q(value).show(unit)
        return result

    def list_physics_checks(self):
        return mechanics.describe_checks()

    def physics_check(self, check, inputs, project="", part=""):
        result = mechanics.run_check(check, inputs)
        result["ledger"] = self.physics.record(project or "default", check, inputs, result, part)
        result["why"] = self.explainer.for_result(check, result)
        return result

    def explain_why(self, topic, style="both", outcome=""):
        """Plain reason and/or metaphor (with mapping) for a check, rule or concept; outcome 'works' or 'fails' focuses it."""
        return self.explainer.card(topic, style, outcome)

    def list_explanations(self):
        return {"topics": {k: c["question"] for k, c in self.explainer.cards.items()}, "aliases": self.explainer.aliases}

    def infer_project_features(self, spec=None, bom=None, declared=None):
        """Deterministic features from the 3D spec and parts list, merged with the model's own list."""
        return physics_ledger.infer_features(spec, bom, declared)

    def physics_coverage(self, project="", spec=None, bom=None, features=None):
        """Required checks for the project's features versus the checks actually logged."""
        inferred = physics_ledger.infer_features(spec, bom, features)
        cov = self.physics.coverage(project or (spec or {}).get("project") or "default", inferred["required_checks"])
        return {**cov, "features": inferred["features"], "missed_by_model": inferred["missed_by_model"],
                "evidence": inferred["evidence"]}

    def waive_physics_check(self, check, reason, project=""):
        """Record that a required check does not apply, with the engineering reason. Shown on the guide."""
        if check not in mechanics.CHECKS and check != "multirotor_statics":
            raise ValueError(f"Unknown check {check}")
        return self.physics.waive(project or "default", check, reason)

    def _replay_input(self, value):
        if isinstance(value, list):
            return [self._replay_input(item) for item in value]
        if not isinstance(value, dict):
            return value
        if {"sheet", "path"} <= value.keys():
            if (value.keys() - {"sheet", "path", "condition"} or
                    not all(isinstance(value.get(key, ""), str) for key in ("sheet", "path", "condition"))):
                raise ValueError("A sheet reference accepts only sheet, path and condition")
            result = self.query_part_value(value["sheet"], value["path"], value.get("condition", ""))
            datum = result["value"]
            lo = datum.get("min", datum.get("typ"))
            hi = datum.get("max", datum.get("typ"))
            if lo is None or hi is None or result["label"] == "UNKNOWN":
                raise ValueError(f'{value["sheet"]}.{value["path"]} needs finite bounds for the physics check')
            return {"min": lo, "max": hi, "unit": datum["unit"], "label": result["label"], "why": result["evidence"]}
        if {"part", "dim"} <= value.keys():
            if value.keys() != {"part", "dim"} or not all(isinstance(item, str) for item in value.values()):
                raise ValueError("A dimension reference needs a model ID in part and a dimension name in dim")
            dimensions = self.describe_part(value["part"]).get("dims", {})
            if value["dim"] not in dimensions:
                raise ValueError(f'{value["part"]} has no recipe dimension {value["dim"]!r}')
            return dimensions[value["dim"]]
        return {key: self._replay_input(item) for key, item in value.items()}

    def replay_physics(self, checks_file, project=""):
        """Recompute a physics replay file and log each run through its normal tool."""
        spec = read_json(Path(checks_file))
        if (not isinstance(spec, dict) or spec.get("schema") != "sunday.physics-replay/v1"
                or not isinstance(spec.get("runs"), list) or not isinstance(spec.get("project", ""), str)
                or not isinstance(project, str)):
            raise ValueError("Provide a sunday.physics-replay/v1 object with a runs list and an optional project name")
        project = project or spec.get("project") or "default"
        checks = {"beam_bending": "cantilever", "analyze_multirotor": "multirotor_statics",
                  "gyroscopic_bearing_check": "gyroscopic_bearing_load",
                  "physics_check": None, "waive_physics_check": None}
        rows = []
        for run in spec["runs"]:
            tool = run.get("tool") if isinstance(run, dict) else None
            args = run.get("args") if isinstance(run, dict) else None
            row = {"check": tool if isinstance(tool, str) else None, "verdicts": [], "label": None, "error": None}
            rows.append(row)
            try:
                if not isinstance(tool, str) or tool not in checks or not isinstance(args, dict):
                    raise ValueError("Each run needs a supported tool and an args object")
                row["check"] = checks[tool] or args.get("check", tool)
                if "project" in args:
                    raise ValueError("Set the replay project at the file or tool level")
                result = self.call(tool, {**self._replay_input(args), "project": project})
                row["label"] = "WAIVED" if tool == "waive_physics_check" else result["ledger"]["label"]
                row["verdicts"] = physics_ledger._verdicts(result)
            except (ValueError, TypeError, KeyError, ArithmeticError, OSError) as exc:
                row["error"] = str(exc)
        return {"project": project, "rows": rows}

    def plan_physics_checks(self, features):
        plan = mechanics.plan_checks(features)
        plan["part_categories"] = sorted(self.sheets.requirements.get("categories", {}))
        return plan

    def require_part_sheet(self, part, category, purpose=""):
        """Accuracy gate: return a complete sourced sheet, or a precise brief of what to fetch before answering."""
        hits = self.sheets.find(part)
        if not hits:
            return self.sheets.research_brief(part, category, purpose, "No sheet in the library for this exact part")
        sid = hits[0]
        sheet = self.sheets.sheets[sid]
        if self.sheets.match_kind(part, sid) == "partial":
            return {"status": "CONFIRM_EXACT_PART", "query": part, "candidates": [
                        {"sheet_id": h, "part_number": self.sheets.sheets[h]["identity"].get("part_number"),
                         "manufacturer": self.sheets.sheets[h]["identity"].get("manufacturer")} for h in hits[:5]],
                    "instruction": ("Only a generic name matched. Ask the user for the exact maker and part (one short question, "
                                    "with these candidates as choices). Values from one brand or variant must not be used for "
                                    "another. If it is a candidate, call require_part_sheet again with its part number; "
                                    "otherwise treat it as a new part (BLOCKED_NEEDS_DATASHEET flow).")}
        comp = self.sheets.completeness(sheet)
        source_problems = self.sheets.check_sources(sheet)
        result = {"sheet_id": sid, "origin": self.sheets.origin[sid], "category": sheet["category"],
                  "review": sheet.get("review", {}).get("status"), "completeness": comp, "source_problems": source_problems,
                  "other_matches": hits[1:]}
        if sheet["category"] != category:
            result["warning"] = f"Matched sheet is category {sheet['category']}, not {category}; confirm it is the same part"
        if comp["missing_required"] or source_problems:
            brief = self.sheets.research_brief(part, sheet["category"], purpose, "Sheet exists but is incomplete or badly sourced")
            brief["must_extract"] = comp["missing_required"]
            return {**result, **brief}
        result["status"] = "OK"
        result["match"] = self.sheets.match_kind(part, sid)
        result["instruction"] = (("Matched by part-number prefix: tell the user which exact part this sheet covers. "
                                  if result["match"] == "prefix" else "") + "Use only values from this sheet (get_part_sheet / query_part_value) and report their labels. "
                                 + ("This sheet was submitted in a session and is not reviewed yet: say so." if result["origin"] == "user" else ""))
        return result

    # ---- detailed 3D part recipes, cached privately

    def list_part_models(self):
        import parts3d

        cache = self.state_dir / "models"
        models = {}
        for ident, entry in parts3d.registry().items():
            source = entry.get("source") or {}
            models[ident] = {"label": entry["label"], "source": source.get("type"), "licence": source.get("licence"),
                             "cached": (cache / f"{ident}.json").is_file()}
        return {"models": models, "families": parts3d.families(),
                "instruction": "Use shape 'model' with a model ID or with family and params. Target ports as '<partId>:<port>'."}

    def fetch_part_model(self, model_id):
        """Fetch and describe a registered part recipe."""
        return self.describe_part(model_id)

    def describe_part(self, ref):
        """Describe the dimensions, named ports and provenance of a model ID or family with params."""
        import parts3d

        return parts3d.describe(ref, self.state_dir / "models")

    # ---- datasheet fetching and citation checks (PDFs live in the private state dir, never the repo)

    def _pdf(self, source):
        return citations.fetch_pdf(source, self.state_dir / "datasheets")

    def fetch_datasheet(self, source, pages="", find=None):
        """Download an official datasheet PDF (https) or open a local one; return page-marked text to extract from."""
        path, sha = self._pdf(source)
        out = citations.extract(path, pages, find)
        return {"source": source, "sha256": sha, **out,
                "instruction": ("Cite pages as the PDF page numbers shown in the markers (or set the source's page_offset). "
                                "Numbers in drawings are not in the text: use render_datasheet_page to read them.")}

    def render_datasheet_page(self, source, page, scale=1.6):
        """Render one PDF page to PNG, for reading drawings, graphs and tables the text layer misses."""
        import pypdfium2 as pdfium
        path, sha = self._pdf(source)
        page = int(page)
        scale = float(min(max(scale, 0.5), 3))
        out = self.state_dir / "datasheets" / f"{sha[:16]}-p{page}-{scale}.png"
        with closing(pdfium.PdfDocument(str(path))) as doc:
            page_count = len(doc)
            if not 1 <= page <= page_count:
                raise ValueError(f"page must be 1..{page_count}")
            with closing(doc[page - 1]) as pdf_page:
                with closing(pdf_page.render(scale=scale, rev_byteorder=True)) as bitmap:
                    citations.write_png(out, bitmap.width, bitmap.height, bitmap.buffer, bitmap.stride, bitmap.n_channels)
        return {"source": source, "page": page, "page_count": page_count, "image_path": str(out), "sha256": sha}

    def verify_part_citations(self, sheet_id="", sheet=None, pdfs=None):
        """Check every stated number in a sheet appears on its cited page of the official PDF."""
        if sheet is None:
            sheet = self.sheets.require(sheet_id)
        pdfs = dict(pdfs or {})
        hashes, unavailable = {}, {}
        for src in sheet.get("sources", []):
            sid = src.get("id")
            target = pdfs.get(sid) or src.get("url")
            if not target:
                continue
            try:
                path, sha = self._pdf(target)
                pdfs[sid], hashes[sid] = path, sha
            except Exception as error:  # web pages and unreachable links are reported, not guessed
                pdfs.pop(sid, None)
                unavailable[sid] = str(error)[:300]
        report = citations.verify_sheet(sheet, pdfs)
        report.pop("results") if len(report["results"]) > 80 else None
        return {**report, "pdf_sha256": hashes, "unavailable_sources": unavailable}

    def submit_part_sheet(self, sheet, save=True, verify_citations=True, pdfs=None):
        """Validate a sheet extracted from an official source; save it to the private sheet library if it passes."""
        if not isinstance(sheet, dict):
            raise ValueError("sheet must be an object")
        sheet.setdefault("schema", part_sheets.SCHEMA)
        errors, counts = part_sheets.validate_sheet(sheet, sheet.get("id", "submitted"))
        problems = self.sheets.check_sources(sheet)
        if errors or problems:
            return {"status": "REJECTED", "errors": errors, "source_problems": problems,
                    "instruction": "Fix these using the official source, then resubmit. Do not use this part's values meanwhile."}
        cite = None
        if verify_citations:
            cite = self.verify_part_citations(sheet=sheet, pdfs=pdfs)
            if cite["counts"].get("not_found") or cite["counts"].get("page_mismatch"):
                return {"status": "REJECTED_CITATIONS", "problems": cite["problems"], "counts": cite["counts"],
                        "instruction": ("These numbers are not printed on their cited pages. Re-read the datasheet "
                                        "(fetch_datasheet / render_datasheet_page), fix the value or page, then resubmit. "
                                        "Use citation_note only for honest transcriptions such as unit conversions or drawings.")}
            if cite["checked"]:
                citations.stamp(sheet, cite, cite["pdf_sha256"], datetime.now(timezone.utc).date().isoformat())
        sid = sheet["id"]
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", sid):
            raise ValueError("sheet id must be a lowercase slug (manufacturer-part)")
        if self.sheets.origin.get(sid) == "library":
            raise ValueError(f"{sid} already exists in the reviewed library; submit corrections as a repository change")
        comp = self.sheets.completeness(sheet)
        sheet.setdefault("review", {})["status"] = "submitted_unreviewed"
        path = None
        if save:
            folder = self.state_dir / "sheets" / sheet["category"]
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{sid}.json"
            write_json(path, sheet)
            self.sheets = part_sheets.SheetStore(self.root, self.state_dir / "sheets")
        if cite is not None and not cite["checked"]:
            sheet["review"]["citations"] = {"status": "unverified", "reason": cite["unavailable_sources"] or "no PDF sources"}
            if path:
                write_json(path, sheet)
        return {"status": "SAVED" if comp["complete"] else "SAVED_INCOMPLETE", "sheet_id": sid, "path": str(path) if path else None,
                "citations": None if cite is None else {k: cite[k] for k in ("checked", "counts", "unavailable_sources")},
                "values": sum(counts.values()), "unknown_values": counts.get("unknown", 0), "completeness": comp,
                "instruction": ("Complete: values may be used, labelled CALCULATED; mention the sheet is unreviewed."
                                if comp["complete"] else
                                "Incomplete: the missing fields stay UNKNOWN. Tell the user which numbers cannot be given yet and why.")}

    def check_operating_point(self, sheet_id, operating_point):
        return part_sheets.run_rules(self.sheets, sheet_id, part_sheets.parse_operating_point(operating_point))

    def design_bjt_switch(self, sheet_id, drive_v_min, drive_v_max, load_v, load_current_ma,
                          drive_label="ESTIMATED", load_label="ESTIMATED", forced_beta=None,
                          ambient_c_max=25, inductive_load=False, flyback_diode=True,
                          resistor_tolerance=0.05, series="E24"):
        Q = part_sheets.Q
        return part_sheets.design_bjt_switch(
            self.sheets, sheet_id,
            Q.of(drive_v_min, drive_v_max, "V", drive_label, "driver output high level"),
            Q.of(load_v, unit="V", label=load_label, why="load supply"),
            Q.of(load_current_ma, unit="mA", label=load_label, why="worst-case load current (motor: stall)"),
            forced_beta=forced_beta, ambient=Q.of(ambient_c_max, unit="°C", label="ESTIMATED", why="max ambient"),
            inductive=inductive_load, flyback=flyback_diode, resistor_tolerance=resistor_tolerance, series=series)

    def plan_power_sequence(self, rails, signals=None, loads=None):
        return part_sheets.plan_power_sequence(rails, signals, loads)

    def _build_path(self, project):
        key = hashlib.sha256(project.encode("utf-8")).hexdigest()[:16]
        return self.state_dir / "builds" / f"{assembly_guide.slug(project)[:60]}-{key}.json"

    def _review_diagram_first(self, project):
        path = self._build_path(project)
        rendered = path.is_file() and read_json(path).get("concept_rendered_at")
        if rendered:
            return "PASS", f"The concept diagram was rendered at {rendered}."
        return "TODO", 'Render the concept first with stage="concept" for this project.'

    @staticmethod
    def _review_spec_valid(spec):
        try:
            assembly_guide.validate_spec(spec)
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            return "FAIL", str(exc)
        return "PASS", "The guide spec is valid."

    @staticmethod
    def _review_plain_language(spec):
        warnings = assembly_guide.plain_language(spec)
        if warnings:
            return "FAIL", " ".join(
                f"Step {item['step']}: {item['fix']}" if item.get("missing") else
                f"Step {item['step']}: explain or replace '{item['word']}' with '{item['say_instead_or_explain']}'."
                for item in warnings)
        return "PASS", "The steps use plain language."

    @staticmethod
    def _review_assembly(spec, models):
        import mates

        report = mates.check(spec, models)
        assembly = [problem for problem in report["problems"] if problem["code"] != "print_clearance"]
        clearance = [problem["message"] for problem in report["problems"] if problem["code"] == "print_clearance"]
        status = "FAIL" if any(problem["level"] == "error" for problem in assembly) else "PASS"
        detail = " ".join(problem["message"] for problem in assembly)
        return (status, detail or "Assembly checks passed."), (
            ("FAIL", " ".join(clearance)) if clearance else ("PASS", "Printed mating features meet their named clearances."))

    @staticmethod
    def _review_models_lod(spec, models, lod, missing):
        import mates

        missing_main = [part["id"] for part in spec["parts"] if mates.model_key(part) in missing
                        and mates.requires_detailed_model(part, {})]
        if missing_main:
            return "FAIL", "Missing recipes for main parts: " + ", ".join(missing_main) + "."
        low = _main_models_below_lod(spec, models, lod)
        if low:
            return "TODO", "Build LOD 2 or better models for " + ", ".join(low) + "."
        return "PASS", "All main parts have LOD 2 or better models."

    def _review_parts_gated(self, bom):
        if not bom:
            return "TODO", "Supply the bill of materials and gate each item with require_part_sheet."
        unresolved = []
        for item in bom:
            part = _part_to_gate(item)
            result = self.require_part_sheet(part["part"], part["category"], part["purpose"])
            if result["status"] != "OK":
                unresolved.append(f"{part['part']} ({result['status']})")
        if unresolved:
            return "FAIL", "Resolve these part sheets: " + ", ".join(unresolved) + "."
        return "PASS", "All BOM items passed require_part_sheet."

    @staticmethod
    def _review_physics(coverage):
        missing = coverage["missing"]
        failing = sorted({entry["check"] for entry in coverage["failing"]})
        detail = []
        if missing:
            detail.append("Required checks still missing: " + ", ".join(missing) + ".")
        if failing:
            detail.append("Checks with failing results: " + ", ".join(failing) + ".")
        if coverage["waived"]:
            detail.append("Waived: " + ", ".join(entry["check"] for entry in coverage["waived"]) + ".")
        if coverage["estimated_inputs"]:
            detail.append("Check input labels: " + ", ".join(
                f"{entry['check']} ({entry['label']})" for entry in coverage["estimated_inputs"]) + ".")
        return ("FAIL" if failing else "TODO" if missing else "PASS"), (
            " ".join(detail) or "All required checks have been logged.")

    def _build_review(self, spec, bom, project, validity, models=None, lod=None, missing=(), physics=None):
        pending_spec = ("TODO", "Provide a valid guide spec first.")
        valid = validity[0] == "PASS"
        assembly, print_clearance = self._review_assembly(spec, models) if valid else (pending_spec, pending_spec)
        results = [
            ("diagram_first", "orchestrator", self._review_diagram_first(project)),
            ("spec_valid", "model-builder", validity),
            ("plain_language", "model-builder", self._review_plain_language(spec) if valid else pending_spec),
            ("assembly", "model-builder", assembly),
            ("models_lod", "model-builder", self._review_models_lod(spec, models, lod, missing) if valid else pending_spec),
            ("print_clearance", "model-builder", print_clearance),
            ("parts_gated", "parts-scout", self._review_parts_gated(bom)),
            ("physics", "physics-checker", physics if valid else pending_spec),
        ]
        checks = [{"id": ident, "status": status, "detail": detail, "send_to": owner}
                  for ident, owner, (status, detail) in results]
        pending = [check["id"] for check in checks if check["status"] != "PASS"]
        summary = "Build is ready." if not pending else "Resolve " + ", ".join(pending) + " before finalizing the build."
        return {"ready": not pending, "checks": checks, "lod": lod or {}, "summary": summary}

    def _load_build_models(self, spec, offline_ok=False):
        import mates
        import parts3d

        models, missing = parts3d.load_for_spec(spec, self.state_dir / "models", offline_ok=offline_ok)
        lod = {}
        for part in spec["parts"]:
            recipe = models.get(mates.model_key(part), {})
            lod[part["id"]] = mates.part_lod(part, recipe)
            if offline_ok and part.get("shape") == "model" and not recipe:
                part["shape"] = "box"
        return models, missing, lod

    @staticmethod
    def _guide_models(spec, models):
        import mates

        # The HTML spec uses instance IDs for inline recipes, including copies from each mates.
        return {part.get("model") or part["id"]: models[key] for part in spec["parts"]
                if part.get("shape") == "model" and (key := mates.model_key(part)) in models}

    def review_build(self, spec=None, spec_file="", bom=None, project=""):
        """Check build readiness and route each outstanding check to its subagent."""
        spec = _guide_spec(spec, spec_file)
        project = _build_project(project, spec)
        validity = self._review_spec_valid(spec)
        if validity[0] != "PASS":
            return self._build_review(spec, bom, project, validity)
        models, missing, lod = self._load_build_models(spec)
        try:
            coverage = self.physics_coverage(project, spec, bom, spec.get("features"))
        except ValueError as exc:
            physics = "FAIL", str(exc)
        else:
            physics = self._review_physics(coverage)
        return self._build_review(spec, bom, project, validity, models, lod, missing, physics)

    def render_assembly_guide(self, spec=None, output_dir="", layout="page", height=560, project="", bom=None,
                              allow_unchecked=False, confirm_features=False, open_in_browser=False,
                              stage="final", spec_file=""):
        """Diagram first. Call with stage="concept" before anything else for any build request."""
        import mates

        if stage not in ("concept", "final"):
            raise ValueError('stage must be "concept" or "final"')
        spec = _guide_spec(spec, spec_file)
        project = _build_project(project, spec)
        target = Path(output_dir) if output_dir else self.state_dir / "guides"

        if stage == "concept":
            if isinstance(spec, dict) and isinstance(spec.get("parts"), list):
                for part in spec["parts"]:
                    if isinstance(part, dict):
                        part.setdefault("shape", "model" if part.get("model") or part.get("family") else "box")
                if not spec.get("steps"):
                    spec["steps"] = [{"title": "How it fits together", "add": [p["id"] for p in spec["parts"]]}]
            assembly_guide.validate_spec(spec)
            spec["project"] = project
            inferred = physics_ledger.infer_features(spec, bom, spec.get("features"))
            concept_file = self._build_path(project).with_suffix(".concept.json")
            write_json(concept_file, spec)
            brief_context = {"project": project, "spec_file": str(concept_file)}
            parts_to_gate = _concept_parts_to_gate(bom, spec["parts"])
            spec, why_missing = self.explainer.fill_steps(spec)
            models, missing, lod = self._load_build_models(spec, offline_ok=True)
            resolved, report = mates.resolve(spec, models)
            resolved.update(models=self._guide_models(resolved, models), draft={"text": "Draft: parts and physics not checked yet"})
            result = self._write_build_guide(resolved, target, layout, height, open_in_browser, why_missing)
            write_json(self._build_path(project), {"project": project, "concept_rendered_at": datetime.now(timezone.utc).isoformat()})
            return {**result, "status": "CONCEPT_RENDERED", "project": project, "problems": report["problems"],
                    "missing_models": missing, "next": {
                        "parts-scout": {**brief_context, "brief": "Gate each exact part with require_part_sheet.",
                                        "parts": parts_to_gate},
                        "physics-checker": {**brief_context, "brief": "Run and log the required checks using sourced inputs.",
                                            "required_checks": inferred["required_checks"], "features": inferred["features"]},
                        "model-builder": {**brief_context, "brief": "Build detailed recipes, resolve mates and write plain steps.",
                                          "models_below_lod_2": _main_models_below_lod(spec, models, lod),
                                          "problems": report["problems"]},
                    }}

        validity = self._review_spec_valid(spec)
        if validity[0] != "PASS":
            raise ValueError(validity[1])
        models, missing, lod = self._load_build_models(spec)
        coverage = self.physics_coverage(project, spec, bom, spec.get("features"))
        review = self._build_review(spec, bom, project, validity, models, lod, missing, self._review_physics(coverage))
        spec, why_missing = self.explainer.fill_steps(spec)
        resolved, report = mates.resolve(spec, models)
        errors = [problem["message"] for problem in report["problems"] if problem["level"] == "error"]
        if errors:
            return {"status": "BLOCKED_ASSEMBLY", "problems": errors, "review": review}
        if missing:
            return {"status": "BLOCKED_NEEDS_MODEL", "missing_models": missing, "review": review,
                    "instruction": "Use fetch_part_model or describe_part to prepare each missing model, then render again."}
        resolved["models"] = self._guide_models(resolved, models)
        resolved.pop("draft", None)
        if confirm_features:
            inferred = physics_ledger.infer_features(spec, bom, spec.get("features"))
            confirm = dict(resolved, title=spec["title"] + " · features", steps=[inferred["confirm_step"]])
            result = assembly_guide.write_guide(confirm, target, layout, height)
            return {**result, "status": "CONFIRM_FEATURES", "features": inferred["features"], "evidence": inferred["evidence"],
                    "always_ask": [q["ask"] for q in physics_ledger.ALWAYS_ASK], "review": review,
                    "instruction": "Show this, let the user tick/reject marks and answer the questions, then set spec.features."}
        if coverage["missing"] and not allow_unchecked:
            return {"status": "BLOCKED_PHYSICS_UNCHECKED", "project": coverage["project"], "missing": coverage["missing"],
                    "features": coverage["features"], "evidence": coverage["evidence"],
                    "missed_by_model": coverage["missed_by_model"], "review": review,
                    "instruction": ("Run each missing check with physics_check(..., project) (analyze_multirotor for "
                                    "multirotor_statics) using part-sheet values, or waive_physics_check with a real reason "
                                    "if it truly does not apply. Then render again. Only pass allow_unchecked=True if the "
                                    "user explicitly wants a draft: it marks every step as unchecked.")}
        checked = physics_ledger.mark_unchecked(resolved, coverage)
        result = self._write_build_guide(checked, target, layout, height, open_in_browser, why_missing)
        result["physics"] = {k: coverage[k] for k in ("project", "features", "required", "missing", "failing", "waived", "estimated_inputs")}
        result["status"] = ("RENDERED_UNCHECKED" if coverage["missing"] else
                            "RENDERED_WITH_FAILURES" if coverage["failing"] else "RENDERED")
        return {**result, "review": review}

    @staticmethod
    def _write_build_guide(spec, target, layout, height, open_in_browser, why_missing):
        result = assembly_guide.write_guide(spec, target, layout, height)
        if why_missing:
            result["why_topics_not_found"] = why_missing
        if open_in_browser:
            import webbrowser

            page = result["path"]
            if layout == "embed":
                page = assembly_guide.write_guide(spec, target, "page", height)["path"]
            result["opened"] = bool(webbrowser.open(Path(page).resolve().as_uri()))
            result["opened_path"] = page
        return result

    # ---- mechanics (worst-case statics, beams, gyroscopic and bearing loads)

    def analyze_multirotor(self, mass, motor_positions_mm, max_thrust_per_motor, cg_mm=None, project=""):
        m = mechanics.from_input(mass, "g")
        t = mechanics.from_input(max_thrust_per_motor, "N")
        pos = [(p[0] / 1000, p[1] / 1000) for p in motor_positions_mm]
        cg = tuple(v / 1000 for v in (cg_mm or [0, 0]))
        result = mechanics.multirotor_statics(m, pos, t, cg)
        result["why"] = self.explainer.for_result("multirotor_statics", result)
        result["ledger"] = self.physics.record(project or "default", "multirotor_statics",
                                               {"mass": mass, "motor_positions_mm": motor_positions_mm,
                                                "max_thrust_per_motor": max_thrust_per_motor, "cg_mm": cg_mm}, result)
        return result

    def beam_bending(self, force, length, section, youngs_modulus, strength, project=""):
        sec = {"type": section.get("type")}
        for key in ("width", "height", "outer", "inner"):
            if key in section:
                sec[key] = mechanics.from_input(section[key], "mm")
        result = mechanics.cantilever(mechanics.from_input(force, "N"), mechanics.from_input(length, "mm"), sec,
                                      mechanics.from_input(youngs_modulus, "GPa"), mechanics.from_input(strength, "MPa"))
        result["ledger"] = self.physics.record(project or "default", "cantilever",
                                               {"force": force, "length": length, "section": section,
                                                "youngs_modulus": youngs_modulus, "strength": strength}, result)
        return result

    def gyroscopic_bearing_check(self, prop_inertia, prop_speed, body_rate, bearing_spacing, thrust,
                                 bearing_dynamic_rating=None, bearing_static_rating=None, project=""):
        fi = mechanics.from_input
        speed = fi(prop_speed, "rpm")
        thrust_q = fi(thrust, "N")
        result = mechanics.gyroscopic_bearing_load(fi(prop_inertia, "g·mm²"), speed, fi(body_rate, "deg/s"),
                                                   fi(bearing_spacing, "mm"), thrust_q)
        if bearing_dynamic_rating and bearing_static_rating:
            r = result["bearing_radial_load_each"]
            radial = mechanics.q(r["min"], r["max"], "N", r["label"])
            result["bearing"] = mechanics.bearing_life(radial, thrust_q, fi(bearing_dynamic_rating, "N"),
                                                       fi(bearing_static_rating, "N"), speed)
        else:
            result["bearing"] = {"label": "UNKNOWN", "note": "Bearing life needs the bearing's C and C0 ratings from its datasheet."}
        inputs = {"prop_inertia": prop_inertia, "prop_speed": prop_speed, "body_rate": body_rate,
                  "bearing_spacing": bearing_spacing, "thrust": thrust}
        result["ledger"] = self.physics.record(project or "default", "gyroscopic_bearing_load", inputs, result)
        if bearing_dynamic_rating and bearing_static_rating:
            self.physics.record(project or "default", "bearing_life",
                                {**inputs, "C": bearing_dynamic_rating, "C0": bearing_static_rating}, result["bearing"])
        return result

    def get_assembly_guide_example(self, name="mini-fpv-3in"):
        path = self.root / "examples" / "guides" / f"{name}.json"
        if not path.exists():
            raise ValueError("Unknown example; available: " + ", ".join(p.stem for p in (self.root / "examples" / "guides").glob("*.json")))
        return {"name": name, "spec": read_json(path),
                "schema_notes": {"shapes": sorted(assembly_guide.SHAPES), "check_icons": sorted(assembly_guide.CHECK_ICONS),
                                 "units": "mm, y up, front = -z", "step_keys": ["title", "add", "remove", "highlight", "explode", "wires", "spins",
                                 "mates", "poses", "connect", "do",
                                 "callouts", "checks", "bring", "camera", "target", "fade", "more"]}}

    def call(self, name, arguments):
        methods = {x: getattr(self, x) for x in TOOL_NAMES}
        if name not in methods:
            raise ValueError(f"Unknown tool: {name}")
        if not isinstance(arguments, dict):
            raise ValueError("Tool arguments must be an object")
        return methods[name](**arguments)


TOOL_NAMES = (
    "stats", "search_components", "get_component", "compare_components", "find_connection_patterns",
    "find_build_recipes", "find_sources", "research_component", "check_logic_connection", "check_i2c_pullups",
    "record_observation", "confirm_inventory", "list_inventory", "save_project", "get_project",
    "list_board_profiles", "get_board_profile", "plan_gpio", "find_circuit_blocks", "get_circuit_block",
    "instantiate_circuit_block", "calculate_design", "get_engineering_guide",
    "camera_status", "setup_camera_support", "list_cameras", "capture_bench", "crop_bench", "get_bench_capture",
    "begin_bench_session", "get_bench_session", "set_bench_mode", "inspect_bench_session",
    "camera_control",
    "search_finished_devices", "get_device_guide", "get_catalog_audit",
    "start_camera_session", "inspect_camera_session", "buffered_camera_status",
    "stop_camera_session",
    "list_part_sheets", "get_part_sheet", "query_part_value", "check_operating_point",
    "design_bjt_switch", "plan_power_sequence",
    "render_assembly_guide", "review_build", "get_assembly_guide_example",
    "analyze_multirotor", "beam_bending", "gyroscopic_bearing_check",
    "require_part_sheet", "submit_part_sheet",
    "plan_physics_checks", "list_physics_checks", "physics_check",
    "infer_project_features", "physics_coverage", "waive_physics_check", "replay_physics",
    "fetch_datasheet", "render_datasheet_page", "verify_part_citations",
    "explain_why", "list_explanations",
    "list_part_models", "fetch_part_model", "describe_part",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--state-dir", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("stats")
    sub.add_parser("validate")
    search = sub.add_parser("search")
    search.add_argument("query")
    search.add_argument("--category", default="")
    search.add_argument("--limit", type=int, default=10)
    get = sub.add_parser("component")
    get.add_argument("id")
    call = sub.add_parser("call")
    call.add_argument("tool", choices=TOOL_NAMES)
    call.add_argument("--args", default="{}")
    call.add_argument("--args-file", type=Path)
    ingest = sub.add_parser("import")
    ingest.add_argument("path", type=Path)
    ingest.add_argument("--name", required=True)
    args = parser.parse_args()
    try:
        agent = HardwareAgent(args.root, args.state_dir)
        agent.camera.add_extras_path()
        if args.command == "stats":
            result = agent.stats()
        elif args.command == "validate":
            result = {"valid": not agent.errors, "errors": agent.errors, "components": len(agent.components)}
        elif args.command == "search":
            result = agent.search_components(args.query, category=args.category, limit=args.limit)
        elif args.command == "component":
            result = agent.get_component(args.id)
        elif args.command == "import":
            result = agent.import_catalog(args.path, args.name)
        else:
            arguments = read_json(args.args_file) if args.args_file else json.loads(args.args)
            result = agent.call(args.tool, arguments)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return 1 if args.command == "validate" and agent.errors else 0
    except (ValueError, TypeError, KeyError, OSError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
