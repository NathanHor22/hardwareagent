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
from inspect import Parameter, signature
import json
import math
import os
from pathlib import Path
import re
import shutil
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
import cad_runtime
import casing as casings
import design_brief
import fits
import kicad_sexpr
import optics
import pcb as pcb_boards
import perfboard
import pin_contracts
import part_models
import physics_ledger
import readback as readbacks
import records
import safety
import sourcing
import stages
import citations
import explain
from bench_camera import BenchCamera
from bench_session import BenchSession
from device_knowledge import RETRIEVAL_STATES, evidence_summary, validate_finished_device, device_guide

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.34.0"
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


def _measurement_need(row):
    if (not isinstance(row, dict) or any(not isinstance(row.get(k), str) or not row[k].strip()
                                        for k in ("key", "what", "tool"))
            or not all(piece.strip() for piece in row["key"].partition(":"))):
        raise ValueError("each measurement needs a part-id:dimension key, what and tool")
    return {key: row[key] for key in ("key", "what", "tool")}


def _measurement_references(value):
    if isinstance(value, dict):
        if isinstance(value.get("measurement"), str):
            yield value
        else:
            for item in value.values():
                yield from _measurement_references(item)
    elif isinstance(value, list):
        for item in value:
            yield from _measurement_references(item)


def _fit_contributors(inputs):
    for item in inputs:
        if not isinstance(item, dict):
            continue
        if "inputs" in item:
            yield from _fit_contributors(item["inputs"])
        elif "source" in item or set(item) == {"name"}:
            yield item


def _unplaced_parts(spec):
    """Labels of parts whose place in the build is unknown. One loose part is fine when the rest are mated to it."""
    joined = set()
    for step in spec["steps"]:
        joined.update(mate.get("part") for mate in step.get("mates", []) if isinstance(mate, dict))
        joined.update(step.get("poses", {}))
    loose = [part for part in spec["parts"] if "position" not in part and part["id"] not in joined]
    if len(loose) == 1 and not any("position" in part for part in spec["parts"]):
        return []
    return [part["label"] for part in loose]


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
        exact = part.get("sheet") or entries.get(part.get("model"), {}).get("label")
        gate = _part_to_gate({
            **part, "part": part.get("sheet") or part.get("part") or exact or metadata["label"],
            "category": metadata["category"],
            "purpose": part.get("purpose") or part.get("role") or metadata["label"] or part.get("part") or part.get("name"),
        })
        result.append({**gate, **{key: part[key] for key in ("gate", "gate_reason", "measurements") if key in part}})
    return result


def _main_models_below_lod(spec, models, lod):
    import mates

    return {part["id"]: lod[part["id"]] for part in spec["parts"] if lod[part["id"]] < 2
            and mates.requires_detailed_model(part, models.get(mates.model_key(part), {}))}


# Beginner-standard findings: who fixes them. Part names, hints, maker numbers, BOM counts and tools go to
# parts-scout; step wording, order, orientation cues, glossary and teaching go to model-builder.
_PARTS_SCOUT_RULES = {"P101", "P102", "P103", "P104", "P105", "P106", "P107", "P108", "P113", "T201", "T202", "T205", "T206",
                      "S110", "S115"}
_ROW_FINDINGS = 8         # findings quoted in a review row; the full list is in guide_checks
_ROW_PER_RULE = 3


def _finding_owner(item):
    return "parts-scout" if item["rule"] in _PARTS_SCOUT_RULES else "model-builder"


def _quote(text, limit=110):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def guide_findings(spec, check, ports=None, recipes=None):
    """Run the beginner lint ("lint") or the build simulation ("sim") on a spec. Returns non-INFO findings,
    each with its `send_to` role. Every guide shown to a user is held to the beginner standard. `ports` (part id ->
    port names from the loaded recipes) lets the lint check mate and connect endpoints as check_build/review does."""
    if check == "lint":
        import guide_lint

        found, names = guide_lint.lint(spec, beginner=True, ports=ports, recipes=recipes), guide_lint.RULE_NAMES
    else:
        import build_sim

        found, names = build_sim.simulate(spec)[0], build_sim.RULE_NAMES
    return [{**item, "name": names.get(item["rule"], ""), "send_to": _finding_owner(item)}
            for item in found if item["level"] != "INFO"]


