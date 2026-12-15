"""Circuit-block retrieval, explicit part counts, GPIO allocation and design math.

These tools expose assumptions and partial results. They do not simulate a circuit,
verify an actual assembly or replace the selected device's implementation documents.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import re


GUIDES = {
    "match-this": "match-this.md",
    "build-guide-spec": "build-guide-spec.md",
    "part-model": "part-model.md",
    "printed-part": "printed-part.md",
    "fit-and-optics-maths": "fit-and-optics-maths.md",
    "design-dossier": "design-dossier.md",
    "connection-verification": "connection-verification.md",
    "bench-observation": "bench-observation.md",
    "project-engineering": "project-engineering.md",
    "mechanical-integration": "mechanical-integration.md",
    "princeton-robotics-pilot": "princeton-robotics-pilot.md",
    "robotics-engineering": "robotics-engineering.md",
    "princeton-robotics-planning": "princeton-robotics-planning.md",
    "princeton-robotics-control-estimation": "princeton-robotics-control-estimation.md",
    "princeton-robotics-learning": "princeton-robotics-learning.md",
    "princeton-robotics-2022": "princeton-robotics-2022.md",
    "discrete-circuit-design": "discrete-circuit-design.md",
    "gpio-and-expansion": "gpio-and-expansion.md",
    "connection-design": "connection-design.md",
    "bench-vision": "bench-vision.md",
    "voice-workbench": "voice-workbench.md",
    "research-method": "research-method.md",
    "engineering-tools": "engineering-tools.md",
    "buffered-camera": "buffered-camera.md",
    "bench-coach": "bench-coach.md",
    "processors": "processors.md",
    "power-interfaces": "power-interfaces.md",
    "sensors-modules": "sensors-modules.md",
    "specialty": "specialty.md",
    "catalogue-index": "catalogue-index.md",
    "runtime": "runtime.md",
    "data-contract": "data-contract.md",
}


def finite(value, name, minimum=None, positive=False):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    if positive and value <= 0 or minimum is not None and value < minimum:
        raise ValueError(f"{name} is outside the allowed range")
    return float(value)


def positive(p, key):
    if key not in p:
        raise ValueError(f"Missing parameter: {key}")
    return finite(p[key], key, positive=True)


class EngineeringLibrary:
    def __init__(self, root):
        self.root = Path(root)
        self.errors = []
        self.blocks = self._load("circuit-blocks.json", "blocks")
        self.boards = self._load("board-profiles.json", "profiles")
        self.checklists = self._load("engineering-checklists.json", "checklists")
        for block in self.blocks.values():
            if not block.get("sources") or not block.get("parts") or not block.get("nets"):
                self.errors.append(f"Circuit block {block['id']} lacks sources, parts or nets")
            refs = set()
            for part in block.get("parts", []):
                if part.get("ref") in refs:
                    self.errors.append(f"Circuit block {block['id']} has duplicate part refs")
                refs.add(part.get("ref"))
                if type(part.get("quantity")) is not int or part["quantity"] < 1:
                    self.errors.append(f"Circuit block {block['id']} has invalid part quantity")
                if part.get("population") not in {"required", "conditional"}:
                    self.errors.append(f"Circuit block {block['id']} must distinguish required/conditional parts")
        for board in self.boards.values():
            pins = board.get("pins", [])
            if not board.get("source_urls") or not pins:
                self.errors.append(f"Board {board['id']} lacks sourced pins")
            if len({p.get("gpio") for p in pins}) != len(pins):
                self.errors.append(f"Board {board['id']} has duplicate GPIO identities")
            for pin in pins:
                if not pin.get("gpio") or not pin.get("header") or not isinstance(pin.get("capabilities"), list):
                    self.errors.append(f"Board {board['id']} has incomplete GPIO/header mapping")

    def _load(self, filename, key):
        path = self.root / "data" / filename
        if not path.exists():
            return {}
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
        result = {}
        for item in doc.get(key, []):
            if item["id"] in result:
                self.errors.append(f"Duplicate engineering id: {item['id']}")
            result[item["id"]] = item
        return result

    def list_board_profiles(self):
        return {"boards": [{k:b.get(k) for k in ("id", "name", "board_revision", "processor", "logic_voltage_v")}
                            | {"exposed_gpio_entries":len(b["pins"])} for b in self.boards.values()],
                "note":"Exact profiles only. A similar board name does not establish the same header layout."}

    def get_board_profile(self, board_id):
        if board_id not in self.boards:
            raise ValueError(f"Unknown board profile: {board_id}; list profiles first")
        return self.boards[board_id]

    def get_circuit_block(self, block_id):
        if block_id not in self.blocks:
            raise ValueError(f"Unknown circuit block: {block_id}")
        return self.blocks[block_id]

    def find_circuit_blocks(self, query="", limit=5):
        if type(limit) is not int or not 1 <= limit <= 15:
            raise ValueError("limit must be 1 to 15")
        tokens = set(re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", str(query).casefold())) - {"a","the","for","and","to","how","build"}
        ranked = []
        for block in self.blocks.values():
            label = json.dumps([block["id"],block["title"],block.get("aliases",[])],ensure_ascii=False).casefold()
            body = json.dumps(block,ensure_ascii=False).casefold()
            score = 1 if not query else sum(10 if t in label else 1 if t in body else 0 for t in tokens)
            if score:
                ranked.append((score,block))
        ranked.sort(key=lambda pair:(-pair[0],pair[1]["id"]))
        return {"blocks":[{k:b.get(k) for k in ("id","title","purpose","topology","applies_when")}
                           for _,b in ranked[:limit]],
                "next_step":"Read the full block, select the exact parts and operating assumptions, then calculate values and resolve physical pins."}

    def get_engineering_guide(self, topic):
        if topic == "list":
            return {"topics":list(GUIDES),"checklists":[{"id":c["id"],"title":c["title"]} for c in self.checklists.values()],
                    "checklist_access":"Use topic=checklist:<id> to retrieve one checklist."}
        if topic.startswith("checklist:"):
            ident=topic.split(":",1)[1]
            if ident not in self.checklists:
                raise ValueError("Unknown checklist id")
            return self.checklists[ident]
        if topic not in GUIDES:
            raise ValueError("Unknown guide; use topic=list")
        path = self.root / "references" / GUIDES[topic]
        if not path.exists():
            raise ValueError(f"Guide not installed: {topic}")
        return {"topic":topic,"content":path.read_text(encoding="utf-8"),
                "note":"Engineering guidance and worked assumptions; verify application-specific parts and measurements."}

    def instantiate_circuit_block(self, block_id, instance_id="block", channels=1, include_conditional_refs=None):
        block = self.get_circuit_block(block_id)
        if not isinstance(instance_id,str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*",instance_id):
            raise ValueError("instance_id must be a lowercase slug")
        if type(channels) is not int or not 1 <= channels <= 256:
            raise ValueError("channels must be an integer from 1 to 256")
        include = set(include_conditional_refs or [])
        known = {p["ref"] for p in block["parts"] if p["population"] == "conditional"}
        if include - known:
            raise ValueError("Unknown conditional part refs: "+", ".join(sorted(include-known)))
        parts, unresolved = [], []
        count = 0
        classes = {"bjt","nmos","pmos","mosfet","transistor"}
        for original in block["parts"]:
            item = dict(original)
            item["ref"] = f"{instance_id}.{original['ref']}"
            item["quantity"] = original["quantity"] * channels
            item["quantity_basis"] = f"{original['quantity']} per block x {channels} channel(s)"
            if original["population"] == "conditional" and original["ref"] not in include:
                unresolved.append(item)
                continue
            parts.append(item)
            if original.get("component_class") in classes:
                count += item["quantity"]
        return {"block_id":block_id,"instance_id":instance_id,"channels":channels,"populated_parts":parts,
                "conditional_parts_to_resolve":unresolved,"external_discrete_transistor_count":count,
                "quantity_status":"conditional_parts_unresolved" if unresolved else "all_block_populations_selected",
                "logical_nets_per_channel":block["nets"],"sources":block["sources"],
                "netlist_status":"original_template_includes_conditional_parts_resolve_before_assembly",
                "note":"Counts are component packages outside ICs, not the transistors inside an IC. channels repeats the entire named block: repeating a two-channel block twice gives four signal channels. Repeated blocks have not automatically merged shared infrastructure. Resolve values, footprints, rails and physical pins before assembly."}

    @staticmethod
    def _bus(function):
        match = re.fullmatch(r"(i2c|uart|spi)(\d*)_(sda|scl|tx|rx|cts|rts|sck|clk|mosi|miso|cs)",function)
        if not match:
            return None
        protocol,index,role = match.groups()
        if protocol == "spi":
            role = {"tx":"mosi","rx":"miso","clk":"sck"}.get(role,role)
        return protocol,index,role

    def plan_gpio(self, board_id, signals, reserved_gpios=None, preserve_resources=None, allow_special_pins=False):
        board = self.get_board_profile(board_id)
        if not isinstance(signals,list) or not 1 <= len(signals) <= 48:
            raise ValueError("signals must contain 1 to 48 signal objects")
        reserved = set(reserved_gpios or [])
        preserve = set(["native_usb","console_uart","jtag"] if preserve_resources is None else preserve_resources)
        pin_map = {p["gpio"]:p for p in board["pins"]}
        if reserved-pin_map.keys():
            raise ValueError("Unknown reserved GPIOs: "+", ".join(sorted(reserved-pin_map.keys())))
        names = set()
        bus_roles = set()
        choices = {}
        exclusions = {}
        for sig in signals:
            if not isinstance(sig,dict) or not sig.get("name") or not sig.get("function"):
                raise ValueError("Each signal needs name and function")
            if sig["name"] in names:
                raise ValueError("Signal names must be unique")
            names.add(sig["name"])
            wanted = self._bus(sig["function"])
            if wanted:
                if not sig.get("bus_group"):
                    raise ValueError("Bus signals require a bus_group so related signals use one controller")
                role_key = (wanted[0],sig["bus_group"],wanted[2])
                if role_key in bus_roles:
                    raise ValueError("Duplicate function in one bus_group; use digital_output for independent software chip-selects, not duplicate aliases of one hardware CS output")
                bus_roles.add(role_key)
            options = []
            reasons = []
            if sig.get("gpio") and sig["gpio"] not in pin_map:
                raise ValueError(f"Unknown fixed GPIO for {sig['name']}: {sig['gpio']}")
            for pin in board["pins"]:
                resources = set(pin.get("resources",[]))
                if sig.get("gpio") and sig["gpio"] != pin["gpio"]:
                    continue
                if pin["gpio"] in reserved or pin.get("available") is False or resources & {"flash","psram"}:
                    reasons.append(f"{pin['gpio']}: reserved or unavailable on this exact board/module")
                    continue
                if resources & preserve or pin.get("avoid_by_default",False) and not allow_special_pins:
                    reasons.append(f"{pin['gpio']}: preserve shared resources or default pin restrictions")
                    continue
                buses = []
                if wanted:
                    for raw in pin.get("bus_functions",[]):
                        actual = self._bus(raw)
                        if not actual or actual[0] != wanted[0] or actual[2] != wanted[2]:
                            continue
                        if wanted[1] and actual[1] and wanted[1] != actual[1]:
                            continue
                        # A matrix-routed pin may be assigned to a specific available controller.
                        instances = board.get("peripheral_instances",{}).get(wanted[0],[])
                        blocked = {r["instance"] for r in board.get("reserved_peripherals",[]) if r["resource"] in preserve}
                        if wanted[1] or actual[1]:
                            candidates = [wanted[0]+(wanted[1] or actual[1])]
                        else:
                            candidates = instances or [wanted[0]+str(i) for i in range(board.get("peripheral_limits",{}).get(wanted[0],1))]
                        buses.extend(b for b in candidates if b not in blocked and (not instances or b in instances))
                    if not buses:
                        continue
                elif sig["function"] not in pin["capabilities"]:
                    continue
                for bus in buses or [None]:
                    options.append((pin,bus))
            preference = sig.get("preferred_gpios",[])
            options.sort(key=lambda pair:(preference.index(pair[0]["gpio"]) if pair[0]["gpio"] in preference else len(preference),
                                          pair[0].get("avoid_by_default",False),
                                          len(pair[0].get("bus_functions",[])),pair[0]["gpio"],pair[1] or ""))
            choices[sig["name"]] = options
            exclusions[sig["name"]] = list(dict.fromkeys(reasons))
        ordered = sorted(signals,key=lambda s:(len(choices[s["name"]]),s["name"]))
        budget = [120000]
        best = {}
        def assign(position, used, selected, groups, controllers, pwm):
            nonlocal best
            budget[0] -= 1
            if budget[0] < 0:
                return False
            if len(selected) > len(best):
                best = dict(selected)
            if position == len(ordered):
                return True
            sig = ordered[position]
            for pin,bus in choices[sig["name"]]:
                if pin["gpio"] in used:
                    continue
                group = sig.get("bus_group")
                next_groups, next_controllers, next_pwm = dict(groups),dict(controllers),dict(pwm)
                if bus and group:
                    key = (self._bus(sig["function"])[0],group)
                    if key in groups and groups[key] != bus or bus in controllers and controllers[bus] != key:
                        continue
                    next_groups[key] = bus
                    next_controllers[bus] = key
                if sig["function"] == "pwm" and "pwm_slice" in pin:
                    slice_id = pin["pwm_slice"]
                    channel = pin.get("pwm_channel")
                    existing = next_pwm.get(slice_id,{})
                    if channel in existing:
                        continue  # GPIO aliases of one hardware PWM channel cannot be independent signals.
                    freq = sig.get("frequency_hz")
                    if freq is not None:
                        finite(freq,"frequency_hz",positive=True)
                        if any(value is not None and value != freq for value in existing.values()):
                            continue
                    existing = dict(existing)
                    existing[channel] = freq
                    next_pwm[slice_id] = existing
                elif sig["function"] == "pwm" and board.get("pwm_limits",{}).get("ledc_channels"):
                    count = sum(1 for chosen,_,_ in selected.values() if chosen["function"] == "pwm")
                    if count >= board["pwm_limits"]["ledc_channels"]:
                        continue
                selected[sig["name"]] = (sig,pin,bus)
                if assign(position+1,used|{pin["gpio"]},selected,next_groups,next_controllers,next_pwm):
                    return True
                del selected[sig["name"]]
            # Retain a partial plan when the request cannot be assigned in full.
            return assign(position+1,used,selected,groups,controllers,pwm) if position+1 < len(ordered) else False
        assign(0,set(),{}, {}, {}, {})
        allocations = []
        for sig in signals:
            if sig["name"] not in best:
                continue
            _,pin,bus = best[sig["name"]]
            allocations.append({"signal":sig["name"],"function":sig["function"],"gpio":pin["gpio"],
                "board_label":pin["board_label"],"physical_header":pin["header"],"bus_instance":bus,
                "warnings":pin.get("reasons",[]),
                "pwm_slice":pin.get("pwm_slice"),"pwm_channel":pin.get("pwm_channel")})
        unassigned = [{"signal":s["name"],"reason":"No conflict-free choice found within the listed exact-board capabilities and selected preservation constraints.",
                       "excluded_examples":exclusions[s["name"]][:6]} for s in signals if s["name"] not in best]
        grouped = {}
        for sig in signals:
            bus = self._bus(sig["function"])
            if bus:
                key=(bus[0],sig["bus_group"])
                grouped.setdefault(key,{})[sig["name"]]=sorted({instance for _,instance in choices[sig["name"]]})
        conflicts=[]
        for (protocol,group),candidates in grouped.items():
            shared=set.intersection(*(set(values) for values in candidates.values()))
            if not shared:
                conflicts.append({"protocol":protocol,"bus_group":group,"signal_controller_options":candidates,
                    "reason":"These signal choices have no common hardware controller instance. Select compatible pins for one controller, or explicitly design a software bus."})
        return {"board_id":board_id,"board_revision":board.get("board_revision"),"assignments":allocations,"unassigned":unassigned,
            "status":"partial" if unassigned else "candidate_gpio_plan",
            "controller_conflicts":conflicts,
            "search_budget_exhausted":budget[0]<0,"sources":board["source_urls"],
            "preserved_resources":sorted(preserve),"board_notes":board.get("notes",[]),
            "still_required":["confirm the physical board/module/revision", "check peripheral timing and firmware configuration", "check electrical loads and external driver circuits", "check supply, boot states and shared board peripherals", "verify analog acquisition and noise requirements"],
            "expansion_options_when_needed":["GPIO expander for slow digital I/O", "PWM controller for supported timing outputs", "ADC for analog inputs", "shift registers for output-only expansion"],
            "note":"This allocator uses the supplied pin profile; it does not route a PCB or verify attached devices. Name a bus_group for each related I2C/UART/SPI set. Unspecified PWM frequencies still require shared-slice review."}


def calculate_design(calculation, parameters):
    if not isinstance(parameters,dict):
        raise ValueError("parameters must be an object")
    p = parameters
    assumptions = []
    sources = []
    if calculation == "led_resistor":
        vmin,vmax = positive(p,"drive_min_v"),positive(p,"drive_max_v")
        fmin,fmax = positive(p,"vf_min_v"),positive(p,"vf_max_v")
        imax = positive(p,"current_max_ma")/1000
        tol = finite(p.get("resistor_tolerance",0.05),"resistor_tolerance",minimum=0)
        if vmin>vmax or fmin>fmax or tol>=1 or vmax<=fmin:
            raise ValueError("Inconsistent LED ranges or resistor tolerance")
        rmin = (vmax-fmin)/imax/(1-tol)
        e24 = [1,1.1,1.2,1.3,1.5,1.6,1.8,2,2.2,2.4,2.7,3,3.3,3.6,3.9,4.3,4.7,5.1,5.6,6.2,6.8,7.5,8.2,9.1]
        decade = 10**math.floor(math.log10(rmin))
        selected = min(v*decade*scale for scale in [1,10] for v in e24 if v*decade*scale >= rmin)
        r = positive(p,"resistor_ohms") if "resistor_ohms" in p else selected
        high = (vmax-fmin)/(r*(1-tol))
        low = max(0,vmin-fmax)/(r*(1+tol))
        power = (vmax-fmin)**2/(r*(1-tol))
        result = {"nominal_resistance_min_ohms":rmin,"e24_ceiling_ohms":selected,"evaluated_resistor_ohms":r,
                  "current_max_ma":high*1000,"current_min_ma":low*1000,"resistor_dissipation_max_w":power,
                  "within_assumed_current_limit":high <= imax*(1+1e-12)}
        assumptions = ["One LED branch with a series resistor; drive bounds include output loading if driven by GPIO.","Choose resistor derating and package for actual temperature; this tool does not assign a rating."]
        sources = ["https://www.vishay.com/docs/83861/appnote59.pdf"]
    elif calculation == "bjt_base_drive":
        ic,beta = positive(p,"collector_current_ma"),positive(p,"forced_beta")
        voh,vbe = positive(p,"voh_min_v"),positive(p,"vbe_sat_max_v")
        available = positive(p,"gpio_source_budget_ma")
        if voh <= vbe:
            raise ValueError("No guaranteed base-drive voltage headroom")
        base = ic/beta
        result = {"required_base_current_ma":base,"base_resistor_max_ohms":(voh-vbe)/(base/1000),
                  "gpio_current_budget_sufficient":base<=available}
        if "base_resistor_ohms" in p:
            r = positive(p,"base_resistor_ohms")
            current = (voh-vbe)/r*1000
            result.update({"guaranteed_assumed_base_current_ma":current,"meets_assumed_forced_beta":current>=base,
                           "worst_case_gpio_current_check":"requires maximum VOH and minimum VBE at the selected resistor tolerance"})
        assumptions = ["Forced beta is a design input checked against the chosen transistor's saturation test conditions, not its small-signal hFE.","GPIO budget must be valid at the assumed VOH; aggregate port/package current and worst-case maximum base current remain to be checked."]
        sources = ["https://www.onsemi.com/download/data-sheet/pdf/2n3904-d.pdf"]
    elif calculation == "mosfet_loss":
        current,rds = positive(p,"on_current_a"),positive(p,"rds_on_hot_ohms")
        duty = finite(p.get("duty",1),"duty",minimum=0)
        if duty>1:
            raise ValueError("duty must be 0 to 1")
        result = {"assumed_rms_current_a":current*math.sqrt(duty),"conduction_loss_w":current*current*rds*duty}
        if any(k in p for k in ("vds_v","rise_ns","fall_ns")):
            voltage,rise,fall,freq = [positive(p,k) for k in ("vds_v","rise_ns","fall_ns","frequency_hz")]
            result["linear_overlap_switching_estimate_w"] = 0.5*voltage*current*(rise+fall)*1e-9*freq
        if "gate_charge_nc" in p:
            charge,freq = positive(p,"gate_charge_nc")*1e-9,positive(p,"frequency_hz")
            result["gate_charge_average_current_a"] = charge*freq
            if "gate_drive_v" in p:
                result["gate_drive_power_w"] = charge*freq*positive(p,"gate_drive_v")
        assumptions = ["Rectangular load current during on time; RDS(on) is selected at actual VGS and elevated temperature.","Overlap switching term is approximate and excludes reverse recovery, Coss, avalanche, parasitics and dead-time losses.","Average gate-charge current does not establish that a GPIO can supply required peak gate current; thermal/SOA checks remain."]
        sources = ["https://www.ti.com/document-viewer/lit/html/SSZTB57","https://www.ti.com/lit/pdf/sluaax9"]
    elif calculation == "voltage_divider":
        voltage,top,bottom = [positive(p,k) for k in ("input_v","top_ohms","bottom_ohms")]
        load = positive(p,"load_ohms") if "load_ohms" in p else None
        effective = bottom if load is None else bottom*load/(bottom+load)
        output = voltage*effective/(top+effective)
        result = {"unloaded_output_v":voltage*bottom/(top+bottom),"loaded_output_v":output,
                  "unloaded_thevenin_ohms":top*bottom/(top+bottom),"top_resistor_power_w":(voltage-output)**2/top,
                  "bottom_resistor_power_w":output**2/bottom}
        assumptions = ["DC resistive load and nominal values. A divider is not a power supply or a bidirectional level shifter.","ADC acquisition, leakage, tolerance, source transients and clamps require their own analysis."]
        sources = ["https://www.ti.com/lit/an/spraap6a/spraap6a.pdf"]
    elif calculation == "linear_regulator_heat":
        vin,vout,current = [positive(p,k) for k in ("input_v","output_v","load_current_a")]
        iq = finite(p.get("quiescent_current_a",0),"quiescent_current_a",minimum=0)
        if vin<vout:
            raise ValueError("A linear regulator cannot boost its input")
        loss = (vin-vout)*current+vin*iq
        result = {"estimated_dissipation_w":loss,"idealized_efficiency":vout*current/(vin*(current+iq))}
        if "theta_ja_c_per_w" in p:
            theta=positive(p,"theta_ja_c_per_w")
            ambient=finite(p.get("ambient_c",25),"ambient_c")
            result["assumed_junction_temperature_c"]=ambient+theta*loss
        assumptions = ["Steady load approximation; dropout, stability and transient capability are separate checks.","ThetaJA is board/airflow dependent; the result is conditional on the supplied thermal model."]
        sources = ["https://www.ti.com/lit/an/slva118a/slva118a.pdf"]
    elif calculation == "inductive_energy":
        inductance,current=positive(p,"inductance_h"),positive(p,"current_a")
        result={"stored_energy_j":0.5*inductance*current*current}
        assumptions=["Stored magnetic energy at the specified current. Clamp voltage, repetitive power, diode pulse limits and release time require separate design."]
        sources=["https://www.ti.com/document-viewer/lit/html/slvaf04"]
    elif calculation == "lever_torque":
        force,arm=positive(p,"force_n"),positive(p,"perpendicular_arm_m")
        torque=force*arm
        result={"static_load_torque_nm":torque}
        if "gear_reduction" in p:
            ratio,eff=positive(p,"gear_reduction"),positive(p,"gear_efficiency")
            if eff>1:
                raise ValueError("Efficiency cannot exceed 1")
            result["idealized_motor_torque_nm"]=torque/(ratio*eff)
        assumptions=["Perpendicular static force. Acceleration, inertia, shock, gravity orientation, duty, friction and required holding torque remain to be specified.","A motor's stall torque is not a continuous operating torque rating."]
        sources=["https://ocw.mit.edu/courses/8-01sc-classical-mechanics-fall-2016/mit8_01scs22_chapter17.pdf", "https://www.pololu.com/product/992/specs"]
    else:
        raise ValueError("Unknown calculation. Use led_resistor, bjt_base_drive, mosfet_loss, voltage_divider, linear_regulator_heat, inductive_energy, or lever_torque.")
    return {"calculation":calculation,"inputs":p,"results":result,"assumptions":assumptions,"source_urls":sources,
            "status":"calculated_from_supplied_assumptions_not_a_complete_design"}