def guide_findings_row(findings, passed, key):
    """-> ((status, detail), send_to) in the review-row style. ERROR findings block; warnings are listed on a PASS."""
    blocking = [item for item in findings if item["level"] == "ERROR"]
    if not blocking:
        warnings = [item for item in findings if item["level"] == "WARN"]
        note = (f" {len(warnings)} warning(s): " + "; ".join(f"{w['where']}: {_quote(w['text'], 80)}" for w in warnings[:3]) + "."
                if warnings else "")
        return ("PASS", passed + note), "model-builder"
    owners = list(dict.fromkeys(item["send_to"] for item in sorted(blocking, key=lambda item: item["send_to"] != "parts-scout")))
    parts, shown = [], 0
    share = _ROW_FINDINGS // len(owners)          # each owner gets its share of the quoted findings
    for owner in owners:
        groups, quota = {}, share
        for item in blocking:
            if item["send_to"] == owner:
                groups.setdefault(item["rule"], []).append(item)
        lines = []
        for rule, items in groups.items():
            if quota <= 0:
                break
            take = items[:min(_ROW_PER_RULE, quota)]
            shown += len(take)
            quota -= len(take)
            fixes = [item.get("plain_fix", item["fix"]) for item in take]
            same = len(set(fixes)) == 1
            quoted = "; ".join(f"{item['where']} \"{_quote(item['text'])}\"" + ("" if same else f" → {fix}")
                               for item, fix in zip(take, fixes))
            more = f" (+{len(items) - len(take)} more)" if len(items) > len(take) else ""
            lines.append(f"{rule} {items[0]['name']} ×{len(items)}: {quoted}{more}" + (f" → {fixes[0]}" if same else ""))
        if lines:
            parts.append(f"For {owner}: " + " | ".join(lines))
    rest = len(blocking) - shown
    tail = f" …and {rest} more in guide_checks.{key}." if rest > 0 else ""
    detail = f"{len(blocking)} problem(s) a first-time builder would hit. " + " ".join(parts) + tail
    return ("FAIL", detail), ", ".join(owners)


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
        for path in sorted(part_models.library_dir().glob("*.json")):
            try:
                doc = read_json(path)
            except ValueError as exc:
                self.errors.append(f"part model {path.name}: {exc}")
                continue
            if doc.get("id") != path.stem:
                self.errors.append(f"part model {path.name}: id must match the file name")
            self.errors.extend(f"part model {path.name}: {e['path']}: {e['error']}" for e in part_models.validate(doc, self.sheets))
        self.physics = physics_ledger.PhysicsLedger(self.state_dir, self._directory_lock, write_json)
        self.stages = stages.StageStore(self.state_dir, self._directory_lock, write_json, self._now,
                                        casing_check=self._casing_waits_on, pcb_check=self._pcb_waits_on)
        self.briefs = design_brief.BriefStore(self.state_dir, self._directory_lock, write_json, self._now)
        self.readbacks = readbacks.ReadbackStore(self.state_dir, self._directory_lock, write_json, self._now)
        self.records = records.RecordStore(self.state_dir, self._directory_lock, write_json, self._now, VERSION)
        self.casings = casings.CasingStore(self.state_dir, self._directory_lock, write_json, self._now)
        self.pcbs = pcb_boards.PcbStore(self.state_dir, self._directory_lock, write_json, self._now)
        self.errors.extend(pcb_boards.library_errors(self.root))
        # The optional CAD runtime lives beside private state, outside Git; nothing is downloaded until prepare.
        self.cad = cad_runtime.Runtime(requirements=self.root / "requirements-cad.txt")
        self._casing_recipes = {}
        self.sourcing = sourcing.Sourcing(self.root, self.state_dir, self._directory_lock, write_json, self._now)
        self.errors.extend(self.sourcing.errors)
        self.pin_contracts = pin_contracts.PinContracts(self.root, self.state_dir)
        self.errors.extend(self.pin_contracts.errors)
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
            raise ValueError(f"Unknown component id: {component_id}. Use find_part/search first.")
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
                'next_step':'Confirm exact markings/revision, then read the completed-device guide with the CLI. Do not infer identity from lexical score or appearance alone.'}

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
        if component_id not in self.sourcing.specs:   # a buy spec also names plain parts such as a breadboard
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

    def project_stage(self, project="", stage="", path="", user_said="", test="", result="", observed=""):
        """Read a project's stage, or save one change: the stage, the build path or one test result."""
        return self.stages.update(_build_project(project, None), stage, path, user_said, test, result, observed)

    def stage_gate(self, project=""):
        """Check whether every test in the project's open stage has passed."""
        return self.stages.gate(_build_project(project, None))

    def buy_list(self, parts, project=""):
        """List what to buy for a project, after confirmed inventory, with the facts each listing must show."""
        return self.sourcing.buy_list(_build_project(project, None), parts, self._state()["inventory"])

    def save_sourcing(self, project="", prices=None, listings=None, cap_rm=None):
        """Save prices seen, chosen listings or the user's spending cap. With only a project, read the plan."""
        return self.sourcing.save_plan(_build_project(project, None), prices, listings, cap_rm)

    def cart_check(self, cart, project=""):
        """Compare the cart read back from the shop with the buy list, chosen listings and cap."""
        return self.sourcing.cart_check(_build_project(project, None), cart)

    def parts_panel(self, project="", output_dir="", layout="page"):
        """Draw the project's last draft again with its parts-page panels: what is owned, in the cart and still to buy,
        and the box's readback."""
        project = _build_project(project, None)
        saved = self._build_path(project).with_suffix(".concept.json")
        if not saved.is_file():
            raise ValueError("Show the concept for this project first.")
        if (self.sourcing.panel(project) is None and self.readbacks.load(project, "box") is None
                and self.readbacks.load(project, "casing") is None):
            raise ValueError("Make the buy list first with find_part/buy_list, or check the box with check_build/readback.")
        return self.render_assembly_guide(read_json(saved), output_dir, layout, project=project, stage="concept")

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
            return {"status": "INSTALL_FAILED", "detail": "Install uv and call camera/setup again."}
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
        with self._camera_lifecycle_lock:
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

        This deliberately opens the webcam; unlike camera/session_command it starts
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
                    'note':'Only the local camera buffer is running. The host must call camera/look to obtain and interpret images.'}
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
            self._camera_session_id = None
            grants = self.bench_sessions.clear_camera_grants()
            try:
                if self._buffered_camera is not None:
                    camera = self._buffered_camera.stop(reason='explicit_camera_off')
                else:
                    camera = {'active':False,'buffer_frames':0,'memory_bytes':0}
            finally:
                session = self.bench_sessions.record_camera_revocation(grants, ident)
        return {'session':session,'camera':camera,'camera_authorized':False,
                'device_opened_by_this_call':False,
                'note':'Camera access is revoked; buffered acquisition is stopped and temporary frame memory is cleared. Previously delivered or explicitly saved evidence is separate.'}

    def inspect_camera_session(self, session_id, duration_seconds=2, max_frames=3, lookback_seconds=3):
        session = self.bench_sessions.authorize_inspection(session_id)
        status = self.buffered_camera_status()
        if not status.get('active') or status.get('session_id') != session_id:
            raise ValueError('No active camera buffer for this session. A new explicit Camera on command is required for camera/on; a look request cannot re-arm it.')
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

    def physics_check(self, check, inputs, project="", part="", *, anchors=None, uncovered=False):
        project = project or "default"
        if uncovered:
            if anchors is not None:
                raise ValueError("An uncovered declaration cannot carry beam anchors")
            entry = self.physics.declare_uncovered(project, check, inputs, part)
            return {**entry, "ledger": entry}
        if anchors is not None:
            if check != "cantilever":
                raise ValueError("Beam anchors belong on a cantilever run")
            anchors = self._beam_anchors(anchors)
            part = part or anchors["part"]
        sourced = check in mechanics.SOURCED_CHECKS
        if sourced:
            inputs = {key: self._replay_input(value, project, bounded=True,
                                              max_limit=(check, key) == ("charger_limits", "cell_charge_current_limit"))
                      for key, value in (inputs or {}).items()}
        result = mechanics.run_check(check, inputs, resolved_sources=sourced)
        result["ledger"] = self.physics.record(project, check, inputs, result, part, anchors)
        result["why"] = self.explainer.for_result(check, result)
        return result

    def explain_why(self, topic, style="both", outcome=""):
        """Plain reason and/or metaphor (with mapping) for a check, rule or concept; outcome 'works' or 'fails' focuses it."""
        return self.explainer.card(topic, style, outcome)

    def list_explanations(self):
        return {"topics": {k: c["question"] for k, c in self.explainer.cards.items()}, "aliases": self.explainer.aliases}

    def infer_project_features(self, spec=None, bom=None, declared=None):
        """Deterministic features from the 3D spec and parts list, merged with the model's own list."""
        return self._infer_features(spec, bom, declared) | self.sheets.category_vocabulary()

    def _infer_features(self, spec, bom, declared):
        rows = []
        for row in (bom if bom is not None else (spec or {}).get("bom")) or []:
            if isinstance(row, dict):
                category = self.sheets.category(row.get("category") or "generic")
                query = row.get("sheet") or row.get("part_number") or _part_to_gate(row)["part"]
                exact = [sid for sid in self.sheets.find(query) if self.sheets.match_kind(query, sid) == "exact"]
                if category in ("generic", "battery", "motor") and len(exact) == 1:
                    category = self.sheets.category(self.sheets.sheets[exact[0]]["category"])
                row = {**row, "category": category}
            rows.append(row)
        return physics_ledger.infer_features(spec, rows, declared, model_cache=self.state_dir / "models")

    def physics_coverage(self, project="", spec=None, bom=None, features=None):
        """Required checks for the project's features versus the checks actually logged."""
        inferred = self._infer_features(spec, bom, features)
        cov = self.physics.coverage(project or (spec or {}).get("project") or "default", inferred["required_checks"])
        return {**cov, "features": inferred["features"], "missed_by_model": inferred["missed_by_model"],
                "evidence": inferred["evidence"]}

    def waive_physics_check(self, check, reason, project=""):
        """Record that a required check does not apply, with the engineering reason. Shown on the guide."""
        if (check not in mechanics.CHECKS and check != "multirotor_statics" and check not in physics_ledger.NEED_TITLES
                and not physics_ledger.CUSTOM_NEED.fullmatch(check)):
            raise ValueError(f"Unknown check {check}")
        return self.physics.waive(project or "default", check, reason)

    def _log_build_check(self, project, check, args, result, part=""):
        result["check"] = check
        result["ledger"] = self.physics.record(project, check, args, result, part)
        return result

    def _printer_dir(self, project):
        return self.state_dir / "printers" / hashlib.sha256(project.encode("utf-8")).hexdigest()

    def _dimension_inputs(self, value, project, *, strict):
        if isinstance(value, list):
            return [self._dimension_inputs(item, project, strict=strict) for item in value]
        if not isinstance(value, dict):
            return value
        if "measurement" in value:
            key = value["measurement"]
            if not isinstance(key, str) or not all(key.strip().partition(":")):
                raise ValueError("A measurement reference needs a part-id:dimension key")
            record = next((row for row in fits.load_measurements(self.state_dir, project)["measurements"]
                           if row["key"] == key), None)
            if record is None:
                return {"name": f"my_parts/measure {key}", "source": {"measured": key}, "label": "UNKNOWN"}
            result = fits.measurement_contributor(record)
            if not strict:
                return {"value": result["nominal"], "minus": result["minus"], "plus": result["plus"],
                        "unit": "mm", "source": result["source"], "label": result["label"]}
            return {**result, **{k: value[k] for k in ("name", "coefficient") if k in value}}
        if "pcb" in value:
            return self._pcb_dimension(value, project, strict)
        if {"sheet", "path"} <= value.keys():
            sheet, path = value["sheet"], value["path"]
            condition = value.get("condition", "")
            datum = self.sheets.value(sheet, path, condition)
            source = {"sheet": sheet, "path": path, "citation": part_sheets.evidence_ref(datum)}
            if condition:
                source["condition"] = condition
            result = {"name": value.get("name", f"{sheet}.{path}"), "source": source, "label": "UNKNOWN"}
            gauge = value.get("gauge_endpoint")
            fixed = datum.get(gauge) if gauge in ("min", "max") else None
            if datum["kind"] == "unknown" or (strict and fixed is None and not part_sheets.has_explicit_bounds(datum)):
                result["name"] = f"{sheet}.{path} (needs min/max)"
                return result
            label = part_sheets.KIND_LABEL[datum["kind"]]
            nominal = datum.get("typ", datum.get("max", datum.get("min")))
            lo, hi = datum.get("min", nominal), datum.get("max", nominal)
            if fixed is not None:
                nominal = lo = hi = fixed
                source["gauge_endpoint"] = gauge
            if nominal is None:
                return result
            if strict:
                scale, dimension = part_sheets.parse_unit(datum["unit"])
                mm_scale, mm_dimension = part_sheets.parse_unit("mm")
                if dimension != mm_dimension:
                    raise ValueError(f"{sheet}.{path} must be a length")
                factor = scale / mm_scale
                nominal, lo, hi = nominal * factor, lo * factor, hi * factor
            else:
                return {**result, "value": nominal, "min": lo, "max": hi, "unit": datum["unit"], "label": label}
            return {**result, "nominal": nominal, "minus": nominal - lo, "plus": hi - nominal,
                    "min": lo, "max": hi, "unit": "mm" if strict else datum["unit"], "label": label,
                    "coefficient": value.get("coefficient", 1)}
        if not strict and {"part", "dim"} <= value.keys():
            return self._replay_input(value, project)
        source = value.get("source")
        if strict and isinstance(source, dict):
            extras = {k: value[k] for k in ("name", "coefficient") if k in value}
            if {"sheet", "path"} <= source.keys():
                return self._dimension_inputs({**source, **extras}, project, strict=True)
            if "measured" in source:
                key = source["measured"]
                if isinstance(key, dict):
                    key = key.get("key")
                return self._dimension_inputs({"measurement": key, **extras}, project, strict=True)
        return {key: item if key == "source" else self._dimension_inputs(item, project, strict=strict)
                for key, item in value.items()}

    def _solve_fit(self, mating, kind, play_limit, floor, project):
        profile = fits.load_printer_profile(self._printer_dir(project))
        inputs = self._dimension_inputs(mating, project, strict=True)
        result = fits.solve_fit(inputs, profile, kind, play_limit, floor)
        return {**result, "printer_profile_label": profile["label"]}

    def solve_fit(self, mating, kind, play_limit=None, floor=None, project="", part="", feature=""):
        """Size a printed feature from bounded mating inputs and the project's printer profile."""
        project = project or "default"
        result = self._solve_fit(mating, kind, play_limit, floor, project)
        args = {"mating": mating, "kind": kind, "play_limit": play_limit, "floor": floor, "feature": feature}
        return self._log_build_check(project, "fit", args, result, part)

    def _screw_engagement(self, screw_length, stack, nut_thickness, thread_start, thread_end, max_tip_mm, project):
        def chain(value, name):
            if isinstance(value, dict) and {"min", "max"} <= value.keys() and not {"sheet", "path"} <= value.keys():
                lo, hi = value["min"], value["max"]
                value = {"name": name, "nominal": lo, "minus": 0, "plus": hi - lo,
                         "source": {"assumed": "Caller-supplied bounds"}, "label": "ESTIMATED"}
            resolved = self._dimension_inputs(value, project, strict=True)
            if isinstance(resolved, dict):
                resolved = resolved.get("contributors", resolved.get("inputs", [resolved]))
            return fits.chain(resolved if resolved is not None else [{"name": name}])

        length = chain(screw_length, "under-head screw length")
        near = chain(stack, "stack to nut near face")
        nut = chain(nut_thickness, "nut thickness")
        result = fits.screw_engagement(length["min"], length["max"], near, nut, screw_label=length["label"],
                                       screw_source=length["inputs"][0].get("source") if length["min"] is not None else None)
        result["bounds"] = {key: [value["min"], value["max"]]
                            for key, value in (("screw", length), ("stack", near), ("nut", nut))}
        result["inputs"] = [*length["inputs"], *near["inputs"], *nut["inputs"]]
        result["missing"] = list(dict.fromkeys([*length["missing"], *near["missing"], *nut["missing"]]))
        result.update(thread_start_margin_mm=None, thread_end_margin_mm=None, tip_clearance_mm=None)
        checks = [result["verdict"]]
        if thread_start is not None or thread_end is not None:
            start = chain(thread_start, "first full thread from bearing face")
            end = chain(thread_end, "last full thread from bearing face")
            result["bounds"].update(thread_start=[start["min"], start["max"]], thread_end=[end["min"], end["max"]])
            result["inputs"].extend(start["inputs"] + end["inputs"])
            result["missing"].extend(start["missing"] + end["missing"])
            if near["min"] is not None and nut["max"] is not None and start["max"] is not None and end["min"] is not None:
                if min(start["min"], end["min"]) < 0 or start["min"] > end["max"]:
                    raise ValueError("Full-thread distances must be nonnegative and run from first to last")
                if length["max"] is not None and end["min"] > length["max"]:
                    raise ValueError("The last full thread is beyond the longest screw")
                result["thread_start_margin_mm"] = math.fsum((near["min"], -start["max"]))
                result["thread_end_margin_mm"] = math.fsum((end["min"], -near["max"], -nut["max"]))
                checks.append("PASS" if min(result["thread_start_margin_mm"], result["thread_end_margin_mm"]) >= -1e-12 else "FAIL")
            else:
                checks.append("UNKNOWN")
            result["label"] = part_sheets.computed_label(result["label"], start["label"], end["label"])
            result["formula"] += "; thread_start_margin = stack_min - thread_start_max; thread_end_margin = thread_end_min - stack_max - nut_max"
        if max_tip_mm is not None:
            if isinstance(max_tip_mm, dict):
                reserve = max_tip_mm.get("reserve_mm", 0)
                tip = chain(max_tip_mm, "finished free space past nut")
                result["inputs"].extend(tip["inputs"])
                result["missing"].extend(tip["missing"])
                result["label"] = part_sheets.computed_label(result["label"], tip["label"])
                limit = None if tip["min"] is None else tip["min"] - reserve
            else:
                limit = max_tip_mm
                if type(limit) not in (int, float) or not math.isfinite(limit) or limit < 0:
                    raise ValueError("max_tip_mm must be a nonnegative limit beyond the nut far face")
                result["inputs"].append({"name": "maximum tip protrusion", "value": limit, "unit": "mm",
                                         "label": "ESTIMATED", "source": {"assumed": "Caller-supplied design limit"}})
            if limit is not None and (type(limit) not in (int, float) or not math.isfinite(limit)):
                raise ValueError("max_tip_mm must be a finite limit beyond the nut far face")
            result["bounds"]["max_tip_mm"] = limit
            if result["margin_max_mm"] is None or limit is None:
                checks.append("UNKNOWN")
            else:
                result["tip_clearance_mm"] = limit - result["margin_max_mm"]
                checks.append("PASS" if result["tip_clearance_mm"] >= -1e-12 else "FAIL")
            result["formula"] += "; tip_clearance = max_tip_mm - margin_max"
        result["verdict"] = "FAIL" if "FAIL" in checks else "UNKNOWN" if "UNKNOWN" in checks else "PASS"
        return result

    def check_screw_engagement(self, screw_length, stack, nut_thickness, project="", part="",
                               thread_start=None, thread_end=None, max_tip_mm=None):
        """Check under-head reach, full-thread coverage and allowable tip protrusion."""
        project = project or "default"
        args = {"screw_length": screw_length, "stack": stack, "nut_thickness": nut_thickness,
                "thread_start": thread_start, "thread_end": thread_end, "max_tip_mm": max_tip_mm}
        result = self._screw_engagement(**args, project=project)
        return self._log_build_check(project, "screw_engagement", args, result, part)

    def get_calibration_coupon(self, project="", output_dir="", open_in_browser=False, render=False, *, layout="page"):
        """Return the coupon recipe and form, with an optional printable 3D guide."""
        project = project or "default"
        recipe = fits.calibration_coupon()
        result = {"recipe": recipe, "measurement_form": fits.coupon_measurement_form(),
                  "verdict": "PASS", "label": "CALCULATED"}
        if render or output_dir or open_in_browser:
            ident = recipe["id"]
            spec = {"title": recipe["label"], "kit": False, "finish": False,
                    "parts": [{"id": ident, "shape": "model", "model": ident}],
                    "models": {ident: recipe}, "steps": [{"title": "Print the calibration coupon", "add": [ident]}]}
            target = Path(output_dir) if output_dir else self.state_dir / "guides"
            result["guide"] = self._write_build_guide(spec, target, layout, 560, open_in_browser, [])
        args = {"output_dir": output_dir, "open_in_browser": open_in_browser, "render": render}
        return self._log_build_check(project, "calibration_coupon", args, result)

    def save_printer_profile(self, measured, project=""):
        """Save the profile derived from this project's private coupon readings."""
        project = project or "default"
        profile = fits.profile_from_measurements(measured)
        fits.save_printer_profile(self._printer_dir(project), profile)
        return self._log_build_check(project, "printer_profile", {"measured": measured},
                                     {"profile": profile, "label": profile["label"], "verdict": "PASS"})

    def record_measurement(self, measurement, project=""):
        """Insert or replace one dated part-id:dimension observation in private state."""
        project = project or "default"
        contributor = fits.measurement_contributor(measurement)
        with self._directory_lock(".measurements.lock"):
            records = fits.load_measurements(self.state_dir, project)["measurements"]
            records = [record for record in records if record["key"] != measurement["key"]]
            fits.save_measurements(self.state_dir, project, [*records, measurement])
        return self._log_build_check(project, "record_measurement", {"measurement": measurement},
                                     {"contributor": contributor, "label": contributor["label"], "verdict": "PASS"},
                                     measurement["key"].partition(":")[0])

    def list_measurements(self, project=""):
        """Return this project's private measurement snapshot."""
        project = project or "default"
        result = fits.load_measurements(self.state_dir, project)
        labels = [fits.measurement_contributor(row)["label"] for row in result["measurements"]]
        result.update(label=fits.weakest(*labels) if labels else "UNKNOWN", verdict="PASS")
        return self._log_build_check(project, "list_measurements", {}, result)

    def check_display_path(self, config, project="", part=""):
        """Check display focus and sampled clipping with recursively resolved inputs."""
        project = project or "default"
        resolved = self._dimension_inputs(config, project, strict=False)
        result = self._display_path(resolved)
        return self._log_build_check(project, "display_path", {"config": config}, result, part)

    @property
    def review_cache(self):
        """Content-addressed gate results under the private state directory."""
        import review_cache

        cache = self.__dict__.get("_review_cache")
        if cache is None or cache.directory != self.state_dir / "review-cache":
            cache = self.__dict__["_review_cache"] = review_cache.ResultCache(self.state_dir / "review-cache")
        return cache

    def _cached(self, gate, inputs, compute):
        return self.review_cache.get_or_compute(gate, inputs, compute)

    def _display_path(self, resolved):
        """Display-path optics on already-resolved inputs, through the result cache."""
        return self._cached("optics.check_display_path", resolved, lambda: optics.check_display_path(resolved))

    def _replay_input(self, value, project="", *, bounded=False, max_limit=False):
        if isinstance(value, list):
            return [self._replay_input(item, project, bounded=bounded) for item in value]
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
            label, evidence = result["label"], result["evidence"]
            if max_limit and datum.get("max") is not None and datum.get("min") is None:
                lo = hi = datum["max"]
            elif bounded and not {"min", "max"} <= datum.keys() and label != "UNKNOWN":
                if "min" in datum or "max" in datum or datum.get("typ") is None:
                    raise ValueError(f'{value["sheet"]}.{value["path"]} needs both production bounds or a bounded observation')
                label = part_sheets.weakest(label, "ESTIMATED")
                evidence += " (typical only; screening estimate)"
            if lo is None or hi is None or result["label"] == "UNKNOWN":
                raise ValueError(f'{value["sheet"]}.{value["path"]} needs finite bounds for the physics check')
            return {"min": lo, "max": hi, "unit": datum["unit"], "label": label, "why": evidence,
                    "source": {**value, "evidence": evidence}}
        if bounded and "measurement" in value:
            if value.keys() != {"measurement"}:
                raise ValueError("A measurement reference accepts only the measurement key")
            reading = self._dimension_inputs(value, project, strict=False)
            if reading["label"] == "UNKNOWN":
                raise ValueError(f'Record bounded measurement {value["measurement"]} before running this check')
            return {**reading, "min": reading["value"] - reading["minus"], "max": reading["value"] + reading["plus"]}
        if {"part", "dim"} <= value.keys():
            if value.keys() != {"part", "dim"} or not all(isinstance(item, str) for item in value.values()):
                raise ValueError("A dimension reference needs a model ID in part and a dimension name in dim")
            dimensions = self.describe_part(value["part"], project=project).get("dims", {})
            if value["dim"] not in dimensions:
                raise ValueError(f'{value["part"]} has no recipe dimension {value["dim"]!r}')
            dimension = dimensions[value["dim"]]
            return {**dimension, "source": {**value, "evidence": dimension.get("why")}}
        if "volume_of" in value:
            import geometry
            import parts3d

            recipe = parts3d.build(value["volume_of"], self.state_dir / "models", **self._fit_state(project))
            if not recipe.get("printable"):
                raise ValueError("Volume evidence needs a printable solid")
            return {"value": geometry.solid_volume(geometry.tessellate(recipe)), "unit": "mm³", "label": "CALCULATED",
                    "source": {"part": value["volume_of"], "method": "Signed tetrahedra of current tessellated solid"}}
        if "calculation" in value:
            operation = value["calculation"]
            operands = [self._replay_input(x, project, bounded=bounded) for x in value["operands"]]
            quantities = [mechanics.from_input(x, x["unit"]) for x in operands]
            first, *rest = quantities
            for quantity in rest:
                if operation == "sum":
                    first = first + quantity
                elif operation == "product":
                    first = first * quantity
                elif operation == "quotient":
                    first = first / quantity
                else:
                    raise ValueError(f"Unknown replay calculation {operation!r}")
            low, high = first.to(value["unit"])
            return {"min": low, "max": high, "unit": value["unit"], "label": first.label,
                    "source": {"calculation": operation, "operands": operands}}
        if bounded and value.keys() & {"value", "min", "max"}:
            return mechanics.estimate_input(value)
        return {key: item if bounded and key == "source" else self._replay_input(item, project, bounded=bounded)
                for key, item in value.items()}

    @staticmethod
    def _replay_basis(value, basis, seen=frozenset()):
        if isinstance(value, list):
            return [HardwareAgent._replay_basis(x, basis, seen) for x in value]
        if isinstance(value, dict):
            if value.keys() == {"basis"}:
                key = value["basis"]
                if key in seen:
                    raise ValueError(f"Cyclic replay basis {key}")
                return HardwareAgent._replay_basis(basis[key], basis, seen | {key})
            return {key: HardwareAgent._replay_basis(x, basis, seen) for key, x in value.items()}
        return value

    @staticmethod
    def _beam_anchors(anchors):
        def vector(value):
            return (isinstance(value, list) and len(value) == 3 and
                    all(type(component) in (int, float) and math.isfinite(component) for component in value))

        def point(value):
            return (isinstance(value, str) and all(value.partition(":"))) or vector(value)

        if isinstance(anchors, dict):
            load = anchors.get("load")
            step = anchors.get("step")
            if (isinstance(anchors.get("part"), str) and anchors["part"] and point(anchors.get("support"))
                    and point(anchors.get("tip")) and isinstance(load, dict) and point(load.get("at"))
                    and vector(load.get("dir")) and any(load["dir"])
                    and (step is None or type(step) is int and step >= 1)):
                return {"part": anchors["part"], "support": anchors["support"], "tip": anchors["tip"],
                        "load": {key: load[key] for key in ("at", "dir")}, "step": step}
        raise ValueError("Beam anchors need part, support and tip points, and load with at and a nonzero dir. "
                         "Points use XYZ or part:port. The optional step is one-based.")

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
        native = {"solve_fit": "fit", "check_screw_engagement": "screw_engagement",
                  "get_calibration_coupon": "calibration_coupon", "save_printer_profile": "printer_profile",
                  "record_measurement": "record_measurement", "list_measurements": "list_measurements",
                  "check_display_path": "display_path"}
        checks.update(native)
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
                args = self._replay_basis(args, spec.get("basis", {}))
                resolve_in_check = tool == "physics_check" and (row["check"] in mechanics.SOURCED_CHECKS or args.get("uncovered"))
                resolved = args if tool in native or resolve_in_check else self._replay_input(args, project)
                if "anchors" in run:
                    if row["check"] != "cantilever" or tool not in ("physics_check", "beam_bending"):
                        raise ValueError("Beam anchors belong on a cantilever run")
                    resolved["anchors"] = self._beam_anchors(run["anchors"])
                result = self.call(tool, {**resolved, "project": project})
                row["id"] = result["id"] if tool == "waive_physics_check" else result["ledger"]["id"]
                row["label"] = "WAIVED" if tool == "waive_physics_check" else result["ledger"]["label"]
                row["verdicts"] = physics_ledger._verdicts(result)
            except (ValueError, TypeError, KeyError, ArithmeticError, OSError) as exc:
                row["error"] = str(exc)
        return {"project": project, "rows": rows}

    def plan_physics_checks(self, features):
        plan = physics_ledger.plan_checks(features)
        return plan | self.sheets.category_vocabulary()

    def require_part_sheet(self, part, category, purpose=""):
        """Accuracy gate: return a complete sourced sheet, or a precise brief of what to fetch before answering."""
        hits = self.sheets.find(part)
        if not hits:
            return self.sheets.research_brief(part, category, purpose, "No sheet in the library for this exact part")
        sid = hits[0]
        sheet = self.sheets.sheets[sid]
        match = self.sheets.match_kind(part, sid)
        if match == "partial" or (part != sid and sum(self.sheets.match_kind(part, h) == match for h in hits) > 1):
            return {"status": "CONFIRM_EXACT_PART", "query": part, "candidates": [
                        {"sheet_id": h, "part_number": self.sheets.sheets[h]["identity"].get("part_number"),
                         "manufacturer": self.sheets.sheets[h]["identity"].get("manufacturer")} for h in hits[:5]],
                    "instruction": ("Only a generic name matched. Ask the user for the exact maker and part (one short question, "
                                    "with these candidates as choices). Values from one brand or variant must not be used for "
                                    "another. If it is a candidate, call find_part/require_sheet again with its part number; "
                                    "otherwise treat it as a new part (BLOCKED_NEEDS_DATASHEET flow).")}
        requested = self.sheets.category(category)
        actual = self.sheets.category(sheet["category"])
        broad = {"battery": {"battery_lipo", "battery_li_ion", "battery_coin_cell"},
                 "motor": {"bldc_motor", "dc_gearmotor", "stepper_motor", "servo"}}
        category_ok = requested in ("generic", actual) or actual in broad.get(requested, ())
        comp = self.sheets.completeness(sheet)
        requested_comp = self.sheets.completeness(sheet, requested)
        source_problems = self.sheets.check_sources(sheet)
        citation = sheet.get("review", {}).get("citations", {})
        if self.sheets.origin[sid] == "user":
            for source in sheet["sources"]:
                ident = source["id"]
                evidence = citation.get("provenance", {}).get(ident, {})
                if source["type"] != "measurement" and not (
                    evidence.get("url") == source.get("url") and evidence.get("verified", 0) > 0 and
                    re.fullmatch(r"[0-9a-f]{64}", evidence.get("sha256", "")) and
                    (evidence.get("origin") == "url" or
                     evidence.get("origin") == "local" and evidence.get("binding") in ("url_download", "library_pin"))
                ):
                    source_problems.append(f"Cited source {ident} was not verified against its official PDF. "
                                           "Use its HTTPS PDF URL or a matching private copy with a recorded hash.")
        if not category_ok:
            source_problems.append(f"Sheet category {actual} does not satisfy requested category {requested}.")
        result = {"sheet_id": sid, "origin": self.sheets.origin[sid], "category": sheet["category"],
                  "review": sheet.get("review", {}).get("status"), "completeness": comp, "source_problems": source_problems,
                  "other_matches": hits[1:], "match": self.sheets.match_kind(part, sid)}
        if not comp["complete"] or source_problems:
            research_category = actual if comp["category_known"] and category_ok else requested
            brief = self.sheets.research_brief(part, research_category, purpose, "Sheet exists but is incomplete or badly sourced")
            target = comp if research_category == actual else requested_comp
            if target["category_known"]:
                brief["must_extract"] = target["missing_required"]
            if not comp["category_known"]:
                brief["reason"] = f"Submitted category {actual!r} has no requirements. Use the exact part category and resubmit."
            if not category_ok:
                result["completeness"] = {**comp, "complete": False}
            return {**result, **brief}
        if match == "prefix":
            return {**result, "status": "CONFIRM_EXACT_PART",
                    "instruction": "Confirm the exact order code or select the sheet ID before using any values."}
        result["status"] = "OK"
        result["instruction"] = ("Use only values from this sheet (find_part/sheet / find_part/value) and report their labels. "
                                 + ("This sheet was submitted in a session and is not reviewed yet: say so." if result["origin"] == "user" else ""))
        return result

    # ---- detailed 3D part recipes, cached privately

    def list_part_models(self):
        import parts3d

        cache = self.state_dir / "models"
        models = {}
        for ident, entry in parts3d.registry().items():
            source = entry.get("source") or {}
            models[ident] = {"label": entry["label"], "lod": parts3d.model_lod(entry),
                             "source": source.get("type"), "licence": source.get("licence"),
                             "cached": (cache / f"{ident}.json").is_file()}
            if entry.get("part_model"):
                models[ident].update(origin="library", review="reviewed")
        for ident, doc in part_models.submitted(cache).items():
            if ident not in models:
                models[ident] = {"label": doc.get("label", ident), "lod": part_models.lod(doc), "source": "part_model",
                                 "licence": doc.get("licence"), "origin": "user", "review": "submitted_unreviewed"}
        import printed

        return {"models": models, "families": parts3d.families(), "generators": printed.describe_generators(),
                "instruction": ("Use shape 'model' with a model ID or with family and params. Target ports as '<partId>:<port>'. "
                                "A board or module that is not listed needs a part model: find_part/model('template'), "
                                "then add_part/model. A printed part uses a generator (enclosure, bracket, clip, printed_standoff, "
                                "hinge, plate, rib) as its family; its openings are solved with the project printer profile.")}

    def fetch_part_model(self, model_id):
        """Describe a registered part recipe; 'template' returns the part-model template, and a part-model ID adds its document."""
        if model_id == "template":
            import printed

            return {**part_models.template(), "printed_part": printed.template()}
        result = self.describe_part(model_id)
        doc, origin = part_models.find(model_id, self.state_dir / "models")
        if doc:
            result.update(part_model=doc, origin=origin)
        return result

    def describe_part(self, ref, project=""):
        """Describe the dimensions, named ports and provenance of a model ID or family with params."""
        import parts3d

        state = self._fit_state(project) if project else {}
        return parts3d.describe(ref, self.state_dir / "models", **state)

    def submit_part_model(self, model, save=True):
        """Validate a part model (sunday.part-model/v1) researched from the maker's drawing; save it privately if it passes."""
        import parts3d

        if not isinstance(model, dict):
            raise ValueError("model must be an object (sunday.part-model/v1); get one from find_part/model('template')")
        model.setdefault("schema", part_models.SCHEMA)
        ident = model.get("id")
        errors = part_models.validate(model, self.sheets)
        if isinstance(ident, str) and (ident in part_models.library() or ident in parts3d.registry()):
            errors.insert(0, {"path": "id", "error": f"{ident} already exists in the reviewed library; "
                                                     "choose another id or submit corrections as a repository change"})
        if errors:
            return {"status": "REJECTED", "errors": errors,
                    "instruction": ("Fix each field from the maker's mechanical drawing, then resubmit. Never guess a number: "
                                    "mark a dimension approximate with the reason only when no drawing gives it.")}
        model = deepcopy(model)
        model.setdefault("review", {})["status"] = "submitted_unreviewed"
        cache = self.state_dir / "models"
        recipe = parts3d.part_model_recipe(model, "user", self.sheets)
        path = None
        if save:
            folder = part_models.user_dir(cache)
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{ident}.json"
            write_json(path, model)
        estimated = recipe["provenance"].get("approximate", [])
        return {"status": "SAVED" if save else "VALID", "model_id": ident, "path": str(path) if path else None,
                "origin": "user", "review": "submitted_unreviewed", "lod": recipe["lod"], "bbox": recipe["bbox"],
                "ports": sorted(recipe["ports"]), "approximate": estimated,
                "instruction": (f"Use it as the part's model: '{ident}' and render the guide again; it replaces the placeholder. "
                                "Say it is unreviewed. Dimensions marked approximate are ESTIMATED: report them so.")}

    # ---- datasheet fetching and citation checks (PDFs live in the private state dir, never the repo)

    def _pdf(self, source):
        return citations.fetch_pdf(source, self.state_dir / "datasheets")

    def fetch_datasheet(self, source, pages="", find=None):
        """Download an official datasheet PDF (https) or open a local one; return page-marked text to extract from."""
        path, sha = self._pdf(source)
        out = citations.extract(path, pages, find)
        return {"source": source, "sha256": sha, **out,
                "instruction": ("Cite pages as the PDF page numbers shown in the markers (or set the source's page_offset). "
                                "Numbers in drawings are not in the text: use add_part/page to read them.")}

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

    def _local_citation_binding(self, url, sha):
        if sha == citations.downloaded_hash(url, self.state_dir / "datasheets"):
            return "url_download"
        for sid, sheet in self.sheets.sheets.items():
            if self.sheets.origin[sid] == "library":
                pinned = sheet.get("review", {}).get("citations", {}).get("pdf_sha256", {})
                if any(source.get("url") == url and pinned.get(source["id"]) == sha for source in sheet["sources"]):
                    return "library_pin"
        return None

    def verify_part_citations(self, sheet_id="", sheet=None, pdfs=None):
        """Check every stated number in a sheet appears on its cited page of the official PDF."""
        if sheet is None:
            sheet = self.sheets.require(sheet_id)
        pdfs = pdfs or {}
        texts, provenance, unavailable = {}, {}, {}
        for src in sheet.get("sources", []):
            sid, url = src.get("id"), src.get("url")
            if src.get("type") == "measurement":
                continue
            try:
                if not isinstance(url, str) or not url.startswith("https://"):
                    raise ValueError("Cite the official HTTPS document URL")
                target = pdfs.get(sid) or url
                local = target != url
                if local and re.match(r"https?://", str(target), re.I):
                    raise ValueError("A PDF URL must match the cited document URL")
                path, sha = self._pdf(target)
                pages = citations.page_texts(path, sha256=sha)
                evidence = provenance[sid] = {"origin": "local" if local else "url", "sha256": sha, "url": url}
                if local:
                    if not citations.identifies_part(pages, sheet.get("identity", {})):
                        raise ValueError("Local PDF text must identify this manufacturer and part number")
                    evidence["binding"] = self._local_citation_binding(url, sha)
                    if not evidence["binding"]:
                        raise ValueError("Local PDF SHA-256 has no matching HTTPS download or reviewed library pin for this URL")
                texts[sid] = pages
            except Exception as error:  # include unreadable and unavailable documents in the report
                unavailable[sid] = str(error)[:300]
        report = citations.verify_sheet_text(sheet, texts)
        hashes = {}
        for sid, evidence in provenance.items():
            evidence["verified"] = sum(row["status"] == "verified" and row["source"] == sid for row in report["results"])
            if evidence["verified"]:
                hashes[sid] = evidence["sha256"]
        status = ("local_copy_unreviewed" if any(e["origin"] == "local" and sid not in texts
                                                 for sid, e in provenance.items()) else
                  "verified_local_copy" if hashes and any(provenance[sid]["origin"] == "local" for sid in hashes) else
                  "verified" if hashes else "unverified")
        report.pop("results") if len(report["results"]) > 80 else None
        return {**report, "status": status, "pdf_sha256": hashes, "provenance": provenance,
                "unavailable_sources": unavailable}

    def submit_part_sheet(self, sheet, save=True, verify_citations=True, pdfs=None):
        """Validate a sheet extracted from an official source; save it to the private sheet library if it passes."""
        if not isinstance(sheet, dict):
            raise ValueError("sheet must be an object")
        sheet = deepcopy(sheet)
        sheet.setdefault("schema", part_sheets.SCHEMA)
        sheet.setdefault("review", {}).pop("citations", None)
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
                                        "(add_part/datasheet / add_part/page), fix the value or page, then resubmit. "
                                        "Use citation_note only for honest transcriptions such as unit conversions or drawings.")}
            citations.stamp(sheet, cite, datetime.now(timezone.utc).date().isoformat())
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
        return {"status": "SAVED" if comp["complete"] else "SAVED_INCOMPLETE", "sheet_id": sid, "path": str(path) if path else None,
                "citations": None if cite is None else {k: cite[k] for k in ("status", "checked", "counts", "provenance", "unavailable_sources")},
                "values": sum(counts.values()), "unknown_values": counts.get("unknown", 0), "completeness": comp,
                "instruction": ("Run find_part/require_sheet before using these values. Preserve each value's label and mention that the sheet is unreviewed."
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

    def design_brief(self, project="", parts=None, arrange=None, openings=None, keep_outs=None, box=None, title=""):
        """Write the design brief for the inside stage from measurements, sheets and fits, and draw a plain box from it.

        With only project, read the saved brief. Each part gives its size along x (left to right), y (up) and z (front
        to back) as a measurement key, a sheet value or a labelled caller number."""
        import parts3d

        project = _build_project(project, None)
        if parts is None:
            if any(value is not None for value in (arrange, openings, keep_outs, box)):
                raise ValueError("Pass parts with their sizes to work out a brief, or only project to read the saved one.")
            saved = self.briefs.load(project)
            if saved is None:
                raise ValueError(f"No design brief is saved for {project}. Call calculate with action brief and the parts "
                                 "that go inside, each with its size.")
            return saved
        request = design_brief.parse(parts, arrange, openings, keep_outs, box)
        printers = self._printer_dir(project)
        profile = fits.load_printer_profile(printers)

        def resolve(ref, name):
            return self._dimension_inputs(ref, project, strict=True)

        def solve(mating, kind, play_limit):
            return self._solve_fit(mating, kind, play_limit, None, project)

        brief = design_brief.work_out(project, request, resolve=resolve, solve=solve, profile=profile,
                                      profile_saved=(printers / "printer-profile.json").is_file(), title=title)
        if brief["status"] == "READY":
            state = self._fit_state(project)

            def build(params):
                return parts3d.build({"family": "enclosure", "params": params}, self.state_dir / "models", **state)

            made = design_brief.make_box(brief, request, build=build, profile=profile,
                                         lid_pair=lambda box, lid: part_sheets.slide_lid_pair(box, lid, profile))
            if made:
                files = design_brief.write_prints(self.briefs.prints / self.briefs.key(project), *made)
                brief["print_files"] = {name: str(path) for name, path in files.items()}
                brief["mesh_check"] = design_brief.mesh_check(brief, *made, files)
                if brief["mesh_check"]["status"] != "PASS":
                    wrong = [row["item"] for row in brief["mesh_check"]["checks"] if row["status"] != "PASS"]
                    brief["problems"].append("The drawn box does not match the brief: " + (", ".join(wrong) or "mesh topology") + ".")
                    brief["status"] = "BLOCKED"
                else:
                    brief["guide"] = design_brief.guide(brief, request)
        brief.pop("_vents", None)
        brief["stage"] = self.stages.summary(self.stages.load(project))
        if brief["status"] == "READY":
            brief["next"] = ("Pass guide to show_steps with action concept, then help the user print, test-fit and close the box. "
                             "Save each test with my_parts, action stage." if brief["stage"]["stage"] == "inside" else
                             f"The project is at the {brief['stage']['stage']} stage. Show the box steps as a draft; their tests "
                             "count once the project reaches the inside stage.")
        elif brief["needs"]:
            brief["next"] = "Ask the user to measure each key in needs and save it with my_parts, action measure. Then call again."
        self.briefs.save(project, brief)
        self._record_brief(project, brief, profile_file=printers / "printer-profile.json")
        return brief

    def _record_brief(self, project, brief, profile_file):
        """Change records for the brief, its STL export and its mesh check."""
        saved = self.briefs.load(project)
        keys = sorted({(i["source"].get("measured") or {}).get("key") if isinstance(i["source"].get("measured"), dict)
                       else i["source"].get("measured") for i in saved["items"] if i["source"].get("measured")} - {None})
        by_key = {row["key"]: row for row in fits.load_measurements(self.state_dir, project)["measurements"]}
        inputs = [records.entry(f"measurement {key}", "measurement", records.sha_json(by_key[key]) if key in by_key else None,
                                key=key) for key in keys]
        inputs.append(records.entry("printer profile", "printer_profile", records.sha_file(profile_file), path=str(profile_file)))
        boards = sorted({i["source"]["file"] for i in saved["items"] if i["source"].get("pcb") and i["source"].get("file")})
        inputs += [records.entry(Path(path).name, "file", records.sha_file(path), path=path, source="pcb_export")
                   for path in boards]
        self.records.write(project, "brief", inputs, [records.entry("design brief", "brief", records.brief_digest(saved))])
        if saved.get("print_files"):
            files = [records.entry(f"{name}.stl", "file", records.sha_file(path), path=path, source="box_stl")
                     for name, path in saved["print_files"].items()]
            self.records.write(project, "box_stl", [records.entry("box drawing parameters", "brief_part",
                                                                  records.sha_json(saved["enclosure"]), key="enclosure",
                                                                  source="brief")],
                               [{k: v for k, v in row.items() if k != "from"} for row in files])
            self.records.write(project, "mesh_check",
                               [*files, records.entry("brief items", "brief_part", records.sha_json(saved["items"]), key="items",
                                                      source="brief")],
                               [records.entry("mesh check result", "brief_part", records.sha_json(saved["mesh_check"]),
                                              key="mesh_check")])

    def _record_hash(self, project, row):
        """The hash of a recorded input or output as it is now. None when it is gone."""
        kind = row["kind"]
        if kind == "file" or kind == "printer_profile":
            return records.sha_file(row["path"])
        if kind == "measurement":
            found = next((m for m in fits.load_measurements(self.state_dir, project)["measurements"] if m["key"] == row["key"]), None)
            return None if found is None else records.sha_json(found)
        saved = self.briefs.load(project)
        if saved is None:
            return None
        if kind == "brief":
            return records.brief_digest(saved)
        return records.sha_json(saved[row["key"]]) if row["key"] in saved else None

    def check_impact(self, project=""):
        """List the checks a change has made stale: every recorded input and output is hashed again and compared."""
        project = _build_project(project, None)
        return records.impact(project, self.records.load_all(project), lambda row: self._record_hash(project, row))

    def readback(self, project="", file="", lid_file="", part=""):
        """Measure a box STL (and lid STL) or a KiCad board file against the saved design brief.

        With no file, read Sunday's own box.stl and lid.stl for the brief. A .kicad_pcb file needs part, the brief part
        the board is. Saves the report and a change record."""
        project = _build_project(project, None)
        brief = self.briefs.load(project)
        if brief is None or brief["status"] != "READY":
            raise ValueError("Readback needs a READY design brief. Call calculate with action brief first"
                             + ("." if brief is None else f"; the saved brief is {brief['status']}."))
        for name, value in (("file", file), ("lid_file", lid_file), ("part", part)):
            if not isinstance(value, str):
                raise ValueError(f"{name} must be text")

        def checked(path, suffixes):
            path = Path(path).expanduser()
            if path.suffix.lower() not in suffixes:
                raise ValueError(f"{path.name} must be a {' or '.join(suffixes)} file")
            if not path.is_file():
                raise ValueError(f"No file at {path}")
            if path.stat().st_size > 64 * 1024 * 1024:
                raise ValueError(f"{path.name} is over 64 MiB")
            return path.resolve()
        sources = {"box_stl": {str(Path(v).resolve()) for v in (brief.get("print_files") or {}).values()}}
        stage = self.stages.load(project)["stage"]
        if file.lower().endswith(".kicad_pcb"):
            if lid_file:
                raise ValueError("A board file is read on its own; leave lid_file out.")
            path = checked(file, (".kicad_pcb",))
            pcb = kicad_sexpr.read_pcb(path)
            report = readbacks.pcb_readback(brief, pcb, part)
            target, kicad, files = f"pcb-{part}", pcb["kicad"], {"board": path}
        else:
            if part:
                raise ValueError("part is only for a .kicad_pcb file.")
            if file:
                files = {"box": checked(file, (".stl",))}
                if lid_file:
                    files["lid"] = checked(lid_file, (".stl",))
            elif lid_file:
                raise ValueError("Give the box file as file, with the lid as lid_file.")
            else:
                saved = brief.get("print_files") or {}
                files = {name: checked(saved[name], (".stl",)) for name in ("box", "lid") if name in saved}
                if "box" not in files:
                    raise ValueError("The brief has no box file. Call calculate with action brief again.")
            report = readbacks.box_readback(brief, files["box"], files.get("lid"))
            target, kicad = "box", None
        made = {str(path): ("Sunday (calculate/brief)", "box_stl") for path in sources["box_stl"]}
        exported = self.pcbs.load(project)
        if exported and exported["status"] == "EXPORTED":
            made[str(Path(exported["files"]["board"]).resolve())] = ("Sunday (plan_wiring/schematic)", "pcb_export")
        self._save_readback(project, brief, report, target, stage, files, made, kicad)
        report["next"] = ("Tell the user what failed and by how much, change the drawing and call readback again."
                          if report["status"] == "FAIL" else
                          "Call show_steps with action parts_panel and the project to show the result on the parts page."
                          + (" A custom casing counts for the casing stage only when calculate, action casing, drew and "
                             "checked it." if stage == "casing" else ""))
        return report

    def _save_readback(self, project, brief, report, target, stage, files, made, kicad=None):
        """Finish, save and record a readback. made maps a file path to (who made it, the check that wrote it)."""
        hashed = {name: {"path": str(path), "sha256": records.sha_file(path), "made_by": made.get(str(path), ("given",))[0]}
                  for name, path in files.items()}
        readbacks.finish(report, project=project, target=target, stage=stage, files=hashed,
                         brief_saved_at=brief.get("saved_at", ""))
        saved_at = self.readbacks.save(project, target, report)
        inputs = [records.entry("design brief", "brief", records.brief_digest(brief), source="brief")]
        inputs += [records.entry(Path(row["path"]).name, "file", row["sha256"], path=row["path"],
                                 **({"source": made[row["path"]][1]} if row["path"] in made else {}))
                   for row in hashed.values()]
        words = {"box": "box files", "casing": "custom casing files"}.get(target, "board file")
        self.records.write(project, f"readback-{target}", inputs,
                           [records.entry("readback report", "file", records.sha_file(saved_at), path=str(saved_at))],
                           kicad=kicad, what=f"Readback of the {words} (check_build/readback)")
        report["path"] = str(saved_at)
        report["show_user"] = (f"Readback {report['status']}: {report['counts']['PASS']} pass, {report['counts']['FAIL']} fail, "
                               f"{report['counts']['NOT_MEASURED']} not measured."
                               + (" " + " ".join(report["failures"][:4]) if report["failures"] else ""))
        return report

    # ---- custom casing with the optional CAD runtime

    def cad_runtime(self, project=""):
        """Whether the optional CAD runtime (build123d) is set up, which versions, and the download it needs."""
        status = self.cad.status()
        if project:
            status["stage"] = self.stages.summary(self.stages.load(_build_project(project, None)))
        return status

    def prepare_cad_runtime(self, project="", agree=False, wait=False):
        """Set up the CAD runtime. Only at the casing stage, and only with agree true after the user said yes to the
        download. Without agree it returns the download estimate and the question to ask."""
        project = _build_project(project, None)
        if not isinstance(agree, bool) or not isinstance(wait, bool):
            raise ValueError("agree and wait must be true or false")
        status = self.cad.status()
        stage = self.stages.summary(self.stages.load(project))
        size = status["download"]
        if stage["stage"] not in ("casing", "pcb"):
            return {"status": "REFUSED", "stage": stage, "download": size, "runtime": status["status"],
                    "say": (f"The CAD runtime is set up only at the casing stage, or at the pcb stage to refit the casing. "
                            f"This project is at {stage['stage']}. "
                            + cad_runtime.FALLBACK),
                    "next": "Finish this stage with check_build, action stage_gate, and ask the user before moving on."}
        if status["status"] == "READY":
            return {**status, "stage": stage}
        if agree is not True:
            return {"status": "NEEDS_AGREEMENT", "stage": stage, "download": size, "path": status["path"],
                    "ask": (f"A custom casing needs a separate CAD toolkit, build123d {cad_runtime.PINS['build123d']}. It is "
                            f"about {size['download_mb']} MB to download and {size['disk_mb']} MB on disk (an estimate from "
                            f"one Windows setup), kept at {status['path']}, outside your project. Download it now?"),
                    "next": "Ask the user the question in ask. Only after they say yes, call again with agree true."}
        result = self.cad.prepare(wait=wait)
        result["stage"] = stage
        if result["status"] == "FAILED":
            result["next"] = "Tell the user the plain box from the inside stage still works. Offer to try again later."
        return result

    def custom_casing(self, project="", script="", timeout_s=casings.TIMEOUT_S):
        """Run a model-written build123d casing script with the brief's numbers as the read-only `sunday` object,
        export STL and STEP, and measure them with readback. With no script, run the last saved one again."""
        project = _build_project(project, None)
        if not isinstance(script, str):
            raise ValueError("script must be build123d code as text")
        if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)) or not 5 <= timeout_s <= casings.TIMEOUT_MAX_S:
            raise ValueError(f"timeout_s must be 5 to {casings.TIMEOUT_MAX_S} seconds")
        brief = self.briefs.load(project)
        if brief is None or brief["status"] != "READY":
            raise ValueError("A custom casing needs a READY design brief. Call calculate with action brief first.")
        stage = self.stages.summary(self.stages.load(project))
        if stage["stage"] not in ("casing", "pcb"):
            return {"status": "REFUSED", "stage": stage,
                    "say": f"Custom casings are the casing stage (and its refit round the board at the pcb stage). "
                           f"This project is at {stage['stage']}.",
                    "next": "Finish this stage and ask the user before moving on."}
        saved = self.casings.load(project)
        if not script:
            if saved is None or not Path(saved["files"].get("script", "")).is_file():
                raise ValueError("Pass script, the build123d code for the casing. No earlier script is saved.")
            script = Path(saved["files"]["script"]).read_text(encoding="utf-8")
        found = casings.static_check(script)
        if found:
            return {"status": "REFUSED", "problems": found, "stage": stage,
                    "say": "The casing script was not run: it uses something that is not CAD.",
                    "next": "Remove each problem listed and call again. Use only build123d and the numbers in sunday."}
        runtime = self.cad.status()
        if runtime["status"] != "READY":
            return {"status": "NO_RUNTIME", "runtime": runtime, "stage": stage,
                    "say": runtime["say"] if runtime["status"] != "NOT_PREPARED" else
                    "The CAD runtime is not set up. " + cad_runtime.FALLBACK,
                    "next": "Call calculate with action prepare_cad_runtime and the project. It asks before downloading."}
        profile = fits.load_printer_profile(self._printer_dir(project))
        values = casings.params(brief, profile)
        result, scratch = casings.run_job(self.cad.python, Path(__file__).with_name("cad_runner.py"), script, values, timeout_s)
        try:
            if result.get("status") != "OK":
                where = f" Line {result['line']}: {result.get('text', '')}" if result.get("line") else ""
                return {"status": "SCRIPT_ERROR" if result.get("status") == "SCRIPT_ERROR" else result.get("status", "ERROR"),
                        "error": result.get("error", ""), "line": result.get("line"), "text": result.get("text", ""),
                        "seconds": result.get("seconds"), "log": result.get("log", "")[-1500:], "stage": stage,
                        "say": "The casing script did not finish." + where,
                        "next": "Fix the script from error and line, then call again. Nothing was saved."}
            files = self.casings.keep(project, result["out"], script)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        versions = result["versions"]
        lifts = {name: row["lift"] for name, row in result["parts"].items()}
        outputs = [records.entry(Path(path).name, "file", records.sha_file(path), path=path)
                   for key, path in files.items() if key != "script"]
        self.records.write(project, "casing_export",
                           [records.entry("casing.py", "file", records.sha_file(files["script"]), path=files["script"]),
                            records.entry("design brief", "brief", records.brief_digest(brief), source="brief")],
                           outputs, tools={k: versions.get(k) for k in ("build123d", "ocp", "python")},
                           what="Custom casing STL and STEP files from the casing script (calculate/casing)")
        stl = {"box": Path(files["box_stl"]), **({"lid": Path(files["lid_stl"])} if "lid_stl" in files else {})}
        try:
            report = readbacks.box_readback(brief, stl["box"], stl.get("lid"),
                                            casing={"lifts": lifts, "walls": values["walls"]})
        except ValueError as exc:
            report = {"items": [], "failures": [f"Readback could not read the casing: {exc}"], "mesh": {}, "frame": {}}
        made = {str(path): ("Sunday (calculate/casing)", "casing_export") for path in stl.values()}
        self._save_readback(project, brief, report, "casing", stage["stage"], stl, made)
        record = {"schema": casings.SCHEMA, "project": project, "status": report["status"],
                  "script_sha256": casings.sha_text(script), "files": files, "lifts": lifts, "versions": versions,
                  "readback": report["path"], "stage": stage["stage"], "warnings": result.get("warnings", []),
                  "seconds": result.get("seconds"), "parts": result.get("parts", {})}
        self.casings.save(project, record)
        passed = report["status"] == "PASS"
        out = {"status": report["status"], "stage": stage, "versions": versions, "seconds": result.get("seconds"),
               "warnings": result.get("warnings", []),
               "files": {key: {"path": path, "bytes": Path(path).stat().st_size} for key, path in files.items()},
               "readback": {k: report[k] for k in ("status", "counts", "failures", "not_measured", "path")},
               "fix": casings.fixes(report), "show_user": report["show_user"]}
        if report["frame"].get("box_shift"):
            out["guide"] = casings.guide(brief, report, stl, brief.get("title") or project, passed)
        out["next"] = ("Show guide with show_steps, action concept. Tell the user the casing passed readback on the drawn "
                       "file, not a print. Then the user prints and tries each test." if passed else
                       "Change the script to fix each row in fix (use the sunday numbers it names) and call again. "
                       "The guide stays a draft until readback passes.")
        return out

    def _casing_models(self, project):
        """Guide models made from the saved casing's STL files, in readback's measured frame."""
        saved = self.casings.load(project)
        report = self.readbacks.load(project, "casing")
        if saved is None or report is None or not report["frame"].get("box_shift"):
            return {}
        brief = self.briefs.load(project)
        box_path, lid_path = saved["files"]["box_stl"], saved["files"].get("lid_stl")
        key = (project, records.sha_file(box_path), records.sha_file(lid_path) if lid_path else None, report.get("at"))
        if key not in self._casing_recipes:
            shift = report["frame"]["box_shift"]
            lid_shift = casings.lid_shift(shift, saved["lifts"]) if lid_path else None
            box_ports, lid_ports = casings.ports(brief, report)
            provenance = {"type": "drawn", "generator": None, "url": None, "licence": "The user's own design",
                          "attribution": (f"Drawn by the host model with build123d {saved['versions'].get('build123d')}; "
                                          "measured by Sunday's readback"), "approximate": [], "sources": []}
            fit_rows = casings.fits(brief, report)
            box = casings.recipe(box_path, "box", shift, box_ports, "Printed casing",
                                 {**provenance, "sha256": records.sha_file(box_path)}, fit_rows["box"])
            for name, port in box["ports"].items():   # openings sit on the outside of their wall
                if name.startswith("opening_"):
                    k = next(i for i, d in enumerate(port["dir"]) if d)
                    port["at"][k] = box["bbox"]["max" if port["dir"][k] > 0 else "min"][k]
            models = {casings.BOX_MODEL: box}
            if lid_path:
                lid = casings.recipe(lid_path, "lid", lid_shift, lid_ports, "Printed casing lid",
                                     {**provenance, "sha256": records.sha_file(lid_path)}, fit_rows["lid"])
                lid["ports"]["lid_top"]["at"][1] = lid["bbox"]["max"][1]
                models[casings.LID_MODEL] = lid
            self._casing_recipes = {key: models}
        return self._casing_recipes[key]

    def _casing_waits_on(self, project):
        """None when the custom casing's readback passed at the casing stage and nothing it read has changed; else the
        fix. The plain box's readback never counts here: only a casing drawn and checked by calculate/casing does."""
        report = self.readbacks.load(project, "casing")
        if report is None or report["stage"] not in ("casing", "pcb"):
            return ("Draw the custom casing with calculate, action casing, while the project is at the casing stage. "
                    "Its readback must pass.")
        if report["status"] != "PASS":
            return ("The casing failed readback: " + " ".join(report["failures"][:3])
                    + " Fix the script and call calculate, action casing, again.")
        row = next((r for r in self.check_impact(project)["checks"] if r["check"] == "readback-casing"), None)
        if row is None or row["status"] != "CURRENT":
            return ("The casing readback is out of date: " + " ".join(row["why"] if row else ["no change record"])
                    + " Call calculate, action casing, again.")
        return None

    def _readback_panel(self, project):
        """The box readback for the parts page: each measured row, what was not measured, and whether it is stale.
        A custom casing's readback is shown instead of the plain box's when there is one."""
        target = "casing" if self.readbacks.load(project, "casing") is not None else "box"
        report = self.readbacks.load(project, target)
        if report is None:
            return None
        row = next((r for r in self.check_impact(project)["checks"] if r["check"] == f"readback-{target}"), None)
        stale = row is None or row["status"] != "CURRENT"
        measured = sorted((r for r in report["items"] if r["status"] != "NOT_MEASURED"), key=lambda r: r["status"] != "FAIL")
        return {"status": report["status"], "target": target, "stale": stale,
                "why": (row["why"] if row else ["No change record was found."]) if stale else [],
                "at": report.get("at", ""), "stage": report["stage"],
                "rows": [{"id": r["id"], "what": r["what"], "status": r["status"], "text": r["reason"]} for r in measured],
                "not_measured": [r["what"] for r in report["items"] if r["status"] == "NOT_MEASURED"]}

    def plan_perfboard(self, parts, nets, board="5x7", fixed=None, holes=None, keep_out=None):
        """Place parts on a perfboard hole grid, list the solder bridges and wires, and draft the soldering steps."""
        return perfboard.plan(board, parts, nets, fixed, holes, keep_out)

    def pin_contract(self, part=""):
        """A part's pin contract: pin numbers, names, types and pads, checked against the maker's table and Sunday's sheet."""
        if not str(part).strip():
            return {"contracts": self.pin_contracts.list(),
                    "instruction": "Pass part as a part number or contract id."}
        contract, origin, match, table, candidates = self.pin_contracts.find(part, self.sheets)
        if candidates:
            return {"status": "CHOOSE", "part": part, "candidates": candidates,
                    "instruction": "More than one contract fits. Ask which exact part and package the user has."}
        if contract is None:
            return {"status": "NOT_FOUND", "part": part, "contracts": self.pin_contracts.list(),
                    "instruction": ("No pin contract for this part. Its pins stay unknown. Read them from the maker's "
                                    "datasheet with add_part/datasheet, or add a contract with add_part/pin_contract.")}
        warnings = []
        if origin == "user":
            warnings.append("This contract was added privately and nobody has reviewed it.")
        if match == "same_pinout":
            warnings.append(f"No contract for {part} itself. The maker's datasheet says on page {table['covers']['page']}: "
                            f"\"{table['covers']['text']}\" Pins come from the {contract['part_number']} contract. Its pads "
                            f"are the {contract['footprint']} footprint and do not include {part}'s outline or antenna keep-out.")
        elif match == "sheet":
            warnings.append(f"Matched through the part sheet {contract['sheet']}. Check the package is {contract['package']}.")
        sheet_id = (table or {}).get("sheet") if match == "same_pinout" else contract.get("sheet") or (table or {}).get("sheet")
        sheet = self.sheets.sheets.get(sheet_id) if sheet_id else None
        return {"status": "FOUND", "part": part, "match": match, "origin": origin,
                "review": contract["review"]["status"], "contract": contract,
                "datasheet_check": (pin_contracts.compare_table(contract, table) if table else
                                    {"status": "not_compared", "reason": "Sunday has no maker pin table for this part."}),
                "sheet_check": (pin_contracts.compare_sheet(contract, sheet, table) if sheet else
                                {"status": "not_compared", "reason": "Sunday has no part sheet linked to this contract."}),
                "warnings": warnings,
                "instruction": ("Use these pin numbers and names exactly. Say what differed and what was not compared. "
                                "Pad positions are in the footprint's own frame.")}

    def submit_pin_contract(self, contract, save=True):
        """Validate a pin contract (sunday.pin-contract/v1) built from a CERN or KiCad library; save it privately if it passes."""
        if not isinstance(contract, dict):
            raise ValueError("contract must be an object (sunday.pin-contract/v1)")
        contract = deepcopy(contract)
        contract.setdefault("schema", pin_contracts.SCHEMA)
        contract.setdefault("review", {}).setdefault("status", "submitted_unreviewed")
        if not save:
            problems = pin_contracts.validate(contract)
            return {"status": "REJECTED" if problems else "VALID", "errors": problems}
        path, problems = self.pin_contracts.save(contract, write_json)
        if problems:
            return {"status": "REJECTED", "errors": problems,
                    "instruction": "Fix each field from the library files, then resubmit. Never guess a pin."}
        return {"status": "SAVED", "contract_id": contract["id"], "path": str(path), "review": "submitted_unreviewed",
                "instruction": "find_part/pins now serves it. Say it is unreviewed and private to this computer."}

    # ---- custom circuit board (pcb stage)

    def export_schematic(self, project="", parts=None, nets=None, holes=None, openings=None, quantity=5, title=""):
        """Export the wiring plan to a KiCad project, place and route the board, check it, and write the fab order.

        Only at the pcb stage. With only project, read the saved export. Nothing is uploaded, ordered or paid for."""
        import pcb
        import pcb_checks

        project = _build_project(project, None)
        if parts is None and nets is None:
            saved = self.pcbs.load(project)
            if saved is None:
                raise ValueError(f"No board is exported for {project}. Call plan_wiring with action schematic, the parts "
                                 "and the nets.")
            return saved
        stage = self.stages.summary(self.stages.load(project))
        if stage["stage"] != "pcb":
            return {"status": "REFUSED", "stage": stage,
                    "say": f"A custom circuit board is the pcb stage. This project is at {stage['stage']}.",
                    "next": "Finish this stage with check_build, action stage_gate, and ask the user before moving on."}
        if not isinstance(title, str):
            raise ValueError("title must be text")
        request = pcb.parse(parts, nets, holes, openings, quantity)
        lib = pcb.load_library(self.root)
        limits = lib["fab"]["limits"]
        if request["holes"].get("count"):
            drill = request["holes"]["drill"]
            if "caller" in drill:
                if isinstance(drill["caller"], bool) or not isinstance(drill["caller"], (int, float)) or not str(drill.get("why", "")).strip():
                    raise ValueError("holes.drill.caller must be a number of mm with why, saying where it came from")
                value = float(drill["caller"])
                source = {"basis": "caller", "says": drill["why"].strip(), "confidence": "ESTIMATED"}
            else:
                found = self._dimension_inputs(drill, project, strict=True)
                if not isinstance(found, dict) or found.get("nominal") is None:
                    raise ValueError("holes.drill needs {caller: mm, why} or a sheet value with its size")
                value, source = float(found["nominal"]), {**found["source"], "confidence": found["label"]}
            if not limits["min_npth_drill_mm"]["value"] <= value <= 6.3:
                raise ValueError(f"holes.drill must be {limits['min_npth_drill_mm']['value']} to 6.3 mm "
                                 f"({lib['fab']['fab']}: {limits['min_npth_drill_mm']['says']})")
            request["holes"]["drill"] = {"value": value, "source": source}

        def find(part):
            contract, _origin, match, _table, candidates = self.pin_contracts.find(part, self.sheets)
            return (None, None) if candidates else (contract, match)
        fps, plan_nets, blocking, not_covered, notes = pcb.resolve(request, find, self.sheets.sheets, lib)
        for ref, target in request["openings"].items():
            if target not in fps:
                raise ValueError(f"openings.{ref} names {target}, which is not a board part")
        folder = self.pcbs.dir(project)
        folder.mkdir(parents=True, exist_ok=True)
        plan_file = folder / "wiring-plan.json"
        write_json(plan_file, {"parts": request["parts"], "nets": request["nets"], "holes": request["holes"],
                               "openings": request["openings"], "quantity": request["quantity"]})
        base = {"schema": pcb.EXPORT_SCHEMA, "project": project, "stage": stage["stage"], "at": self._now(),
                "not_covered": not_covered, "notes": notes, "blocking": blocking}
        if blocking:
            record = {**base, "status": "BLOCKED", "files": {}, "checks": {}, "kicad": {}, "routing": {}}
            self.pcbs.save(project, record)
            return {**record, "say": "The board was not exported: " + "; ".join(f"{b['ref']} ({b['part']})" for b in blocking)
                    + " has no source Sunday can draw it from.",
                    "next": "Tell the user which parts block the board and why. Offer the fix in each why, then call again."}
        model = pcb.build(project, request, fps, plan_nets, folder, title=title or project)
        paths = pcb.write(model, folder, lib["fab"])
        own = pcb_checks.own_checks(paths["board"], plan_nets, lib["fab"], pcb.RULES)
        write_json(folder / "own-checks.json", own)
        kicad = pcb_checks.run_kicad_checks(folder, model["name"])
        write_json(folder / "kicad-checks.json", kicad)
        if own["status"] == "PASS" and kicad["status"] == "PASS":
            fab = pcb_checks.fab_files(folder, model["name"])
        else:
            fab = {"status": "NOT_RUN", "zip": None, "files": [],
                   "reason": kicad["reason"] if kicad["status"] == "NOT_RUN" else "The board has not passed every check."}
        order = pcb.fab_order(lib["fab"], model["outline"], request["quantity"], {"zip": fab["zip"], "files": fab["files"]},
                              own["status"] == "PASS", kicad["status"] == "PASS")
        write_json(folder / "fab-order.json", order)
        board_entry = records.entry(paths["board"].name, "file", records.sha_file(paths["board"]), path=str(paths["board"]),
                                    source="pcb_export")
        sch_entry = records.entry(paths["schematic"].name, "file", records.sha_file(paths["schematic"]),
                                  path=str(paths["schematic"]), source="pcb_export")
        self.records.write(project, "pcb_export",
                           [records.entry("wiring plan", "file", records.sha_file(plan_file), path=str(plan_file))],
                           [records.entry(p.name, "file", records.sha_file(p), path=str(p)) for p in paths.values()])
        self.records.write(project, "pcb_checks", [board_entry],
                           [records.entry("own-checks.json", "file", records.sha_file(folder / "own-checks.json"),
                                          path=str(folder / "own-checks.json"))])
        self.records.write(project, "kicad_checks", [board_entry, sch_entry],
                           [records.entry("kicad-checks.json", "file", records.sha_file(folder / "kicad-checks.json"),
                                          path=str(folder / "kicad-checks.json"))],
                           kicad=kicad["version"] if kicad["version"] else f"not run: {kicad['status']}",
                           tools={"kicad_cli": kicad["status"]})
        outputs = [records.entry("fab-order.json", "file", records.sha_file(folder / "fab-order.json"),
                                 path=str(folder / "fab-order.json"))]
        if fab.get("zip"):
            outputs.append(records.entry(Path(fab["zip"]).name, "file", records.sha_file(fab["zip"]), path=fab["zip"]))
        self.records.write(project, "fab_files", [board_entry], outputs, kicad=kicad["version"])
        routing = {"routed": model["routed"]["routed"], "unrouted": model["routed"]["unrouted"],
                   "passes": model["routed"]["passes"], "tracks": len(model["routed"]["segments"]),
                   "vias": len(model["routed"]["vias"])}
        components = pcb.components(fps, model["at"], model["outline"])
        record = {**base, "status": "EXPORTED",
                  "files": {**{k: str(v) for k, v in paths.items()}, "plan": str(plan_file),
                            "own_checks": str(folder / "own-checks.json"), "kicad_checks": str(folder / "kicad-checks.json"),
                            "fab_order": str(folder / "fab-order.json"), **({"fab_zip": fab["zip"]} if fab.get("zip") else {})},
                  "checks": own, "kicad": kicad, "fab_files": fab, "routing": routing,
                  "outline": {"width_mm": round(model["outline"][2] - model["outline"][0], 3),
                              "depth_mm": round(model["outline"][3] - model["outline"][1], 3),
                              "thickness_mm": pcb.RULES["thickness"]},
                  "components": components, "openings": request["openings"], "keepouts": model["keepouts"],
                  "power_flags": model["flags"], "rules": {**pcb.RULES, "source": pcb.RULES_SOURCE},
                  "fab_limits": {"fab": lib["fab"]["fab"], **lib["fab"]["source"]}}
        self.pcbs.save(project, record)
        casing_part = self._pcb_casing_part(project)
        guide = pcb.guide(project, fps, model["at"], model["outline"], plan_nets, model["routed"],
                          title=title or project, casing=casing_part)
        passed = own["status"] == "PASS" and kicad["status"] == "PASS"
        waits = self._pcb_waits_on(project)
        short = (f"Board {record['outline']['width_mm']} x {record['outline']['depth_mm']} mm, two layers. "
                 f"Routed {len(routing['routed'])} of {len(routing['routed']) + len(routing['unrouted'])} nets"
                 + (f"; not routed: {', '.join(routing['unrouted'])}" if routing["unrouted"] else "") + ". "
                 f"Sunday's own checks {own['status']}. KiCad ERC and DRC {kicad['status']}"
                 + (f" (KiCad {kicad['version']})" if kicad["version"] else "") + ".")
        return {**record, "guide": guide, "fab_order": order, "gate_todo": waits, "show_user": short,
                "never": pcb.NEVER,
                "next": ("Show guide with show_steps, action concept; it stays a draft until check_build/stage_gate passes. "
                         + ("Then point the brief's board part at the board ({\"pcb\": \"x\"} and {\"pcb\": \"z\"}), call "
                            "calculate/brief, check_build/readback on the .kicad_pcb file, and calculate/casing again."
                            if passed else "Fix what failed (see checks and kicad) before anything is ordered."))}

    def fab_check(self, order=None, project=""):
        """Compare what the browser agent read back from the fab's order page with the saved fab order.
        Read-only: nothing is submitted, ordered or paid for."""
        import pcb

        project = _build_project(project, None)
        saved = self.pcbs.load(project)
        if saved is None or saved["status"] != "EXPORTED":
            raise ValueError("Export the board first with plan_wiring, action schematic.")
        order_record = read_json(Path(saved["files"]["fab_order"]))
        result = pcb.fab_check(order_record, order)
        result["project"] = project
        result["next"] = ("Tell the user the order page matches. They review the price and pay themselves; Sunday stops here."
                          if result["status"] == "PASS" else
                          "Tell the user what differs. Correct the field on the page and read it back again. Do not order.")
        return result

    def _pcb_casing_part(self, project):
        """The custom casing as a guide part with the board at its seat, when a casing has been drawn and read back."""
        models = self._casing_models(project)
        brief = self.briefs.load(project)
        if not models or brief is None:
            return None
        board_part = self._pcb_brief_part(brief)
        seat = models[casings.BOX_MODEL]["ports"].get(f"{board_part}_seat") if board_part else None
        if seat is None:
            return None
        at = seat["at"]
        return {"part": {"id": "casing-box", "label": "Printed casing", "qty": 1, "shape": "model", "model": casings.BOX_MODEL,
                         "supply": "printed", "what": "Your custom casing, printed from casing-box.stl.",
                         "recognise": "A plain printed box with openings cut in its walls, and a flat lid.",
                         "position": [round(-at[0], 3), round(-at[1], 3), round(-at[2], 3)]}}

    @staticmethod
    def _pcb_brief_part(brief):
        """The brief part whose size comes from the exported board, or None."""
        items = {i["id"]: i for i in brief["items"]}
        for part in brief["parts"]:
            if all((items.get(f"part.{part['id']}.{a}") or {}).get("source", {}).get("pcb") == a for a in ("x", "z")):
                return part["id"]
        return None

    def _pcb_dimension(self, value, project, strict):
        """A size or position read back from the project's exported board file."""
        import pcb

        spec = value["pcb"]
        saved = self.pcbs.load(project)
        name = value.get("name", f"pcb {spec}")
        if saved is None or saved["status"] != "EXPORTED" or not Path(saved["files"]["board"]).is_file():
            return {"name": name, "source": {"pcb": spec}, "label": "UNKNOWN",
                    "why": "No exported board to read it from. Export it with plan_wiring, action schematic, first."}
        path = saved["files"]["board"]
        read = kicad_sexpr.read_pcb(path)
        outline = read["outline"]
        nominal = None
        if outline is not None and spec in ("x", "z"):
            nominal = outline["width"] if spec == "x" else outline["height"]
        elif outline is not None:
            ref, axis = spec.split(".")
            spot = read["footprints"].get(ref)
            if spot and spot.get("courtyard"):
                c = spot["courtyard"]
                nominal = ((c[0] + c[2]) / 2 - outline["min"][0]) if axis == "x" else ((c[1] + c[3]) / 2 - outline["min"][1])
        fab = pcb.load_library(self.root)["fab"]
        tol = fab["limits"]["outline_tolerance_mm"]
        source = {"pcb": spec, "file": path, "sha256": records.sha_file(path),
                  "says": ("Read back from the exported board file's Edge.Cuts outline." if spec in ("x", "z") else
                           f"Read back from the exported board file: {spec.split('.')[0]}'s courtyard centre from the "
                           f"board's {'left' if spec.endswith('x') else 'front'} edge."),
                  "tolerance": {"value": tol["value"], "says": tol["says"], "fab": fab["fab"], "url": fab["source"]["url"],
                                "read_on": fab["source"]["read_on"]}}
        if nominal is None:
            return {"name": name, "source": source, "label": "UNKNOWN", "why": f"{spec} is not in the exported board file."}
        nominal = round(nominal, 3)
        if not strict:
            return {"value": nominal, "minus": tol["value"], "plus": tol["value"], "unit": "mm", "source": source,
                    "label": "CALCULATED"}
        return {"name": name, "nominal": nominal, "minus": tol["value"], "plus": tol["value"], "min": nominal - tol["value"],
                "max": nominal + tol["value"], "unit": "mm", "source": source, "label": "CALCULATED",
                "coefficient": value.get("coefficient", 1)}

    def _pcb_waits_on(self, project):
        """What still stands before the pcb stage counts, as plain sentences. Empty once every part passed and is current."""
        todo = []
        saved = self.pcbs.load(project)
        if saved is None or saved["status"] != "EXPORTED":
            return ["Export the board with plan_wiring, action schematic" + (
                ": " + "; ".join(f"{b['ref']} blocks it" for b in saved["blocking"]) if saved else "") + "."]
        current = {r["check"]: r for r in self.check_impact(project)["checks"]}

        def fresh(check):
            row = current.get(check)
            return row is not None and row["status"] == "CURRENT"
        if saved["stage"] != "pcb":
            todo.append("Export the board again now the project is at the pcb stage.")
        if saved["checks"].get("status") != "PASS":
            failed = [c["check"] for c in saved["checks"].get("checks", []) if c["status"] != "PASS"]
            todo.append("Sunday's own board checks failed: " + ", ".join(failed) + ". Fix the wiring plan and export again.")
        if saved["routing"].get("unrouted"):
            todo.append("Nets not routed: " + ", ".join(saved["routing"]["unrouted"]) + ".")
        kicad = saved["kicad"]
        if kicad.get("status") != "PASS":
            todo.append(("KiCad's ERC and DRC did not run: " + kicad.get("reason", "")) if kicad.get("status") == "NOT_RUN" else
                        f"KiCad's ERC and DRC: {kicad.get('status')}. " + (kicad.get("reason") or "See kicad in the export."))
        if not all(fresh(c) for c in ("pcb_export", "pcb_checks", "kicad_checks")):
            todo.append("The board export is out of date. Call plan_wiring with action schematic again.")
        brief = self.briefs.load(project)
        part = self._pcb_brief_part(brief) if brief else None
        if part is None:
            todo.append("Point the brief's board part at the exported board: size x {\"pcb\": \"x\"} and z {\"pcb\": \"z\"}. "
                        "Then call calculate with action brief again.")
        else:
            report = self.readbacks.load(project, f"pcb-{part}")
            if report is None or report["stage"] != "pcb" or report["status"] != "PASS" or not fresh(f"readback-pcb-{part}"):
                todo.append(f"Read the exported .kicad_pcb back against the brief with check_build, action readback, part "
                            f"{part}. It must pass and be current.")
        casing = self.readbacks.load(project, "casing")
        if casing is None or casing["stage"] != "pcb" or casing["status"] != "PASS" or not fresh("readback-casing"):
            todo.append("Refit the casing round the board: call calculate, action casing, at the pcb stage. Its readback "
                        "must pass and be current.")
        return todo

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
    def _review_assembly(report, spec=None, model_parts=None):
        assembly = [problem for problem in report["problems"] if problem["code"] != "print_clearance"]
        clearance = [problem["message"] for problem in report["problems"] if problem["code"] == "print_clearance"]
        status = "FAIL" if any(problem["level"] == "error" for problem in assembly) else "PASS"
        detail = " ".join(problem["message"] for problem in assembly)
        if status == "PASS" and spec is not None:
            pending = (spec.get("measurement_stop") or {}).get("pending_parts", [])
            active = [part["id"] for part, recipe in model_parts.values()
                      if part.get("end_state") not in ("bench", "removed", "wired") and part["id"] not in pending
                      and part.get("category") not in ("marker", "sight_marker") and recipe.get("family") != "sight_marker"]
            scopes = any(spec.get(key) for key in ("access", "sight")) or any(
                step.get("mates") or step.get("insert_dir") for step in spec["steps"])
            if not scopes and len(active) < 2:
                status = "N/A"
                detail = detail or "No assembly interfaces are in scope."
            elif (coverage := report.get("geometry_coverage")) is not None:
                missing = set(active).difference(coverage["parts"])
                manual = {}
                for ident in sorted(missing):
                    part, recipe = model_parts[ident]
                    inspection = part.get("geometry_inspection")
                    if recipe.get("family") != "retention_cord" or not isinstance(inspection, dict):
                        continue
                    reason = inspection.get("reason")
                    if isinstance(reason, str) and reason.strip() and any(
                            ident in step.get("add", []) and any(check.get("icon") == "eye" and check.get("expect")
                                                              for check in step.get("checks", []))
                            for step in spec["steps"]):
                        manual[ident] = reason
                if manual:
                    missing.difference_update(manual)
                    coverage["manual_inspections"] = manual
                    detail = " ".join(filter(None, [detail, *(f"Manual geometry inspection for {ident}: {why}"
                                                              for ident, why in manual.items())]))
                if missing or not coverage["parts"] or len(active) > 1 and not coverage["pairs"]:
                    status = "TODO"
                    problem = "Exact geometry was not checked for " + ", ".join(sorted(missing)) if missing else "No installed geometry was checked together"
                    detail = f"{problem}. {detail}".strip()
        return (status, detail or "Assembly checks passed."), (
            ("FAIL", " ".join(clearance)) if clearance else ("PASS", "Printed mating features meet their named clearances."))

    @staticmethod
    def _review_models_lod(spec, models, lod, missing, bom=None):
        import mates

        errors = [f"{part['id']}: {recipe['generator_error']}" for part in spec["parts"]
                  if (recipe := models.get(mates.model_key(part), {})).get("generator_error")]
        from guide_common import Guide

        guide = Guide({**spec, "bom": bom}) if bom is not None else Guide(spec)
        missing_main = [part["id"] for part in spec["parts"] if mates.model_key(part) in missing
                        and mates.requires_detailed_model(part, {})]
        placeholders = [p["id"] for p in spec["parts"] if p.get("qty", 1) and (
            p.get("placeholder") is True or guide.is_printed(p["id"]) and not
            models.get(mates.model_key(p), {}).get("printable"))]
        pending = [part["id"] for part in spec["parts"] if part.get("shape") == "model" and mates.model_key(part) in missing]
        low = _main_models_below_lod(spec, models, lod)
        unresolved = list(dict.fromkeys([*missing_main, *pending, *placeholders, *low]))
        failed = bool(errors or missing_main)
        if unresolved:
            errors.append("Unresolved models: " + ", ".join(unresolved) + ". Use a detailed recipe or submit a model from the maker's drawing.")
        if errors:
            return ("FAIL" if failed else "TODO"), " ".join(errors)
        return "PASS", "All main parts have LOD 2 or better models."

    def _review_parts_gated(self, spec, bom, models, observations, pending_fits, needs):
        import mates

        needs, failures = dict(needs), []
        sheet_by_part, non_sheet_parts, bom_gates = {}, set(), []
        measured = {row["key"]: fits.measurement_contributor(row)["label"] for row in observations["measurements"]}
        by_id = {item["id"]: item for item in bom or [] if isinstance(item, dict) and "id" in item and item.get("qty", 1) != 0}
        spec_parts = {part["id"]: part for part in spec["parts"] if part.get("qty", 1) != 0}
        for item in bom or []:
            if isinstance(item, dict) and item.get("qty", 1) == 0:
                continue
            part = _part_to_gate(item)
            item = item if isinstance(item, dict) else {}
            ident = item.get("id", part["part"])
            gate, reason = item.get("gate", "sheet"), item.get("gate_reason")
            exact = item.get("sheet") or item.get("part_number") or part["part"]
            category = part["category"]
            printed_item = gate == "sheet" and item.get("supply") == "printed"
            if printed_item:
                occurrence = spec_parts.get(ident, {})
                model = models.get(mates.model_key(occurrence), {}) if occurrence else {}
                stock = by_id.get(item.get("from"), {}) if isinstance(item.get("from"), str) else {}
                if not item.get("sheet") and stock.get("category") == "material" and stock.get("gate", "sheet") == "sheet" and stock.get("supply") != "printed":
                    exact = stock.get("sheet") or _part_to_gate(stock)["part"]
                elif not item.get("sheet"):
                    exact = ""
                category = "material"
            bom_row = {"id": ident, "part": part["part"], "gate": gate, "status": "FAIL", "label": "UNKNOWN"}
            bom_gates.append(bom_row)
            if gate != "sheet":
                non_sheet_parts.add(ident)
                try:
                    if gate not in ("measure", "none"):
                        raise ValueError('gate must be "sheet", "measure" or "none"')
                    if not isinstance(reason, str) or not reason.strip():
                        raise ValueError(f'gate "{gate}" requires a gate_reason')
                    if item.get("sheet") or (gate == "none" and "measurements" in item):
                        raise ValueError(f'gate "{gate}" cannot supply a BOM sheet or, for "none", measurements')
                    bom_row.update(status="PASS", reason=reason)
                    if gate == "measure":
                        rows = item.get("measurements")
                        if not isinstance(rows, list) or not rows:
                            raise ValueError('gate "measure" requires a nonempty measurements list')
                        declared_needs = [_measurement_need(row) for row in rows]
                        needs.update((row["key"], row) for row in declared_needs)
                        missing = list(dict.fromkeys(row["key"] for row in declared_needs if row["key"] not in measured))
                        bom_row.update(status="TODO" if missing else "PASS",
                                       label="UNKNOWN" if missing else fits.weakest(*(measured[row["key"]] for row in declared_needs)),
                                       missing=missing)
                except ValueError as exc:
                    bom_row.update(status="FAIL", detail=str(exc))
                    failures.append(f"{part['part']}: {exc}.")
                continue
            if printed_item and (not model.get("printable") or not exact):
                bom_row["detail"] = f'{part["part"]} needs a printable recipe and a material sheet or a counted material row in "from".'
                failures.append(bom_row["detail"])
                continue
            result = self.require_part_sheet(exact, category, part["purpose"])
            sid = result.get("sheet_id")
            if sid:
                sheet_by_part[ident] = sid
            required = set(result.get("completeness", {}).get("missing_required", []))
            number = item.get("part_number")
            if not printed_item and sid and number and self.sheets.match_kind(number, sid) != "exact":
                failures.append(f"{part['part']} lists order code {number}, which does not identify sheet {sid}.")
            elif result.get("match") == "prefix":
                failures.append(f"{part['part']} needs a sheet for the exact order code {exact}.")
            elif result["status"] != "OK" or (printed_item and result["category"] != "material"):
                reason = ", ".join([*sorted(required), *result.get("source_problems", [])]) or result.get("reason", "provide the exact stock material sheet")
                failures.append(f"{part['part']} needs exact sheet {exact} ({reason}).")
            else:
                bom_row["status"] = "PASS"
            bom_row["detail"] = failures[-1] if bom_row["status"] == "FAIL" else f"Exact sheet {sid or exact} is complete."
        model_sheets = {"xiao-esp32s3": "seeed-xiao-esp32s3", "adafruit-326": "adafruit-326-stemma-qt",
                        "adafruit-326-header": "adafruit-326-stemma-qt",
                        "glasses-generic": "glasses", "raspberrypi-pico": "raspberrypi-pico"}
        # A sheet's measure-only datums are required only when something in this spec consumes them: a fit,
        # screw stack, display path, retention or inspection input, an authored measurement need, a BOM
        # measurement or a printable recipe's measure_before_printing. The rest are listed as optional.
        from guide_common import measurement_keys

        consumed = set(measurement_keys(spec)) | set(needs)
        for part in spec.get("parts", []):
            recipe = models.get(mates.model_key(part), {}) if part.get("qty", 1) else {}
            consumed |= {row["key"] for row in recipe.get("measure_before_printing", [])}
        optional = {}

        def sheet_need(key, row, replace=False):
            if key not in consumed:
                optional.setdefault(key, row)
            elif replace:
                needs[key] = row
            else:
                needs.setdefault(key, row)
        for part in spec.get("parts", []):
            if not part.get("qty", 1):
                continue
            ident = part["id"]
            recipe = models.get(mates.model_key(part), {})
            stock = sheet_by_part.pop(ident, None) or part.get("sheet") or model_sheets.get(part.get("model")) or part.get("model")
            family = recipe.get("family") or part.get("family")
            if family == "pin_header" and stock not in self.sheets.sheets and ident in ("row-a", "row-b"):
                stock = "anonymous_header"
            categories = () if ident in non_sheet_parts else (stock, family)
            for category in categories:
                for dimension, (what, tool) in part_sheets.FIT_MEASUREMENTS.get(category, {}).items():
                    key = f"{ident}:{dimension}"
                    sheet_need(key, {"key": key, "what": what, "tool": tool})
            for row in recipe.get("measure_before_printing", []):
                key = row["key"]
                needs.setdefault(key, {"key": key, "what": row["instruction"], "tool": "calipers"})
        for ident, sid in sheet_by_part.items():
            for dimension, (what, tool) in part_sheets.FIT_MEASUREMENTS.get(sid, {}).items():
                key = f"{ident}:{dimension}"
                sheet_need(key, {"key": key, "what": what, "tool": tool}, replace=True)
        authored = spec.get("measurement_needs", [])
        if not isinstance(authored, list):
            failures.append("measurement_needs must be a list.")
            authored = []
        for row in authored:
            try:
                need = _measurement_need(row)
            except ValueError as exc:
                failures.append(f"measurement_needs: {exc}.")
            else:
                needs[need["key"]] = need
        measurements = [row | {"status": "TODO"} for key, row in needs.items() if key not in measured]
        detail = [*failures, *pending_fits]
        if not bom:
            detail.insert(0, "Supply the bill of materials and classify each item for sheet or measurement evidence or as a consumable.")
        detail.extend(f"Measure {row['what']} with {row['tool']} and my_parts/measure key {row['key']}."
                      for row in measurements)
        status = "FAIL" if failures else "TODO" if detail else "PASS"
        optional = [key for key in optional if key not in needs and key not in measured]
        if optional:
            detail.append(f"Optional (no fit, screw stack, optics path, retention, inspection or measurement_needs entry in this spec uses them): {', '.join(optional)}.")
        text = " ".join(detail) if status != "PASS" else " ".join(["Every BOM item and fit dimension has the required evidence.", *detail])
        return (status, text or "Every BOM item and fit dimension has the required evidence."), measurements, bom_gates

    @staticmethod
    def _check_rows(spec, field, key_fields, parts):
        rows, errors = {}, []
        value = spec.get(field, [])
        if not isinstance(value, list):
            return rows, [f"{field} must be a list."]
        for row in value:
            if not isinstance(row, dict) or any(not isinstance(row.get(k), str) or not row[k] for k in key_fields):
                errors.append(f"Each {field} entry needs " + ", ".join(key_fields) + ".")
                continue
            key = tuple(row[k] for k in key_fields)
            if row["part"] not in parts:
                errors.append(f"{field} names unknown part {row['part']}.")
            elif key in rows:
                errors.append(f"Duplicate {field} entry {'/'.join(key)}.")
            else:
                rows[key] = row
        return rows, errors

    @staticmethod
    def _fit_at_drawn(mating, drawn):
        if isinstance(drawn, dict):
            return {**mating, **{key: HardwareAgent._fit_at_drawn(mating.get(key, {"name": key}), size)
                                 for key, size in drawn.items()}}
        if isinstance(mating, list):
            return {"contributors": mating, "draw_min": drawn}
        options = dict(mating)
        if "nominal" in options or {"sheet", "path"} <= options.keys() or "measurement" in options:
            options = {"contributors": [mating]}
        options["draw_min"] = max(drawn, options.get("draw_min") or 0)
        return options

    @staticmethod
    def _clearance_at_drawn(dimension, drawn):
        model = next((item["model"] for item in dimension["inputs"] if item.get("model")), {})
        minimum, maximum = fits.printed_bounds(model, drawn)
        low = minimum - dimension["mating_max"]
        high = maximum - dimension["mating_min"]
        play = dimension["play_limit"]
        return low, high, None if play is None else high <= play

    @staticmethod
    def _fit_play_limit(entry, args, declaration, result):
        limits = [settings.get("play_limit") for settings in (declaration, args, entry, result)]
        limits = [limit for limit in limits if limit is not None]
        if any(isinstance(limit, dict) for limit in limits):
            kind = declaration.get("kind") or args.get("kind") or entry.get("kind")
            mating = declaration.get("mating", args.get("mating"))
            known_axes = result.get("dimensions") or fits._DIMENSIONS.get(kind, {})
            if not result.get("dimensions") and not (isinstance(mating, dict) and known_axes.keys() & mating.keys()):
                known_axes = {}
            declared_axes = {axis for limit in limits if isinstance(limit, dict) for axis in limit}
            if not known_axes or declared_axes - known_axes.keys():
                raise ValueError("play_limit must name only the fit's dimensions")
            by_axis = {axis: [limit.get(axis) if isinstance(limit, dict) else limit for limit in limits]
                       for axis in known_axes}
            return {axis: next((limit for limit in choices if limit is not None), None) for axis, choices in by_axis.items()}
        return limits[0] if limits else None

    @staticmethod
    def _limit_saved_fit(result, play_limit):
        dimensions = result.get("dimensions") or {"size": result}
        checked = {}
        for axis, dimension in dimensions.items():
            limit = play_limit.get(axis) if isinstance(play_limit, dict) else play_limit
            if limit is not None and (type(limit) not in (int, float) or not math.isfinite(limit) or limit < 0):
                raise ValueError("play_limit must be a nonnegative number of mm")
            high = dimension.get("clearance_max")
            loose = None if high is None or limit is None else high <= limit or math.isclose(high, limit, rel_tol=0, abs_tol=1e-12)
            if retention := dimension.get("retention"):
                retain = retention.get("capture_ok", retention.get("loose_ok"))
                loose = False if False in (loose, retain) else None if None in (loose, retain) else True
            inputs = [{**item, "play_limit": limit} if "gap_min" in item else item for item in dimension["inputs"]]
            checked[axis] = {**dimension, "play_limit": limit, "loose_ok": loose, "inputs": inputs}
        if "dimensions" in result:
            values = [dim["loose_ok"] for dim in checked.values()]
            updated = {**result, "dimensions": checked,
                       "play_limit": {axis: dim["play_limit"] for axis, dim in checked.items()},
                       "loose_ok": False if False in values else None if None in values else True,
                       "inputs": [{"dimension": axis, "inputs": dim["inputs"]} for axis, dim in checked.items()]}
        else:
            updated = checked["size"]
        statuses = (updated["tight_ok"], updated["loose_ok"])
        return {**updated, "verdict": "FAIL" if False in statuses else "UNKNOWN" if None in statuses else "PASS"}

    def _review_fits(self, spec, model_parts, project, observations):
        declared, errors = self._check_rows(spec, "fits", ("part", "feature"), model_parts)
        recipes = {}
        for ident, (_, recipe) in model_parts.items():
            entries = {row["feature"]: row for row in recipe.get("fits", [])}
            recipes.update({(ident, feature): entries.get(feature, {})
                            for feature in dict.fromkeys([*recipe.get("fit_features", []), *entries])})
        recorded = {row["key"]: fits.measurement_contributor(row) for row in observations["measurements"]}
        profile = fits.load_printer_profile(self._printer_dir(project))
        pending, evidence, reports, warnings, needs = [], [], [], [], {}
        for ident, feature in dict.fromkeys([*recipes, *declared]):
            evidence_start = len(evidence)
            label = f"{ident}/{feature}"
            entry = recipes.get((ident, feature), {})
            declaration = declared.get((ident, feature), {})
            args = entry.get("fit_args") or {}
            row = {**args, **declaration}
            parts = [ident]
            result = entry.get("result") or {}
            drawn = entry.get("drawn_mm")
            calibration = entry.get("calibration_todo")
            inspection = None
            capture = entry.get("mesh_capture")
            try:
                play_limit = self._fit_play_limit(entry, args, declaration, result)
                if row:
                    related = row.get("parts", [])
                    if not isinstance(related, list) or any(not isinstance(p, str) or p not in model_parts for p in related):
                        raise ValueError("parts must list known mating part IDs")
                    parts = list(dict.fromkeys([ident, *related]))
                if "mating" in row or not result and row:
                    mating = row["mating"]
                    for ref in _measurement_references(mating):
                        key = ref["measurement"]
                        if key not in recorded:
                            needs[key] = {"key": key, "what": ref.get("what") or key,
                                          "tool": ref.get("tool") or "calipers"}
                    drawn = drawn if drawn is not None else row.get("drawn_mm")
                    if drawn is not None:
                        mating = self._fit_at_drawn(mating, drawn)
                    result = self._solve_fit(mating, row["kind"], play_limit, row.get("floor"), project)
                elif result and play_limit != result.get("play_limit"):
                    result = self._limit_saved_fit(result, play_limit)
                printer = fits._profile_feature(profile, result.get("printer_feature", ""))
                if (row.get("calibrate_before_release") and printer and printer.get("unbiased_prototype")
                        and result.get("tight_ok") is True and result.get("loose_ok") is False):
                    calibration = "Measure the process coupon for this controlled opening and regenerate the print."
                if not result:
                    pending.append(f"{label} needs calculate/fit inputs.")
                if not calibration and drawn is not None and result.get("feature_nominal") is not None:
                    designed = result["feature_nominal"]
                    actual = drawn if isinstance(drawn, dict) else {"size": drawn}
                    target = designed if isinstance(designed, dict) else {"size": designed}
                    mismatch = actual.keys() != target.keys()
                    known = all(size is not None for size in target.values())
                    if mismatch or (known and any(not math.isclose(actual[k], target[k], rel_tol=0, abs_tol=1e-6)
                                                  for k in actual)):
                        errors.append(f"{label} draws {drawn} mm and needs {designed} mm to meet the fit floor.")
                        result = {**result, "verdict": "FAIL", "tight_ok": False}
                        if not mismatch:
                            dimensions = result.get("dimensions") or {"size": result}
                            clearances = {axis: self._clearance_at_drawn(dimension, actual[axis])
                                          for axis, dimension in dimensions.items()}
                            low = {axis: row[0] for axis, row in clearances.items()}
                            high = {axis: row[1] for axis, row in clearances.items()}
                            result.update(clearance_min=low if "dimensions" in result else low["size"],
                                          clearance_max=high if "dimensions" in result else high["size"],
                                          loose_ok=all(row[2] for row in clearances.values()))
                if calibration:
                    pending.append(f"{label}: {calibration}")
                    result = {**result, "verdict": "UNKNOWN", "tight_ok": None, "loose_ok": None}
                elif result.get("verdict") == "FAIL":
                    errors.append(f"{label} fails at {result.get('clearance_min')} to {result.get('clearance_max')} mm clearance.")
                elif result and (result.get("tight_ok") is not True or result.get("loose_ok") is not True):
                    pending.append(f"{label} needs " + ", ".join(result.get("missing") or ["tight and loose clearance results"]) + ".")
                for axis, key in (row.get("finished_measurements") or {}).items():
                    needs.setdefault(key, {"key": key, "what": feature, "tool": "calipers"})
                    prediction = (result.get("dimensions") or {"size": result})[axis]
                    if key in recorded:
                        inspected = fits.inspect_opening(recorded[key], prediction)
                        if inspected["verdict"] == "FAIL":
                            errors.append(f"{label} measured {inspected['clearance_min']:.3f} to "
                                          f"{inspected['clearance_max']:.3f} mm clearance at {key}.")
                    else:
                        inspected = {"verdict": "UNKNOWN", "missing": [key]}
                    inspection = {**(inspection or {}), axis: inspected}
                    if inspected["verdict"] == "UNKNOWN":
                        pending.append(f"{label} needs a bounded finished opening and mating size for {key}.")
                if capture and capture["verdict"] == "FAIL":
                    errors.append(f"{label} has only {capture['minimum_overlap_mm']:.3f} mm of mesh lip overlap "
                                  "at the loosest fit.")
                if result:
                    dimensions = result.get("dimensions") or {"size": result}
                    for axis, dimension in dimensions.items():
                        if dimension.get("play_limit") is None:
                            kind = row.get("kind") or entry.get("kind")
                            fallback = "diameter" if dimension.get("printer_feature") == "hole" else "opening"
                            meaning = part_sheets.FIT_PLAY_LIMITS.get(kind, part_sheets.FIT_PLAY_LIMITS[fallback])
                            key = "play_limit" if axis == "size" else f"play_limit.{axis}"
                            pending.append(f"{label} needs a maximum play limit. Set {key} in its fits entry to the "
                                           f"largest acceptable {meaning}, in mm.")
                        for contributor in _fit_contributors(dimension.get("inputs", [])):
                            source = contributor.get("source") or {}
                            name = contributor.get("name") or axis
                            if "measurement" in source or "measured" in source:
                                key = source.get("measurement", source.get("measured"))
                                if isinstance(key, dict):
                                    key = key.get("key")
                                if isinstance(key, str):
                                    if key not in recorded:
                                        needs.setdefault(key, {"key": key, "what": name, "tool": "calipers"})
                                        evidence.append(f"{label} needs a bounded reading for {key}.")
                                    if key not in recorded or "measured" in source:
                                        continue
                            if (contributor.get("label") == "ESTIMATED" and "printer" in source
                                    and "drawn_mm" in source and all(contributor.get(k) is not None
                                                                    for k in ("nominal", "minus", "plus"))):
                                continue
                            if "sheet" in source and "path" in source:
                                value = self.sheets.value(source["sheet"], source["path"], source.get("condition", ""))
                                bounded = part_sheets.has_explicit_bounds(value) or (
                                    source.get("gauge_endpoint") in ("min", "max") and value.get(source["gauge_endpoint"]) is not None)
                                if bounded and not self.sheets.check_sources(self.sheets.require(source["sheet"])):
                                    continue
                            evidence.append(f"{label} needs sheet min/max or a recorded measurement for {name}.")
                    if result.get("printer_profile_label") == "ESTIMATED" or any(
                            item.get("model", {}).get("source", {}).get("assumed")
                            for dimension in dimensions.values() for item in dimension.get("inputs", [])
                            if item.get("model")):
                        warnings.append("Printer fits use an ESTIMATED profile. Print the calibration coupon and save the project printer profile.")
                    elif any(dimension.get("extrapolated") for dimension in dimensions.values()):
                        warnings.append(f"{label} exceeds the calibrated size range and is ESTIMATED.")
            except (ValueError, TypeError, AttributeError, KeyError, ArithmeticError) as exc:
                errors.append(f"{label}: {exc}.")
                result = {**result, "verdict": "FAIL", "error": str(exc)}
            reports.append({
                "feature": feature, "parts": parts, "formula": result.get("formula"),
                "inputs": result.get("inputs", []), "clearance_min": result.get("clearance_min"),
                "clearance_max": result.get("clearance_max"), "floor": result.get("floor_mm") if "dimensions" not in result
                else {key: item.get("floor_mm") for key, item in result["dimensions"].items()},
                "play_limit": result.get("play_limit"),
                "play_limit_basis": declaration.get("play_limit_basis", entry.get("play_limit_basis")),
                "verdict": ("FAIL" if result.get("verdict") == "FAIL" or (capture or {}).get("verdict") == "FAIL" or
                            any(row["verdict"] == "FAIL" for row in (inspection or {}).values())
                            else "UNKNOWN" if len(evidence) > evidence_start or any(
                                row["verdict"] == "UNKNOWN" for row in (inspection or {}).values())
                            else result.get("verdict", "UNKNOWN")),
                "cad_verdict": result.get("verdict", "UNKNOWN"), "finished_inspection": inspection,
                "mesh_capture": capture,
                "label": result.get("label", "UNKNOWN"), "tight_ok": result.get("tight_ok"),
                "loose_ok": result.get("loose_ok"), "missing": result.get("missing", []),
                "drawn_mm": drawn, "feature_nominal": result.get("feature_nominal"),
                "retention": result.get("retention"), "error": result.get("error"),
                "mating_bounds": {axis: {k: d.get(f"mating_{k}") for k in ("min", "max", "nominal")}
                                  for axis, d in (result.get("dimensions") or {"size": result}).items()},
            })
        warnings = list(dict.fromkeys(warnings))
        detail = [*errors, *pending, *evidence, *warnings]
        return (("FAIL" if errors else "TODO" if pending or evidence else "PASS",
                 " ".join(detail) or "All declared printed fits pass."), reports, evidence, warnings, needs)

    def _review_screws(self, spec, model_parts, bom, project):
        screw_name = re.compile(r"\b(?:screws?|bolts?)\b(?!\s+(?:holes?|heads?|inserts?|seats?|mounts?)\b)", re.I)
        screws = {ident for ident, (part, recipe) in model_parts.items()
                  if ({"screw", "bolt"} & {part.get("shape"), part.get("family"), recipe.get("family"), part.get("category")}
                      or not recipe.get("family") and screw_name.search(part.get("label") or ident))
                  and part.get("end_state") not in ("bench", "removed")}
        screw_seats = {ident for ident, (part, recipe) in model_parts.items()
                       if recipe.get("screw_stacks") or any(
                           isinstance(feature, dict) and feature.get("screw")
                           for field in ("holes", "slots", "mount_holes")
                           for feature in part.get("params", {}).get(field, []))}
        for item in bom or []:
            data = item if isinstance(item, dict) else {"part": item}
            if not data.get("qty", 1):
                continue
            name = _part_to_gate(data)["part"]
            ident = data.get("id") or name
            query = data.get("sheet") or name
            sid = query if query in self.sheets.sheets else next(
                (key for key in self.sheets.find(query) if self.sheets.match_kind(query, key) == "exact"), None)
            stock = self.sheets.sheets.get(sid, {})
            if ident and (data.get("category") in ("screw", "bolt", "fastener") or
                          not stock and screw_name.search(name) or
                          (stock.get("category") == "fastener" and "thread" in stock.get("mechanical", {}))):
                screws.add(ident)
        declared, errors = self._check_rows(spec, "screw_engagement", ("part",), model_parts.keys() | screws)
        pending, reports = [], []
        if screw_seats and not (screws or declared):
            pending.append("Declare the installed screws and engagement for the screw seats on " + ", ".join(sorted(screw_seats)) + ".")
        fields = ("screw_length", "stack", "nut_thickness", "thread_start", "thread_end", "max_tip_mm")
        for ident in sorted(screws | {part for part, in declared}):
            row = declared.get((ident,), {})
            if "stack_from" in row:
                try:
                    references = row["stack_from"]
                    if isinstance(references, str):
                        references = [references]
                    if not isinstance(references, list) or not references:
                        raise ValueError("stack_from must name one or more part:port references")
                    stack = []
                    for reference in references:
                        part, port = reference.split(":", 1)
                        stack.extend(model_parts[part][1]["screw_stacks"][port])
                    row = {**row, "stack": [*stack, *row.get("stack", [])]}
                except (ValueError, TypeError, KeyError, AttributeError) as exc:
                    errors.append(f"{ident}: invalid screw stack_from ({exc}).")
            missing = [key for key in fields if row.get(key) is None]
            result = {}
            if missing:
                pending.append(f"{ident} needs screw_engagement fields " + ", ".join(missing) + ".")
            else:
                try:
                    result = self._screw_engagement(**{key: row[key] for key in fields}, project=project)
                except (ValueError, TypeError, AttributeError, KeyError, ArithmeticError) as exc:
                    errors.append(f"{ident}: {exc}.")
                    result = {"verdict": "FAIL", "error": str(exc)}
                else:
                    if result["verdict"] == "FAIL":
                        errors.append(f"{ident} fails screw engagement: under-head margin {result['margin_min_mm']} mm, "
                                      f"first and last thread margins {result['thread_start_margin_mm']} and "
                                      f"{result['thread_end_margin_mm']} mm, tip clearance {result['tip_clearance_mm']} mm.")
                    elif result["verdict"] == "UNKNOWN":
                        pending.append(f"{ident} needs " + ", ".join(result["missing"]) + ".")
            reports.append({"part": ident, "formula": None, "inputs": [], "label": "UNKNOWN", "verdict": "UNKNOWN",
                            "margin_min_mm": None, "margin_max_mm": None, "thread_start_margin_mm": None,
                            "thread_end_margin_mm": None, "tip_clearance_mm": None, **result,
                            "missing": [*missing, *result.get("missing", [])]})
        return ("FAIL" if errors else "TODO" if pending else "PASS" if reports else "N/A",
                " ".join([*errors, *pending]) or ("All installed screws pass the engagement check." if reports
                                                  else "No screw engagement is in scope.")), reports

    @staticmethod
    def _measurement_inspections(spec, observations):
        """Check specimen datums that constrain registration, access or a finished load path."""
        records = {row["key"]: fits.measurement_contributor(row) for row in observations["measurements"]}
        rows = {}
        for key, limits in spec.get("measurement_limits", {}).items():
            observed = records.get(key)
            row = {**limits, "observation": observed, "verdict": "UNKNOWN"}
            if observed is not None:
                low = observed["nominal"] - observed["minus"]
                high = observed["nominal"] + observed["plus"]
                passes = (fits._at_least(low, limits.get("min_mm", -math.inf))
                          and fits._at_least(limits.get("max_mm", math.inf), high))
                row.update(minimum=low, maximum=high, verdict="PASS" if passes else "FAIL")
            rows[key] = row
        return rows

    def _review_optics(self, spec, resolved, project, bom=None):
        if "display_path" not in spec:
            if physics_ledger.DISPLAY_FEATURE in self._infer_features(spec, bom, None)["features"]:
                return ("TODO", "Declare display_path.config for the optical parts in this build."), None
            return ("N/A", "No projection display path is in scope."), None
        path = spec["display_path"]
        report = {"results": {}, "formulas": [], "rays": [], "label": "UNKNOWN", "verdict": "UNKNOWN",
                  "missing_inputs": []}
        if not isinstance(path, dict) or not isinstance(path.get("config"), dict):
            return ("TODO", "Declare display_path.config for calculate/display."), report
        try:
            result = self.check_display_path(path["config"], project)
            nominal = self._dimension_inputs(path["config"], project, strict=False)
            installed = nominal
            swept_rays = None
            stock = path.get("adjustment_basis")
            if stock is not None:
                if not isinstance(stock, dict) or not {"center_thickness_mm", "focal_length_mm"} <= stock.keys():
                    raise ValueError("adjustment_basis needs bounded stock thickness and effective focal length")
                available = path.get("stop_measurements", {})
                stock_config = {**nominal, **self._dimension_inputs(stock, project, strict=False),
                                "focus_mode": "adjustable"}
                for stop in ("rail_min_mm", "rail_max_mm"):
                    if stop in available:
                        reading = self._dimension_inputs({"measurement": available[stop]}, project, strict=False)
                        if reading["label"] != "UNKNOWN":
                            design = optics._input(stop, stock_config[stop])
                            measured = optics._input(stop, reading)
                            chosen = max(design.hi, measured.hi) if stop == "rail_min_mm" else min(design.lo, measured.lo)
                            stock_config[stop] = {**reading, "value": chosen, "minus": 0, "plus": 0}
                stock_result = self._display_path(stock_config)
                required = ("rail_target_verdict", "rail_acceptance_verdict")
                travel = stock_result["results"]
                travel_verdict = ("FAIL" if travel.get("issues") else
                                  fits._verdict(*(travel.get(k) == "PASS" if k in travel else None for k in required)))
                result["results"]["stock_adjustment"] = {
                    key: value for key, value in travel.items()
                    if key.startswith(("rail_", "required_rail_", "eye_demand_bounds"))
                } | {"verdict": travel_verdict, "label": stock_result["label"],
                     "issues": travel.get("issues", [])}
                result["results"]["stock_adjustment_verdict"] = travel_verdict
                if travel_verdict == "FAIL" or result["verdict"] == "PASS":
                    result["verdict"] = travel_verdict
            if individual := path.get("individual_lens"):
                reading = self._dimension_inputs(individual, project, strict=False)
                eye = self._dimension_inputs(path.get("individual_eye_relief"), project, strict=False)
                if reading["label"] != "UNKNOWN" and eye["label"] != "UNKNOWN":
                    # For the symmetric lens, BFL=(1-dP)/(P*(2-dP)),
                    # P=(n-1)/R and d=t/n. Recover the delivered power.
                    bfl = optics._input("focal_length_mm", reading)
                    t = optics._input("center_thickness_mm", nominal["center_thickness_mm"]).value
                    n = optics._input("lens_index", nominal["lens_index"]).value
                    d = t / n
                    radii = [(n - 1) * (2 * b + d + math.hypot(2 * b, d)) / 2
                             for b in (bfl.lo, bfl.value, bfl.hi)]
                    curvature = {"min": radii[0], "value": radii[1], "max": radii[2],
                                 "label": part_sheets.computed_label(reading["label"]), "source": reading["source"]}
                    trial = {**nominal, "radius1_mm": curvature,
                             "radius2_mm": {**curvature, "min": -radii[2], "value": -radii[1], "max": -radii[0]},
                             "eye_relief_mm": eye}
                    candidate = self._display_path(trial)
                    settings = candidate["results"]
                    if "target_spacing_mm" in settings:
                        trial["spacing_mm"] = {**trial["spacing_mm"], "value": settings["target_spacing_mm"]}
                        candidate = self._display_path(trial)
                        installed = trial
                    result["results"]["individual_adjustment"] = {
                        "verdict": candidate["verdict"], "label": candidate["label"], "results": candidate["results"]}
                    result["results"]["individual_adjustment_verdict"] = candidate["verdict"]
                    if candidate["verdict"] == "FAIL" or result["verdict"] == "PASS":
                        result["verdict"] = candidate["verdict"]
            sweep = path.get("tolerance_sweep")
            if sweep is not None:
                sweep_config = {}
                unknown = []
                for name, entries in sweep.items():
                    values = []
                    for entry in entries:
                        if isinstance(entry, dict):
                            reading = self._dimension_inputs(entry, project, strict=False)
                            if reading["label"] == "UNKNOWN":
                                unknown.append(entry["measurement"])
                            value = max(entry["limit_mm"], reading.get("value", 0) + reading.get("plus", 0))
                            if "lever_mm" in entry:
                                value = math.degrees(math.atan(value / entry["lever_mm"]))
                            values.append(value)
                        else:
                            values.append(entry)
                    sweep_config[name] = values
                if unknown:
                    result["missing_inputs"].extend(unknown)
                    result["results"]["tolerance_sweep"] = {"verdict": "UNKNOWN", "missing": unknown}
                    verdict = "UNKNOWN"
                else:
                    swept = self._display_path({**installed, "tolerance_sweep": sweep_config})["results"]
                    swept_rays = swept.get("tolerance_sweep", {}).pop("rays", [])
                    result["results"]["tolerance_sweep"] = swept.get("tolerance_sweep")
                    verdict = swept.get("tolerance_sweep_verdict", "UNKNOWN")
                result["results"]["tolerance_sweep_verdict"] = verdict
                if verdict == "FAIL" or result["verdict"] == "PASS":
                    result["verdict"] = verdict
        except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError) as exc:
            return ("FAIL", f"display_path.config: {exc}."), report
        report.update({key: result[key] for key in report if key != "rays"})
        details = []
        if result["missing_inputs"]:
            details.append("Display path needs " + ", ".join(result["missing_inputs"]) + ".")
        details.extend(result["results"].get("issues", []))
        if result["verdict"] == "FAIL":
            failed = [key for key, value in result["results"].items() if key.endswith("_verdict") and value == "FAIL"]
            details.append("Display path fails " + ", ".join(failed or ["the declared optical limits"]) + ".")
        try:
            report["rays"] = assembly_guide.place_optical_rays(result["rays"], path.get("frame"), resolved)
            # Printed-part clearance uses the swept bundle when the sweep ran,
            # else the nominal required rays with no installed play.
            required = swept_rays if swept_rays else [
                {**ray, "sweep_deviation_mm": [0.] * len(ray["points_mm"])} for ray in result["rays"]
                if ray.get("sampling") == "pupil_target" and ray["verdict"] == "PASS"]
            report["clearance_rays"] = assembly_guide.place_optical_rays(required, path.get("frame"), resolved)
            report["clearance_basis"] = "tolerance sweep" if swept_rays else "nominal"
        except ValueError as exc:
            details.append(str(exc))
            if report["verdict"] == "PASS":
                report["verdict"] = "UNKNOWN"
        return ({"PASS": "PASS", "FAIL": "FAIL", "UNKNOWN": "TODO"}[report["verdict"]],
                " ".join(details) or "The declared display path passes."), report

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
        for entry in coverage["uncovered"]:
            scope = f" ({entry['part']})" if entry["part"] else ""
            detail.append(f"UNCHECKED: {entry['name']}{scope} [{entry['check']}].")
        if coverage["estimated_inputs"]:
            detail.append("Check input labels: " + ", ".join(
                f"{entry['check']} ({entry['label']})" for entry in coverage["estimated_inputs"]) + ".")
        return ("FAIL" if failing else "TODO" if missing else "UNCHECKED" if coverage["uncovered"] else "PASS"), (
            " ".join(detail) or "All required checks have been logged.")

    def _build_review(self, spec, project, validity, findings=None, models=None, lod=None, missing=(), physics=None,
                      bom=None, safety_report=None):
        pending_spec = ("TODO", "Provide a valid guide spec first.")
        valid = validity[0] == "PASS"
        findings = findings or {}
        safety_report = safety_report or self.check_safety(spec, bom, project)
        safety_detail = self._safety_text(safety_report) or safety_report["summary"]
        safety_status = "PASS" if safety_report["status"] == "NOTE" else safety_report["status"]
        results = [
            ("safety", "safety-checker", (safety_status, safety_detail)),
            ("diagram_first", "orchestrator", self._review_diagram_first(project)),
            ("spec_valid", "model-builder", validity),
            ("plain_language", "model-builder", self._review_plain_language(spec) if valid else pending_spec),
            ("assembly", "model-builder", findings.get("assembly", pending_spec)),
            ("models_lod", "model-builder", self._review_models_lod(spec, models, lod, missing, bom) if valid else pending_spec),
            ("print_clearance", "model-builder", findings.get("print_clearance", pending_spec)),
            ("parts_gated", "parts-scout", findings.get("parts_gated", pending_spec)),
            ("fits", "model-builder", findings.get("fits", pending_spec)),
            ("min_wall", "model-builder", findings.get("min_wall", pending_spec)),
            ("retention", "model-builder", findings.get("retention", pending_spec)),
            ("screw_engagement", "physics-checker", findings.get("screw_engagement", pending_spec)),
            ("optics", "physics-checker", findings.get("optics", pending_spec)),
            ("physics", "physics-checker", physics if valid else pending_spec),
        ]
        if valid and any(str(p.get("model", "")).startswith(casings.MODEL_PREFIX) for p in spec.get("parts", [])):
            waits = self._casing_waits_on(project)
            results.append(("casing_readback", "model-builder", ("TODO", waits) if waits else
                            ("PASS", "The custom casing passed readback at the casing stage, and nothing it read has changed.")))
        if valid and any(str(c.get("test", "")).startswith("pcb-") for s in spec.get("steps", []) if isinstance(s, dict)
                         for c in s.get("checks", []) if isinstance(c, dict)):
            waits = self._pcb_waits_on(project)
            results.append(("pcb_board", "model-builder", ("TODO", " ".join(waits)) if waits else
                            ("PASS", "The board passed Sunday's checks and KiCad's ERC and DRC, its readback is current "
                                     "and the casing was refitted round it.")))
        guide = {}
        shown = {**spec, "bom": bom} if valid and isinstance(bom, list) else spec   # the BOM the review gates is the one checked
        ports = self._ports_from_models(spec.get("parts", []), models, missing) if valid and models is not None else None
        recipes = {**self._guide_models(spec, models or {}), **self._bench_models(shown)} if valid else None
        for key, check, passed in (("beginner_guide", "lint", "The guide meets the beginner standard."),
                                   ("build_order", "sim", "A first-time builder can follow the steps in this order.")):
            if valid:
                guide[key] = guide_findings(shown, check, ports, recipes)
                row, owner = guide_findings_row(guide[key], passed, key)
            else:
                row, owner = pending_spec, "model-builder"
            results.append((key, owner, row))
        checks = [{"id": ident, "status": status, "detail": detail, "send_to": owner}
                  for ident, owner, (status, detail) in results]
        if valid and spec.get("measurement_stop"):
            checks.append({"id": "measurement_stop", "status": "TODO", "send_to": "orchestrator",
                           "detail": "Inspection guide only. Record " + ", ".join(spec["measurement_stop"]["keys"])
                           + ", then review a build spec with the remaining steps."})
        pending = [check["id"] for check in checks if check["status"] not in ("PASS", "N/A")]
        if pending == ["physics"] and physics[0] == "UNCHECKED":
            summary = "The final guide can render with the declared physics items marked Unchecked by Sunday."
        else:
            summary = "Build is ready." if not pending else "Resolve " + ", ".join(pending) + " before finalizing the build."
        return {"ready": not pending, "checks": checks, "lod": lod or {}, "summary": summary,
                "safety": safety_report, "guide_findings": guide}

    def _fit_state(self, project):
        return {"printer_profile": fits.load_printer_profile(self._printer_dir(project)),
                "measurements": fits.load_measurements(self.state_dir, project)}

    def _load_build_models(self, spec, project, offline_ok=False):
        import mates
        import parts3d

        state = {} if offline_ok else self._fit_state(project)
        if project and any(str(p.get("model", "")).startswith(casings.MODEL_PREFIX) for p in spec.get("parts", [])):
            spec = {**spec, "models": {**self._casing_models(project), **spec.get("models", {})}}
        models, missing = parts3d.load_for_spec(spec, self.state_dir / "models", offline_ok=offline_ok, **state)
        lod = {}
        for part in spec["parts"]:
            recipe = models.get(mates.model_key(part), {})
            lod[part["id"]] = mates.part_lod(part, recipe)
            if offline_ok and part.get("shape") == "model" and not recipe:
                part["shape"] = "box"
        return models, missing, lod

    @staticmethod
    def _stage_concept_parts(spec, models):
        import mates

        if all("position" in part for part in spec["parts"]):
            return
        floor = spec.get("floor", -12)
        right = 0
        pending = []
        for part in spec["parts"]:
            recipe = models.get(mates.model_key(part), {})
            bounds = mates._geometry(part, recipe)[0] or ((-13, -6, -10), (13, 6, 10))
            center, axes, half = mates._box(bounds, mates._pose(part))
            box = center, axes, half
            x_span = mates._radius(box, mates.AXES[0])
            if "position" in part:
                right = max(right, center[0] + x_span + 10)
            else:
                pending.append((part, center, x_span, mates._radius(box, mates.AXES[1])))
        for part, center, x_span, y_span in pending:
            part["position"] = [right - center[0] + x_span, floor - center[1] + y_span, 0]
            right += 2 * x_span + 10

    @staticmethod
    def _guide_models(spec, models):
        import mates

        # The HTML spec uses instance IDs for inline recipes, including copies from each mates.
        return {part.get("model") or part["id"]: models[key] for part in spec["parts"]
                if part.get("shape") == "model" and (key := mates.model_key(part)) in models}

    def _bench_models(self, spec):
        import parts3d

        if not spec.get("bench_parts"):
            return {}
        bench_spec = {**spec, "parts": spec["bench_parts"]}
        models, _ = parts3d.load_for_spec(bench_spec, self.state_dir / "models", offline_ok=True)
        return self._guide_models(bench_spec, models)

    @staticmethod
    def _final_poses(resolved, model_parts):
        import mates

        parts = {ident: part for ident, (part, _) in model_parts.items()}
        poses = {ident: mates._pose(part) for ident, part in parts.items()}
        visible = set() if any("add" in step for step in resolved["steps"]) else set(poses)
        for number, step in enumerate(resolved["steps"], 1):
            poses.update((ident, mates._pose(pose)) for ident, pose in step.get("poses", {}).items())
            visible.update(mates._step_refs(step, "add", parts, [], number))
            visible.difference_update(mates._step_refs(step, "remove", parts, [], number))
        return poses, visible

    @staticmethod
    def _print_changes(profile, size, *, grow=False):
        """Per printer feature, the largest loss of material (outer shrinks, openings grow),
        or with grow=True the largest gain (outer grows, openings shrink)."""
        pairs = [(fits._profile_feature(profile, f"outer_{axis}"), "outer") for axis in "xyz"]
        pairs += [(fits._profile_feature(profile, name), "opening") for name in ("hole", "slot_x", "slot_y")]
        if any(model is None for model, _ in pairs):
            raise ValueError("Bound printer dimensions before checking retention.")
        changes = []
        for model, kind in pairs:
            low, high = fits.printed_bounds(model, size)
            changes.append(size - low if (kind == "outer") != grow else high - size)
        return changes

    # Required display rays must clear every printed surface by this much
    # beyond the printed-surface allowance and the swept ray displacement.
    RAY_CLEARANCE_MIN_MM = .1

    @classmethod
    def _review_ray_clearance(cls, rays, resolved, model_parts, profile):
        """Distance from each swept required ray segment to the installed printed parts."""
        import geometry

        poses, visible = cls._final_poses(resolved, model_parts)
        rows = {}
        for ident, (part, recipe) in model_parts.items():
            if ident not in visible or not recipe.get("printable") or poses.get(ident) is None:
                continue
            local = geometry.tessellate(recipe)
            if local.bounds is None:
                continue
            mesh = geometry.posed(local, *poses[ident])
            size = max(hi - lo for lo, hi in zip(*local.bounds))
            try:
                # Each printed surface can stand proud by half the largest size gain.
                guard = max(geometry.EPS, max(cls._print_changes(profile, size, grow=True)) / 2)
            except ValueError as exc:
                rows[ident] = {"verdict": "FAIL", "label": "UNKNOWN", "detail": str(exc)}
                continue
            worst = None
            for ray in rays:
                points, moved = ray["points_mm"], ray["sweep_deviation_mm"]
                for i in range(len(points) - 1):
                    need = cls.RAY_CLEARANCE_MIN_MM + guard + max(moved[i], moved[i + 1])
                    limit = need + (min(worst["margin_mm"], 2.) if worst else 2.)
                    if limit <= 0:
                        continue
                    hit = geometry.segment_distance(mesh, points[i], points[i + 1], limit=limit)
                    if hit is None:
                        continue
                    margin = hit.mm - need
                    if worst is None or margin < worst["margin_mm"]:
                        worst = {"margin_mm": margin, "distance_mm": hit.mm, "required_mm": need,
                                 "allowance_mm": guard, "ray_displacement_mm": need - guard - cls.RAY_CLEARANCE_MIN_MM,
                                 "point": list(hit.b), "field_mm": ray.get("field_mm"), "sample": ray.get("sample")}
            rows[ident] = {"verdict": "PASS" if worst is None or worst["margin_mm"] >= -geometry.EPS else "FAIL",
                           "label": "ESTIMATED", "worst": worst, "minimum_mm": cls.RAY_CLEARANCE_MIN_MM}
        return rows

    @classmethod
    def _review_retention(cls, spec, resolved, model_parts, profile, fit_rows):
        import geometry

        rows = {}
        poses, visible = cls._final_poses(resolved, model_parts)
        meshes = {}
        directions = [tuple(sign * x for x in axis) for axis in geometry.AXES for sign in (-1, 1)]

        def mesh(ident, scale=(1, 1, 1)):
            key = ident, tuple(scale)
            if key not in meshes:
                if ident not in visible:
                    raise ValueError(f"{ident} is absent from the final assembly.")
                if len(scale) != 3 or not all(type(x) in (int, float) and 0 < x <= 1 for x in scale):
                    raise ValueError("Stock minimum scale needs three positive factors at most one.")
                recipe = model_parts[ident][1]
                local = geometry.tessellate(recipe)
                if tuple(scale) != (1, 1, 1):
                    local = geometry.Mesh(
                        geometry._Shell(tuple(tuple(tuple(x * f for x, f in zip(p, scale))
                                                   for p in t) for t in shell.vertices), shell.closed, shell.opaque)
                        for shell in local.shells)
                if local.bounds is None:
                    raise ValueError(f"{ident} has no solid geometry")
                meshes[key] = geometry.posed(local, *poses[ident])
            return meshes[key]

        for entry in spec.get("retention", []):
            ident = entry["part"]
            try:
                held = mesh(ident, entry.get("stock_min_scale", (1, 1, 1)))
                against = entry["against"]
                if not against or ident in against:
                    raise ValueError("Give installed retaining parts distinct from the held part.")
                stops = [mesh(other) for other in against]
                # Use process uncertainty once at each side of the contact.
                # The relative registration bound is additional to that error.
                size = max(hi - lo for stop in stops for lo, hi in zip(*stop.local_bounds))
                changes = cls._print_changes(profile, size)
                guard = max(geometry.EPS, max(changes) / 2)
                stock = not model_parts[ident][1].get("printable")
                held_guard = 0. if stock else max(0., *changes[:3]) / 2
                play = math.hypot(*entry.get("installed_play_mm", (0, 0, 0)))
                # Registration and opening error reduce the receiving
                # witness once. The bought part is already at stock minimum.
                for anchor, feature in entry.get("play_fits", []):
                    match = next((r for r in fit_rows if r["parts"][0] == anchor and r["feature"] == feature), None)
                    if match is None or match.get("clearance_max") is None:
                        raise ValueError(f"Bound the play of {anchor}/{feature}.")
                    play = math.hypot(play, match["clearance_max"])
                if angle := entry.get("installed_tilt_deg"):
                    play += math.dist(*held.bounds) * math.sin(math.radians(angle) / 2)
                guard += play
                axes = directions
                if frame := entry.get("frame"):
                    axes = directions.copy()
                    for axis in (geometry._rotate(poses[frame][1], direction) for direction in directions):
                        if all(math.dist(axis, other) > 1e-7 for other in axes):
                            axes.append(axis)
                # A printed latch can also rock before it lifts: tilt about its
                # own axes until its far corner moves by the full allowance, then
                # translate. Stock parts sit in seats and use translations only.
                motions = [] if stock else geometry.tilt_motions(
                    held, [geometry._rotate(poses[ident][1], axis) for axis in geometry.AXES], axes, guard)
                results = geometry.escape_directions(held, stops, axes, guard, held_guard=held_guard, motions=motions,
                                                     fill=not stock)
                for direction in results:
                    if witness := direction["witness"]:
                        witness["stop"] = against[witness.pop("stop_index")]
                translations, tilts = results[:len(axes)], results[len(axes):]
                rows[ident] = {"verdict": "PASS" if all(x["blocked"] for x in results) else "FAIL",
                               "directions": translations, "guard_mm": guard, "against": against, "label": "ESTIMATED",
                               "tilts": {"tried": len(tilts),
                                         "angles_deg": sorted({round(abs(x["tilt"]["angle_deg"]), 3) for x in tilts}),
                                         "escapes": [x for x in tilts if not x["blocked"]]}}
            except (KeyError, ArithmeticError, TypeError, ValueError) as exc:
                rows[ident] = {"verdict": "FAIL", "label": "UNKNOWN", "detail": str(exc)}
        return rows

    def _review_wire_reach(self, spec, resolved, bom, observations=None):
        """Check each connected wire that names its cable against that cable's sheet length, or against the measured
        length when its BOM line asks for a `<cable>:length` reading. Until that reading exists the wire is TODO."""
        lines = {row.get("id"): row for row in (bom or spec.get("bom") or []) if isinstance(row, dict)}
        sheets_by_id = {key: row.get("sheet") for key, row in lines.items()}
        recorded = {row["key"]: fits.measurement_contributor(row) for row in (observations or {}).get("measurements", [])}
        limits = spec.get("measurement_limits", {})
        rows = {}
        for number, step in enumerate(resolved.get("steps", []), 1):
            for wire in step.get("connect", []) if isinstance(step, dict) else []:
                if not isinstance(wire, dict) or not wire.get("cable"):
                    continue
                key = f"{wire.get('from')} to {wire.get('to')}"
                cable = wire["cable"]
                sheet = self.sheets.sheets.get(sheets_by_id.get(cable) or "")
                route = wire.get("_route")
                slack = limits.get(f"{cable}:routed_slack", {}).get("min_mm", 0)
                reading = f"{cable}:length"
                if sheet is None and route is not None and any(
                        isinstance(row, dict) and row.get("key") == reading for row in lines.get(cable, {}).get("measurements") or []):
                    rows[key] = {"verdict": "TODO", "label": "UNKNOWN", "detail": f"needs a bounded reading for {reading}"}
                    if reading in recorded:
                        measured = recorded[reading]
                        shortest = {"kind": "measured", "min": measured["nominal"] - measured["minus"]}
                        rows[key] = {**part_sheets.wire_reach(route["length_mm"], slack, shortest), "label": measured["label"]}
                    rows[key].update(step=route["step"], cable=cable)
                    continue
                if sheet is None or route is None:
                    rows[key] = {"verdict": "FAIL", "label": "UNKNOWN", "step": number,
                                 "detail": f"no sheet for cable {cable}" if sheet is None else "no solved route"}
                    continue
                row = part_sheets.wire_reach(route["length_mm"], slack, sheet.get("mechanical", {}).get("length_one_way"))
                rows[key] = {**row, "step": route["step"], "cable": cable}
        return rows

    @staticmethod
    def _printed_part_rows(findings, spec, models, bom, walls):
        """No vacuous passes: a printed part drawn as a placeholder (legacy shape or non-printable recipe) has no
        printable geometry, so fits, print_clearance, min_wall and retention cannot have checked it."""
        import mates
        from guide_common import Guide

        g = Guide({**spec, "bom": bom if isinstance(bom, list) else spec.get("bom", [])})
        printed, placeholders = [], []
        for part in spec.get("parts", []):
            ident = part.get("id")
            if not part.get("qty", 1):
                continue
            recipe = models.get(mates.model_key(part), {})
            if recipe.get("printable"):
                printed.append(ident)
            elif g.is_printed(ident) or part.get("role") == "printed":
                printed.append(ident)
                placeholders.append(ident)
        rows = {"fits": "fits", "print_clearance": "print clearances", "min_wall": "wall thickness",
                "retention": "retention"}
        if placeholders:
            names = ", ".join(placeholders)
            for key, what in rows.items():
                status, detail = findings[key]
                if status in ("PASS", "N/A"):
                    findings[key] = ("TODO", f"Printed part(s) {names} have no printable model yet (a placeholder shape with no "
                                             f"real geometry or declared fits), so their {what} cannot be checked. Build each "
                                             "from a printable family (find_part/models, find_part/describe_model) with named seats and "
                                             "declared fits, then review again.")
        elif not printed:
            if findings["fits"][0] == "PASS" and not spec.get("fits") and not any(r.get("fits") for r in models.values()):
                findings["fits"] = ("N/A", "No printed parts or printed fits are declared.")
            if findings["print_clearance"][0] == "PASS":
                findings["print_clearance"] = ("N/A", "No printed parts are declared.")
            if findings["min_wall"][0] == "PASS" and not walls:
                findings["min_wall"] = ("N/A", "No printable parts are declared.")
            if findings["retention"][0] == "PASS" and not spec.get("retention"):
                findings["retention"] = ("N/A", "No printed parts or retention checks are declared.")

    def _build_findings(self, spec, resolved, models, project, bom):
        import mates

        model_parts = {part["id"]: (part, models.get(mates.model_key(part), {}))
                       for part in resolved["parts"] if part.get("qty", 1)}
        observations = fits.load_measurements(self.state_dir, project)
        fit_check, fit_rows, missing_evidence, warnings, needs = self._review_fits(spec, model_parts, project, observations)
        for ref in _measurement_references([spec.get("screw_engagement"), spec.get("display_path")]):
            key = ref["measurement"]
            needs.setdefault(key, {"key": key, "what": ref.get("what") or key, "tool": ref.get("tool") or "calipers"})
        inspections = self._measurement_inspections(spec, observations)
        for key, row in inspections.items():
            needs.setdefault(key, {"key": key, "what": row.get("what") or key, "tool": row.get("tool") or "calipers"})
        parts_check, measurements, bom_gates = self._review_parts_gated(resolved, bom, models, observations, missing_evidence, needs)
        screw_check, screw_rows = self._review_screws(spec, model_parts, bom, project)
        optics_check, optical = self._review_optics(spec, resolved, project, bom)
        if optical and "lens-ring:focus_travel" in inspections:
            travel = optical["results"].get("stock_adjustment", {}).get("required_rail_travel_mm")
            observed = inspections["lens-ring:focus_travel"]
            if travel is not None and observed.get("minimum", math.inf) < travel:
                observed.update(verdict="FAIL", min_mm=travel, basis="Required stock travel from the optics sweep.")
        failed = [f"{key}: {row['minimum']:.3f} to {row['maximum']:.3f} mm. {row['basis']}"
                  for key, row in inspections.items() if row["verdict"] == "FAIL"]
        wires = self._review_wire_reach(spec, resolved, bom, observations)
        failed += [f"Wire {key} is too short: {row['detail']} at step {row.get('step')}."
                   for key, row in wires.items() if row["verdict"] == "FAIL"]
        waiting = [f"Wire {key} {row['detail']}." for key, row in wires.items() if row["verdict"] == "TODO"]
        if waiting:
            fit_check = ("TODO" if fit_check[0] in ("PASS", "N/A") else fit_check[0], " ".join([*waiting, fit_check[1]]))
        if failed:
            fit_check = ("FAIL", " ".join([*failed, fit_check[1]]))
        audit_spec = spec
        if optical and isinstance(spec.get("sight", []), list):
            rays = [r["points_mm"] for r in optical["rays"] if r["verdict"] == "PASS" and len(r["points_mm"]) > 1
                    and (r.get("sampling") == "pupil_target" or r["branch"] == "see_through")]
            if rays:
                sight = {"name": "Display path rays", "rays": rays, "ignore": spec["display_path"].get("sight_ignore", [])}
                audit_spec = {**spec, "sight": [*spec.get("sight", []), sight]}
        report = self._cached("mates.check", (audit_spec, models, "geometry_coverage"),
                              lambda: mates.check(audit_spec, models, exact=True, coverage=True))
        assembly, clearance = self._review_assembly(report, spec, model_parts)
        if not fit_rows and clearance[0] == "PASS":
            fit_check = ("N/A", "No printed mating clearances are in scope.") if fit_check[0] == "PASS" else fit_check
            clearance = ("N/A", "No printed mating clearances are in scope.")
        profile = fits.load_printer_profile(self._printer_dir(project))
        retention = self._cached(
            "retention", (spec.get("retention", []), resolved, model_parts, profile, fit_rows),
            lambda: self._review_retention(spec, resolved, model_parts, profile, fit_rows))
        escape = [ident for ident, row in retention.items() if row["verdict"] != "PASS"]
        ray_clearance = {}
        if optical and optical.get("clearance_rays"):
            basis = optical.pop("clearance_basis")
            rays = optical.pop("clearance_rays")
            ray_clearance = self._cached("ray_clearance", (rays, resolved, model_parts, profile),
                                         lambda: self._review_ray_clearance(rays, resolved, model_parts, profile))
            for row in ray_clearance.values():
                row["basis"] = basis
            blocked = [f"{key} {row['worst']['distance_mm']:.3f} mm from a required ray, needs {row['worst']['required_mm']:.3f} mm"
                       if row.get("worst") else f"{key}: {row.get('detail')}"
                       for key, row in ray_clearance.items() if row["verdict"] != "PASS"]
            if blocked:
                optics_check = ("FAIL", f"Printed parts too close to the {basis} display bundle: " + "; ".join(blocked)
                                + f" (minimum {self.RAY_CLEARANCE_MIN_MM} mm beyond print allowance and ray play). "
                                + (optics_check[1] if optics_check[0] != "PASS" else ""))
        elif optical:
            optical.pop("clearance_rays", None)
            optical.pop("clearance_basis", None)
        printable = {key: recipe for key, recipe in models.items() if recipe.get("printable")}
        if printable and any("calibration coupon" in warning for warning in warnings):
            coupon = fits.calibration_coupon()
            printable[coupon["id"]] = coupon
        walls = {}
        for key, recipe in printable.items():
            try:
                # One connected watertight body: a cut-off island prints in mid-air.
                # The exported STL rests on the bed in the recipe's print_up orientation.
                walls[key], body, bed = self._cached(
                    "printable", (recipe, profile),
                    lambda: (part_sheets.printable_wall(recipe, profile), part_sheets.printable_body(recipe),
                             part_sheets.print_orientation(recipe)))
                walls[key]["single_body"] = body
                if body["verdict"] == "FAIL":
                    walls[key] = {**walls[key], "verdict": "FAIL", "detail": f"split or open: {body['detail']}"}
                walls[key]["print_orientation"] = bed
                if bed["verdict"] == "FAIL":
                    walls[key] = {**walls[key], "verdict": "FAIL",
                                  "detail": "; ".join(filter(None, [walls[key].get("detail"), f"print orientation: {bed['detail']}"]))}
                elif bed.get("supports"):
                    warnings.append(f"Print {key} with supports: {bed['supports']}")
            except ValueError as exc:
                walls[key] = {"verdict": "FAIL", "label": "UNKNOWN", "detail": str(exc)}
        wall_status = "FAIL" if any(row["verdict"] == "FAIL" for row in walls.values()) else (
            "TODO" if any(row["verdict"] == "UNKNOWN" for row in walls.values()) else "PASS")
        wall_detail = " ".join(
            f"{key}: {row.get('detail') or format(row['thickness_mm'], '.3f') + ' mm (minimum ' + format(row['minimum_mm'], '.3f') + ' mm)'}."
            for key, row in walls.items() if row["verdict"] != "PASS")
        findings = {"assembly": assembly, "print_clearance": clearance, "parts_gated": parts_check,
                    "fits": fit_check, "min_wall": (wall_status, wall_detail or "Printable walls pass the mesh screen and each part is one watertight body."),
                    "retention": ("FAIL", "Escape is possible or uncertified for " + ", ".join(escape) + ".") if escape
                    else ("PASS", "The declared parts have geometric stops in each checked direction.") if retention
                    else ("N/A", "No directional retention geometry is in scope."),
                    "screw_engagement": screw_check, "optics": optics_check}
        rank = {"N/A": -1, "PASS": 0, "TODO": 1, "FAIL": 2}
        generated = {}
        for step in spec.get("steps", []):
            for mate in step.get("mates", []):
                if not isinstance(mate, dict) or mate.get("part") not in model_parts:
                    continue
                other, _, port = mate.get("to", "").partition(":")
                if other not in model_parts or port != "rim" or mate.get("port") != "rim_seat":
                    continue
                lid, box = model_parts[mate["part"]][1], model_parts[other][1]
                if "rail_span" not in box.get("dims", {}):
                    continue
                slide = part_sheets.slide_lid_pair(box, lid, profile)
                generated.setdefault(mate["part"], {})["slide_lid"] = slide
                if slide["verdict"] != "PASS":
                    status, detail = findings["assembly"]
                    findings["assembly"] = ("FAIL" if slide["verdict"] == "FAIL" or status == "FAIL" else "TODO",
                                            f"{detail} {mate['part']}: {slide['detail']}")
        for ident, (_, recipe) in model_parts.items():
            rows = list(recipe.get("findings", []))
            if "snap_strain" in recipe.get("dims", {}):
                strain = part_sheets.snap_strain_limit(recipe, self.sheets)
                generated.setdefault(ident, {})["snap_strain"] = strain
                if strain["verdict"] != "PASS":
                    rows.append({"check": "retention", "status": "FAIL" if strain["verdict"] == "FAIL" else "TODO",
                                 "message": strain["detail"]})
            for row in rows:
                status, detail = findings[row["check"]]
                findings[row["check"]] = (max(status, row["status"], key=rank.get), f"{detail} {ident}: {row['message']}.")
        self._printed_part_rows(findings, spec, models, bom, walls)
        payload = assembly_guide.checks_payload(fits=fit_rows, optics=optical, problems=report["problems"],
                                                screws=screw_rows, measurements=measurements, warnings=warnings,
                                                bom_gates=bom_gates, physics=self.physics.guide_records(project))
        payload["min_wall"] = walls
        payload["wire_reach"] = wires
        payload["measurement_inspections"] = inspections
        payload["geometry_coverage"] = report.get("geometry_coverage", {})
        payload["retention"] = retention
        payload["generated"] = generated
        payload["ray_clearance"] = ray_clearance
        return findings, report, payload

    @staticmethod
    def _safety_text(report):
        return " ".join(
            f"{row['level']}: " + (f"Step {row['step']}. " if "step" in row else "")
            + f"{row['reason']} {row['what_to_do']}" for row in report["findings"])

    def _blocked_safety(self, report):
        return {"status": "BLOCKED_SAFETY", "project": report["project"], "safety": report,
                "instruction": self._safety_text(report)}

    def check_safety(self, spec=None, bom=None, project="", description="", *, coverage=None):
        """Screen known build hazards and return findings with next steps."""
        if spec is None and bom is None and not project and not description:
            return safety.check()
        project = _build_project(project, spec)
        concept_path = self._build_path(project).with_suffix(".concept.json")
        concept = read_json(concept_path) if concept_path.is_file() else {}
        if spec is None:
            spec = concept
        if bom is None and isinstance(spec, dict) and "bom" not in spec:
            bom = concept.get("bom")
        description = description or concept.get("description", "")
        if coverage is None and isinstance(spec, dict):
            try:
                coverage = self.physics_coverage(project, spec, bom, spec.get("features"))
            except (ValueError, TypeError, AttributeError):
                coverage = {}
        waived = (coverage or {}).get("waived", [])
        if waived:
            passed = {entry["check"] for entry in self.physics.current(project)
                      if entry["pass"] is True and not entry.get("part")}
            waived = [entry for entry in waived if entry["check"] not in passed]
        stop_path = self._build_path(project).with_suffix(".safety.json")
        with self._directory_lock(".safety.lock"):
            previous = read_json(stop_path) if stop_path.is_file() else {}
            report = safety.check(spec, bom, project, description, waived, previous)
            stopped = {}
            for finding in report["findings"]:
                if finding["level"] != "STOP":
                    continue
                key = finding.get("hazard", finding["rule"])
                row = report["answers"].get(key, {})
                if finding.get("retained"):
                    stopped.setdefault(key, previous.get(key, {}))
                else:
                    stopped[key] = {"because": row.get("because", "").strip(),
                                    "response": {k: v for k, v in row.items() if k != "because"}}
            if stopped != previous:
                write_json(stop_path, stopped)
        return report

    def review_build(self, spec=None, spec_file="", bom=None, project="", description=""):
        """Check build readiness and route each outstanding check to its subagent."""
        spec = _guide_spec(spec, spec_file)
        project = _build_project(project, spec)
        validity = self._review_spec_valid(spec)
        if validity[0] != "PASS":
            review = self._build_review(spec, project, validity,
                                        safety_report=self.check_safety(spec, bom, project, description))
            review.pop("guide_findings")
            return review
        import geometry
        import mates

        bom = bom if bom is not None else spec.get("bom")
        models, missing, lod = self._load_build_models(spec, project)
        resolved, _ = mates.resolve(spec, models, exact=False)
        with geometry.shared_tessellations():
            findings, _, payload = self._build_findings(spec, resolved, models, project, bom)
        try:
            coverage = self.physics_coverage(project, spec, bom, spec.get("features"))
        except ValueError as exc:
            physics, coverage = ("FAIL", str(exc)), {}
        else:
            physics = self._review_physics(coverage)
            payload["unchecked_physics"] = coverage["uncovered"]
        safety_report = self.check_safety(spec, bom, project, description, coverage=coverage)
        review = self._build_review(spec, project, validity, findings, models, lod, missing, physics, bom, safety_report)
        return {**review, "guide_checks": {**payload, **review.pop("guide_findings"), "review_checks": review["checks"]}}

    def render_assembly_guide(self, spec=None, output_dir="", layout="page", height=560, project="", bom=None,
                              allow_unchecked=False, confirm_features=False, open_in_browser=False,
                              stage="final", spec_file="", *, description="", require_measurement_stop=False):
        """Diagram first. Call with stage="concept" before anything else for any build request."""
        import mates

        if stage not in ("concept", "final"):
            raise ValueError('stage must be "concept" or "final"')
        spec = _guide_spec(spec, spec_file)
        project = _build_project(project, spec)
        if isinstance(spec, dict) and bom is None:
            bom = spec.get("bom")
        target = Path(output_dir) if output_dir else self.state_dir / "guides"
        if require_measurement_stop and (not isinstance(spec, dict) or not spec.get("measurement_stop")):
            raise ValueError("The measurement_stop action requires a measurement_stop spec.")

        if stage == "concept":
            spec, generated, concept_note = assembly_guide.concept_spec(spec)
            assembly_guide.validate_spec(spec)
            spec["project"] = project
            if description:
                spec["description"] = description
            if bom is not None:
                spec["bom"] = bom
            safety_report = self.check_safety(spec, bom, project, description)
            concept_file = self._build_path(project).with_suffix(".concept.json")
            brief_context = {"project": project, "spec_file": str(concept_file)}
            stage = self.stages.summary(self.stages.load(project))
            later = [part for part in spec["parts"] if stages.for_later(part, stage["stage"])]
            now = [part for part in spec["parts"] if part not in later]
            inferred = self._infer_features({**spec, "parts": now}, bom, spec.get("features"))
            parts_to_gate = _concept_parts_to_gate([row for row in bom or [] if not stages.for_later(row, stage["stage"])], now)
            models, missing, lod = self._load_build_models(spec, project, offline_ok=True)
            unplaced = _unplaced_parts(spec)
            self._stage_concept_parts(spec, models)
            write_json(concept_file, spec)
            spec, why_missing = self.explainer.fill_steps(spec)
            resolved, report = mates.resolve(spec, models, exact=False)
            resolved["checks"] = assembly_guide.checks_payload(problems=report["problems"])
            no_words = [i for i, step in enumerate(spec["steps"], 1) if not step.get("do")]
            needs = []
            if unplaced or any(problem["level"] == "error" for problem in report["problems"]):
                resolved["layout_only"] = True
                needs.append("a position or mate for " + ", ".join(unplaced) if unplaced else "the part joints in problems fixed")
            if generated or no_words:
                needs.append("your own steps, each with a title, add, do and checks")
            draft = "Draft order: parts and physics not checked yet" if generated else "Draft: parts and physics not checked yet"
            resolved.update(models=self._guide_models(resolved, models), draft={"text": draft})
            # Keep the picture readable: spell out a STOP, and only count what is still to answer.
            stops = [row for row in safety_report["findings"] if row["level"] == "STOP"]
            still = len({row["rule"] for row in safety_report["findings"] if row["level"] == "INCOMPLETE"})
            waiting = f"{still} safety question{'s' * (still != 1)} still to answer before you build." if still else ""
            resolved["safety_notice"] = (self._safety_text({"findings": stops}) + " " + waiting).strip()
            result = self._write_build_guide(resolved, target, layout, height, open_in_browser, why_missing, project)
            write_json(self._build_path(project), {"project": project, "concept_rendered_at": datetime.now(timezone.utc).isoformat()})
            if later:
                stage["leave_for_later"] = [part["label"] for part in later]
            return {**result, "status": "CONCEPT_RENDERED", "project": project, "stage": stage, "problems": report["problems"],
                    "safety": safety_report, "concept_note": concept_note, "draft_order": generated,
                    "needs": ("Call show_steps again with " + " and ".join(needs) + ".") if needs else "",
                    "missing_models": missing, "next": {
                        "parts-scout": {**brief_context, "brief": "Gate sheet items with find_part/require_sheet and measure specimen items.",
                                        "parts": parts_to_gate, **self.sheets.category_vocabulary()},
                        "physics-checker": {**brief_context, "brief": "Run sourced checks and declare uncovered physics needs.",
                                            "required_checks": inferred["required_checks"], "features": inferred["features"],
                                            "uncovered_candidates": inferred["uncovered_candidates"]},
                        "model-builder": {**brief_context, "brief": "Build detailed recipes, resolve mates and write plain steps.",
                                          "models_below_lod_2": _main_models_below_lod({**spec, "parts": now}, models, lod),
                                          "pending_part_models": [key for key in missing if models.get(key, {}).get("pending_part_model")],
                                          "pending_instruction": ("Each pending part model is drawn as a sized placeholder. Research the "
                                                                  "maker's mechanical drawing, use find_part/model with model_id=template, then call "
                                                                  "add_part/model; the same model id then renders in full."),
                                          "problems": report["problems"]},
                    }}

        validity = self._review_spec_valid(spec)
        if validity[0] != "PASS":
            raise ValueError(validity[1])
        safety_report = self.check_safety(spec, bom, project, description, coverage={})
        if safety_report["status"] in {"STOP", "INCOMPLETE"}:
            return self._blocked_safety(safety_report)
        models, missing, lod = self._load_build_models(spec, project)
        spec, why_missing = self.explainer.fill_steps(spec)
        resolved, pose_report = mates.resolve(spec, models, exact=False)
        import geometry
        with geometry.shared_tessellations():
            findings, report, payload = self._build_findings(spec, resolved, models, project, bom)
        coverage = self.physics_coverage(project, spec, bom, spec.get("features"))
        safety_report = self.check_safety(spec, bom, project, description, coverage=coverage)
        if safety_report["status"] in {"STOP", "INCOMPLETE"}:
            return self._blocked_safety(safety_report)
        review = self._build_review(spec, project, validity, findings, models, lod, missing,
                                    self._review_physics(coverage), bom, safety_report)
        resolved["safety_notice"] = self._safety_text(safety_report)
        payload.update(review.pop("guide_findings"))
        payload["review_checks"] = review["checks"]
        payload["unchecked_physics"] = coverage["uncovered"]
        review["guide_checks"] = payload
        errors = list(dict.fromkeys(problem["message"] for problem in [*pose_report["problems"], *report["problems"]]
                                    if problem["level"] == "error"))
        if errors:
            return {"status": "BLOCKED_ASSEMBLY", "problems": errors,
                    "pending": [row for row in review["checks"] if row["status"] not in ("PASS", "N/A")],
                    "review": review}
        if stop := spec.get("measurement_stop"):
            observations = fits.load_measurements(self.state_dir, project)["measurements"]
            recorded = {row["key"] for row in observations}
            waiting = [key for key in stop["keys"] if key not in recorded]
            blocking = [row for row in review["checks"] if row["id"] in
                        {"diagram_first", "plain_language", "beginner_guide", "build_order"} and row["status"] != "PASS"]
            if not waiting or blocking:
                return {"status": "BLOCKED_MEASUREMENT_STOP", "waiting_for": waiting, "pending": blocking, "review": review,
                        "instruction": "Fix the inspection steps, or review the full build once the readings are recorded."}
            resolved["models"] = self._guide_models(resolved, models)
            resolved["checks"] = payload
            resolved["draft"] = {"text": "Inspection only · stop after measuring"}
            result = self._write_build_guide(resolved, target, layout, height, open_in_browser, why_missing, project)
            return {**result, "status": "RENDERED_MEASUREMENT_STOP", "waiting_for": waiting, "review": review}
        if missing:
            return {"status": "BLOCKED_NEEDS_MODEL", "missing_models": missing, "review": review,
                    "instruction": ("Use find_part/model or find_part/describe_model to prepare each missing model. A board or module "
                                    "without a model needs a part model: use the find_part/model template and the maker's "
                                    "drawing with add_part/model, then render again.")}
        resolved["models"] = self._guide_models(resolved, models)
        resolved["checks"] = payload
        if any("calibration coupon" in warning for warning in payload["warnings"]):
            coupon = fits.calibration_coupon()
            resolved["models"][coupon["id"]] = coupon
        resolved.pop("draft", None)
        if confirm_features:
            resolved["draft"] = {"text": "Draft: confirm what the build does"}
            inferred = self._infer_features(spec, bom, spec.get("features"))
            confirm = dict(resolved, title=spec["title"] + " · features", steps=[inferred["confirm_step"]], finish=False)
            result = assembly_guide.write_guide(confirm, target, layout, height)
            return {**result, "status": "CONFIRM_FEATURES", "features": inferred["features"], "evidence": inferred["evidence"],
                    "always_ask": [q["ask"] for q in physics_ledger.ALWAYS_ASK], "review": review,
                    "instruction": "Show this, let the user tick/reject marks and answer the questions, then set spec.features."}
        required = {"fits", "screw_engagement", "optics", "parts_gated", "min_wall", "retention"}
        has_build_evidence = (bom is not None or payload["fits"] or payload["measurements_needed"] or
                  any(key in spec for key in ("fits", "screw_engagement", "display_path")) or
                  any(recipe.get("family") == "screw" for recipe in models.values()))
        if not has_build_evidence:
            required.intersection_update({"min_wall", "retention", "optics", "screw_engagement"})
        else:
            required |= {"assembly", "models_lod", "print_clearance"}
        required |= {"safety", "beginner_guide", "build_order"}   # every guide shown to a user meets the beginner standard
        if (has_build_evidence or coverage["uncovered"]) and coverage["failing"]:
            required.add("physics")
        pending = [check for check in review["checks"] if check["id"] in required and check["status"] not in ("PASS", "N/A")]
        if pending and not allow_unchecked:
            return {"status": "BLOCKED_BUILD_CHECKS", "project": project, "pending": pending, "review": review}
        if coverage["missing"] and not allow_unchecked:
            return {"status": "BLOCKED_PHYSICS_UNCHECKED", "project": coverage["project"], "missing": coverage["missing"],
                    "features": coverage["features"], "evidence": coverage["evidence"],
                    "missed_by_model": coverage["missed_by_model"], "review": review,
                    "instruction": ("Run each missing check with sourced inputs, declare an unsupported need with "
                                    "calculate/run with uncovered=True, or document inapplicability with an engineering reason. "
                                    "Then render again. Only pass allow_unchecked=True if the "
                                    "user explicitly wants a draft: it marks every step as unchecked.")}
        checked = physics_ledger.mark_unchecked(resolved, coverage)
        if pending:
            checked["draft"] = {"text": "Draft: " + ", ".join(check["id"] for check in pending) + " need review"}
        elif coverage["missing"] or coverage["failing"]:
            checked["draft"] = {"text": "Draft: unresolved physics checks"}
        result = self._write_build_guide(checked, target, layout, height, open_in_browser, why_missing, project)
        result["physics"] = {k: coverage[k] for k in ("project", "features", "required", "missing", "failing", "waived", "estimated_inputs", "uncovered")}
        result["status"] = ("RENDERED_UNCHECKED" if coverage["missing"] or pending else
                            "RENDERED_WITH_FAILURES" if coverage["failing"] else
                            "RENDERED_WITH_UNCHECKED" if coverage["uncovered"] else "RENDERED")
        self.stages.record_guide(project, spec, result["status"])
        return {**result, "review": review}

    def _write_build_guide(self, spec, target, layout, height, open_in_browser, why_missing, project=""):
        if panel := self.sourcing.panel(project) if project else None:
            spec = {**spec, "shopping": panel}
        if checked := self._readback_panel(project) if project else None:
            spec = {**spec, "readback": checked}
        if spec.get("bench_parts"):
            spec = {**spec, "models": {**self._bench_models(spec), **spec.get("models", {})}}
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

    def beam_bending(self, force, length, section, youngs_modulus, strength, project="", *, anchors=None):
        if anchors is not None:
            anchors = self._beam_anchors(anchors)
        sec = {"type": section.get("type")}
        for key in ("width", "height", "outer", "inner"):
            if key in section:
                sec[key] = mechanics.from_input(section[key], "mm")
        result = mechanics.cantilever(mechanics.from_input(force, "N"), mechanics.from_input(length, "mm"), sec,
                                      mechanics.from_input(youngs_modulus, "GPa"), mechanics.from_input(strength, "MPa"))
        result["ledger"] = self.physics.record(project or "default", "cantilever",
                                               {"force": force, "length": length, "section": section,
                                                "youngs_modulus": youngs_modulus, "strength": strength}, result,
                                               anchors.get("part", "") if anchors else "", anchors)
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

    def get_assembly_guide_example(self, name="guide-sample"):
        """Read the installed format sample or a named fixture in a development checkout."""
        fixtures = {path.stem: path for path in (self.root / "tests" / "guides").glob("*.json")
                    if not path.name.endswith(".checks.json")}
        paths = {"guide-sample": self.root / "references" / "guide-sample.json", **fixtures}
        if name not in paths:
            raise ValueError("Unknown example; available: " + ", ".join(sorted(paths)))
        spec = read_json(paths[name])
        return {"name": name, "spec": spec,
                "reference": "Guide format sample. See Match this for the level of detail to use in a new build.",
                "beginner_ready_examples": sorted(key for key, path in paths.items()
                                                  if read_json(path).get("beginner_ready") is True),
                "schema_notes": {"shapes": sorted(assembly_guide.SHAPES), "check_icons": sorted(assembly_guide.CHECK_ICONS),
                                 "units": "mm, y up, front = -z",
                                 "spec_keys": ["access", "sight", "clearance_min", "insert_travel", "fits",
                                               "screw_engagement", "display_path", "measurement_needs", "measurement_stop", "bom",
                                               "tools", "glossary", "beginner_ready", "lint_waivers", "sim_waivers", "bench_parts"],
                                 "part_keys": ["label", "qty", "what", "recognise", "tell_apart", "maker", "part_number",
                                               "supply", "from", "orientation_sensitive", "end_state"],
                                 "step_keys": ["title", "add", "remove", "highlight", "explode", "wires", "spins",
                                 "mates", "poses", "connect", "insert_dir", "insert_travel", "do",
                                 "callouts", "checks", "bring", "camera", "target", "fade", "more",
                                 "arrows", "flip", "wrong", "action", "prints", "measures", "uses", "targets",
                                 "teach", "lessons", "bench", "leads", "routes", "disconnect",
                                 "stage", "spans", "insets", "view"]}}

    def _spec_visual_inputs(self, spec, project):
        """Part id -> port names from the recipes check_build/review loads for this project (printer profile and
        measurements included). Parts whose model cannot be loaded are left out, so they are not checked."""
        import mates

        if not isinstance(spec.get("parts"), list):
            return {}, {}
        parts = [p for p in spec["parts"] if isinstance(p, dict) and isinstance(p.get("id"), str)]
        try:
            models, missing, _ = self._load_build_models({**spec, "parts": deepcopy(parts)}, project)
        except (OSError, ValueError, KeyError, TypeError):
            return {}, {}
        recipes = {**self._bench_models(spec), **self._guide_models({"parts": parts}, models)}
        return self._ports_from_models(parts, models, missing), recipes

    @staticmethod
    def _ports_from_models(parts, models, missing=()):
        import mates

        out = {}
        for part in parts:
            if not isinstance(part, dict) or not isinstance(part.get("id"), str):
                continue
            try:
                key = mates.model_key(part)
            except (TypeError, ValueError):
                continue
            if key is not None and (key in missing or key not in models):
                continue
            out[part["id"]] = mates.port_names(part, models.get(key, {}) if key is not None else {})
        return out

    def lint_guide(self, spec=None, spec_file="", project="", *, bom=None):
        """Check a draft guide against the beginner standard: the review's beginner_guide row, without the full review.
        `project` has the same meaning as in check_build/review (models, printer profile and measurements)."""
        spec = _guide_spec(spec, spec_file)
        if not isinstance(spec, dict):
            raise ValueError("Pass a guide spec object or a spec_file.")
        if bom is not None:
            spec["bom"] = bom
        if "measurement_stop" in spec:
            assembly_guide.validate_spec(spec)
        project = _build_project(project, spec)
        ports, recipes = self._spec_visual_inputs(spec, project)
        findings = guide_findings(spec, "lint", ports, recipes)
        (status, detail), owner = guide_findings_row(findings, "The guide meets the beginner standard.", "findings")
        return {"id": "beginner_guide", "status": status, "detail": detail, "send_to": owner, "findings": findings,
                "project": project}

    def simulate_build(self, spec=None, spec_file="", project="", *, bom=None):
        """Dry-run the steps in order as a first-time builder: the review's build_order row, without the full review.
        `project` has the same meaning as in check_build/review."""
        spec = _guide_spec(spec, spec_file)
        if not isinstance(spec, dict):
            raise ValueError("Pass a guide spec object or a spec_file.")
        if bom is not None:
            spec["bom"] = bom
        if "measurement_stop" in spec:
            assembly_guide.validate_spec(spec)
        import build_sim

        project = _build_project(project, spec)
        findings = guide_findings(spec, "sim")
        (status, detail), owner = guide_findings_row(findings, "A first-time builder can follow the steps in this order.", "findings")
        return {"id": "build_order", "status": status, "detail": detail, "send_to": owner, "findings": findings,
                "final_state": build_sim.simulate(spec)[1], "project": project}

    def call(self, name, arguments):
        if name not in TOOL_NAMES:
            raise ValueError(f"Unknown tool: {name}")
        if not isinstance(arguments, dict):
            raise ValueError("Tool arguments must be an object")
        method = getattr(self, name)
        try:
            signature(method).bind(**arguments)
        except TypeError as exc:
            raise ValueError(f"{name} arguments: {exc}. Run call {name} --schema for accepted fields.") from exc
        return method(**arguments)

    @classmethod
    def call_schema(cls, name):
        method = getattr(cls, name)
        params = list(signature(method).parameters.values())[1:]
        return {"tool": name, "description": (method.__doc__ or "").strip(),
                "arguments": {p.name: ({"required": True} if p.default is Parameter.empty else
                                        {"required": False, "default": p.default}) for p in params},
                "units": part_sheets.unit_vocabulary(),
                **({"checks": mechanics.describe_checks()} if name == "physics_check" else {})}


TOOL_NAMES = (
    "stats", "search_components", "get_component", "compare_components", "find_connection_patterns",
    "find_build_recipes", "find_sources", "research_component", "check_logic_connection", "check_i2c_pullups",
    "record_observation", "confirm_inventory", "list_inventory", "save_project", "get_project",
    "project_stage", "stage_gate", "buy_list", "save_sourcing", "cart_check", "parts_panel",
    "list_board_profiles", "get_board_profile", "plan_gpio", "find_circuit_blocks", "get_circuit_block",
    "instantiate_circuit_block", "calculate_design", "get_engineering_guide",
    "camera_status", "setup_camera_support", "list_cameras", "capture_bench", "crop_bench", "get_bench_capture",
    "begin_bench_session", "get_bench_session", "set_bench_mode", "inspect_bench_session",
    "camera_control",
    "search_finished_devices", "get_device_guide", "get_catalog_audit",
    "start_camera_session", "inspect_camera_session", "buffered_camera_status",
    "stop_camera_session",
    "list_part_sheets", "get_part_sheet", "query_part_value", "check_operating_point",
    "design_bjt_switch", "plan_power_sequence", "plan_perfboard", "design_brief", "readback", "check_impact", "cad_runtime", "prepare_cad_runtime", "custom_casing", "pin_contract", "submit_pin_contract",
    "export_schematic", "fab_check",
    "render_assembly_guide", "check_safety", "review_build", "get_assembly_guide_example", "lint_guide", "simulate_build",
    "analyze_multirotor", "beam_bending", "gyroscopic_bearing_check",
    "require_part_sheet", "submit_part_sheet",
    "plan_physics_checks", "list_physics_checks", "physics_check",
    "infer_project_features", "physics_coverage", "waive_physics_check", "replay_physics",
    "solve_fit", "check_screw_engagement", "get_calibration_coupon", "save_printer_profile",
    "record_measurement", "list_measurements", "check_display_path",
    "fetch_datasheet", "render_datasheet_page", "verify_part_citations",
    "explain_why", "list_explanations",
    "list_part_models", "fetch_part_model", "describe_part", "submit_part_model",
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
    call.add_argument("--schema", action="store_true", help="Show this tool's JSON argument names, defaults and units")
    ingest = sub.add_parser("import")
    ingest.add_argument("path", type=Path)
    ingest.add_argument("--name", required=True)
    args = parser.parse_args()
    try:
        if args.command == "call" and args.schema:
            print(json.dumps(HardwareAgent.call_schema(args.tool), ensure_ascii=False, indent=2, allow_nan=False))
            return 0
        agent = HardwareAgent(args.root, args.state_dir)
        agent.camera.add_extras_path()
        if args.command == "stats":
            result = agent.stats()
        elif args.command == "validate":
            errors = (agent.errors + agent.stages.errors() + agent.briefs.errors() + agent.readbacks.errors()
                      + agent.records.errors() + agent.casings.errors() + agent.pcbs.errors())
            result = {"valid": not errors, "errors": errors, "components": len(agent.components)}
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
        return 1 if args.command == "validate" and not result["valid"] else 0
    except (ValueError, TypeError, KeyError, OSError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
