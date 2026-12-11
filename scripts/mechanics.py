"""Statics, beam bending, gyroscopic and bearing checks on worst-case quantities.

Every function takes `sheets.Q` intervals (value range + unit + confidence label)
and returns the result ranges, the formula used and the label, which propagates
from the weakest input. Nothing here invents material or part data: material
strength, stiffness, prop inertia and bearing ratings are inputs that must come
from datasheets (or be passed as ESTIMATED).

SI throughout. g is the standard gravity constant (exact by definition).
"""
from __future__ import annotations

import math

from sheets import Q, computed_label, weakest


# Dimension vectors in the (V, A, s, K, m) basis used by sheets.Q.
# W = V·A = kg·m²/s³, so kg = V·A·s³/m².
_ACC = (0, 0, -2, 0, 1)            # m/s²
_MASS = (1, 1, 3, 0, -2)           # kg
G = Q(9.80665, 9.80665, _ACC, "VERIFIED", ("standard gravity (exact)",))


# Units not in the base parser, expressed in the (V, A, s, K, m) basis.
_UNITS = {
    "N": (1.0, (1, 1, 1, 0, -1)), "N·m": (1.0, (1, 1, 1, 0, 0)), "Pa": (1.0, (1, 1, 1, 0, -3)),
    "MPa": (1e6, (1, 1, 1, 0, -3)), "GPa": (1e9, (1, 1, 1, 0, -3)), "kg": (1.0, _MASS), "g": (1e-3, _MASS),
    "m": (1.0, (0, 0, 0, 0, 1)), "mm": (1e-3, (0, 0, 0, 0, 1)), "mm^4": (1e-12, (0, 0, 0, 0, 4)),
    "rad/s": (1.0, (0, 0, -1, 0, 0)), "rpm": (2 * math.pi / 60, (0, 0, -1, 0, 0)), "deg/s": (math.pi / 180, (0, 0, -1, 0, 0)),
    "kg·m²": (1.0, (1, 1, 3, 0, 0)), "g·mm²": (1e-9, (1, 1, 3, 0, 0)), "N·m·s": (1.0, (1, 1, 2, 0, 0)),
    "": (1.0, (0, 0, 0, 0, 0)), "h": (3600.0, (0, 0, 1, 0, 0)), "rev": (1.0, (0, 0, 0, 0, 0)),
}


def q(lo, hi=None, unit="", label="ESTIMATED", why=""):
    """Build a Q in any unit of _UNITS (falls back to sheets units)."""
    hi = lo if hi is None else hi
    if unit in _UNITS:
        scale, dim = _UNITS[unit]
        if lo > hi:
            raise ValueError(f"{why or unit}: min exceeds max")
        return Q(lo * scale, hi * scale, dim, label, (why,) if why else ())
    return Q.of(lo, hi, unit, label, why)


def _show(x, unit, digits=3):
    scale, dim = _UNITS[unit]
    if dim != x.dim:
        raise ValueError(f"Result is not expressible in {unit}")
    lo, hi = x.lo / scale, x.hi / scale
    fmt = lambda v: ("∞" if v > 0 else "-∞") if math.isinf(v) else f"{v:.{digits}g}"
    text = fmt(lo) if math.isclose(lo, hi, rel_tol=1e-12) else f"{fmt(lo)}–{fmt(hi)}"
    return {"value": text, "unit": unit, "min": lo, "max": hi, "label": x.label}


def from_input(value, default_unit):
    """Accept {'min','max'|'value','unit','label','why'} dicts from tool callers."""
    if isinstance(value, Q):
        return value
    if not isinstance(value, dict):
        raise ValueError(f"Expected a quantity object with unit (default {default_unit})")
    lo = value.get("min", value.get("value"))
    hi = value.get("max", value.get("value"))
    if lo is None or hi is None:
        raise ValueError("quantity needs value or min/max")
    return q(float(lo), float(hi), value.get("unit", default_unit), value.get("label", "ESTIMATED"), value.get("why", ""))


def _pos(x, name):
    if x.lo <= 0:
        raise ValueError(f"{name} must be positive")
    return x


# ---------------------------------------------------------------- statics

def multirotor_statics(mass, motor_positions, max_thrust_per_motor, cg=(0.0, 0.0)):
    """Hover equilibrium of a multirotor.

    mass: total take-off mass (Q kg). motor_positions: [(x, z) m] in the horizontal
    plane (front = -z). max_thrust_per_motor: Q N. cg: (x, z) m of the centre of gravity.
    Solves ΣF = 0 and ΣM = 0 about the CG for the thrust each motor must give in hover
    (minimum-norm solution for redundant layouts), then thrust-to-weight and hover throttle share.
    """
    weight = mass * G
    n = len(motor_positions)
    if n < 3:
        raise ValueError("Need at least 3 motors for planar equilibrium")
    xs = [p[0] - cg[0] for p in motor_positions]
    zs = [p[1] - cg[1] for p in motor_positions]
    # Minimum-norm thrust split t = A^T (A A^T)^-1 [W, 0, 0] with rows [1], [x], [z]
    A = [[1.0] * n, xs, zs]
    AAt = [[sum(A[i][k] * A[j][k] for k in range(n)) for j in range(3)] for i in range(3)]
    inv = _inv3(AAt)
    shares = [sum(A[i][k] * inv[i][0] for i in range(3)) for k in range(n)]  # thrust per unit weight
    if any(s <= 0 for s in shares):
        raise ValueError("CG lies outside the motor footprint: hover equilibrium needs negative thrust")
    per_motor = [weight * s for s in shares]
    worst = max(range(n), key=lambda k: shares[k])
    t_total = max_thrust_per_motor * n
    twr = t_total / weight
    hover_share = per_motor[worst] / max_thrust_per_motor
    roll_moment = sum(per_motor[k].hi * xs[k] for k in range(n))
    pitch_moment = sum(per_motor[k].hi * zs[k] for k in range(n))
    return {
        "weight": _show(weight, "N"),
        "hover_thrust_per_motor": [_show(t, "N") for t in per_motor],
        "most_loaded_motor": worst,
        "thrust_to_weight": _show(twr, ""),
        "hover_throttle_share_of_max_thrust": _show(hover_share, ""),
        "equilibrium": {"sum_forces_N": round(sum(t.hi for t in per_motor) - weight.hi, 9),
                        "sum_moment_about_cg_Nm": [round(roll_moment, 9), round(pitch_moment, 9)]},
        "formulas": ["W = m·g", "ΣF_y = ΣT_i − W = 0", "ΣM_cg = Σ T_i·r_i = 0 (roll and pitch)",
                     "T/W = n·T_max / W", "hover share = T_i / T_max"],
        "verdicts": [{"check": "thrust-to-weight ≥ 2 (controllable hover)", "pass": twr.lo >= 2},
                     {"check": "thrust-to-weight ≥ 4 (agile FPV)", "pass": twr.lo >= 4}],
        "label": computed_label(weight.label, twr.label),
    }


def _inv3(m):
    a, b, c = m[0]; d, e, f = m[1]; g, h, i = m[2]
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(det) < 1e-18:
        raise ValueError("Motor layout is degenerate (collinear)")
    return [[(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det],
            [(f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det],
            [(d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det]]


# ---------------------------------------------------------------- beams

def cantilever(force, length, section, youngs_modulus, strength):
    """Tip-loaded cantilever (e.g. a drone arm under full motor thrust).

    section: {"type": "rect", "width": Q m, "height": Q m} or {"type": "tube", "outer": Q m, "inner": Q m}.
    Returns bending moment M = F·L, second moment I, stress σ = M·c/I, deflection δ = F·L³/(3·E·I),
    and safety factor SF = strength/σ.
    """
    _pos(force, "force"); _pos(length, "length")
    props = section_properties(section)
    inertia, c, formula_i = props["I"], props["c"], props["formula"]
    moment = force * length
    stress = moment * c / inertia
    deflection = force * length * length * length / (youngs_modulus * inertia * 3)
    sf = strength / stress
    return {
        "bending_moment": _show(moment, "N·m"),
        "second_moment_of_area": _show(inertia, "mm^4"),
        "max_bending_stress": _show(stress, "MPa"),
        "tip_deflection": _show(deflection, "mm"),
        "safety_factor": _show(sf, ""),
        "formulas": ["M = F·L", formula_i, "σ = M·c/I", "δ = F·L³/(3·E·I)", "SF = σ_allow/σ"],
        "verdicts": [{"check": "SF ≥ 2 (static, known material)", "pass": sf.lo >= 2},
                     {"check": "SF ≥ 3 (printed / uncertain material)", "pass": sf.lo >= 3}],
        "label": weakest(sf.label, deflection.label),
    }


def snap_flexure(length, thickness, release, youngs_modulus, strength):
    """Screen a rectangular snap arm at its imposed release displacement."""
    _pos(length, "free span")
    _pos(thickness, "beam thickness")
    _pos(release, "release displacement")
    strain = thickness * release * 1.5 / (length * length)
    stress = youngs_modulus * strain
    ratio = strength / stress
    return {"root_strain": _show(strain, ""), "root_bending_stress": _show(stress, "MPa"),
            "strength_to_stress": _show(ratio, ""), "label": weakest(ratio.label, "ESTIMATED"),
            "formulas": ["ε = 3·h·δ/(2·L²)", "σ = E·ε"],
            "verdicts": [{"check": "Estimated root stress below typical tensile strength",
                          "pass": ratio.lo > 1}],
            "teaches": "Use the printed coupon to measure release, return and repeatability."}


# ---------------------------------------------------------------- rotating parts

def gyroscopic_bearing_load(prop_inertia, prop_speed, body_rate, bearing_spacing, thrust):
    """Gyroscopic moment from turning a spinning prop, and the bearing loads it creates.

    L = I·ω (prop angular momentum). Pitching/rolling the craft at Ω forces precession:
    M = L·Ω. Two bearings a distance s apart react it as a radial couple F_r = M/s.
    Thrust is carried axially. Returns L, M, F_r and the axial load.
    """
    _pos(prop_inertia, "prop_inertia"); _pos(bearing_spacing, "bearing_spacing")
    momentum = prop_inertia * prop_speed
    moment = momentum * body_rate
    radial = moment / bearing_spacing
    return {
        "prop_angular_momentum": _show(momentum, "N·m·s"),
        "gyroscopic_moment": _show(moment, "N·m"),
        "bearing_radial_load_each": _show(radial, "N"),
        "bearing_axial_load": _show(thrust, "N"),
        "formulas": ["L = I·ω", "M_gyro = L·Ω (Ω ⟂ ω)", "F_radial = M_gyro / s", "F_axial = T"],
        "label": weakest(moment.label, radial.label, thrust.label),
    }


def bearing_life(radial, axial, dynamic_rating, static_rating, speed, x=0.56, y=1.6):
    """Deep-groove ball bearing: equivalent load P = X·Fr + Y·Fa (conservative X, Y defaults;
    use the bearing maker's table for e = Fa/Fr). Basic rating life L10 = (C/P)³ ×10⁶ revolutions
    (ISO 281 form for ball bearings). Static safety s0 = C0/P0 with P0 = 0.6·Fr + 0.5·Fa."""
    p = radial * x + axial * y
    p0 = radial * 0.6 + axial * 0.5
    ratio = dynamic_rating / p
    life_rev = Q(ratio.lo ** 3 * 1e6, ratio.hi ** 3 * 1e6, (0, 0, 0, 0, 0), ratio.label, ())
    revs_per_second = speed * (1 / (2 * math.pi))
    life_h = life_rev / revs_per_second
    s0 = static_rating / p0
    return {
        "equivalent_dynamic_load": _show(p, "N"),
        "L10_life": _show(life_h, "h"),
        "static_safety_s0": _show(s0, ""),
        "formulas": ["P = X·Fr + Y·Fa", "L10 = (C/P)³·10⁶ rev", "L10h = L10/n", "s0 = C0/(0.6·Fr + 0.5·Fa)"],
        "verdicts": [{"check": "s0 ≥ 1 (no permanent dent under peak load)", "pass": s0.lo >= 1}],
        "label": weakest(life_h.label, s0.label),
    }


def yaw_balance(torques_cw, torques_ccw):
    """Sum of reaction torques. Equal CW and CCW props give ΣM_yaw = 0 (no spin)."""
    total = sum((t.hi for t in torques_ccw), 0.0) - sum((t.hi for t in torques_cw), 0.0)
    return {"net_yaw_torque_Nm": total, "balanced": abs(total) < 1e-9,
            "formula": "ΣM_yaw = ΣQ_ccw − ΣQ_cw = 0"}


# ================================================================ general-purpose checks
# Registry used by any physical project: structures, mechanisms, vehicles, enclosures, wiring.

_UNITS.update({
    "mm²": (1e-6, (0, 0, 0, 0, 2)), "m/s": (1.0, (0, 0, -1, 0, 1)), "rad/s²": (1.0, (0, 0, -2, 0, 0)),
    "s": (1.0, (0, 0, 1, 0, 0)), "J": (1.0, (1, 1, 1, 0, 0)), "Wh": (3600.0, (1, 1, 1, 0, 0)), "W": (1.0, (1, 1, 0, 0, 0)),
    "V": (1.0, (1, 0, 0, 0, 0)), "A": (1.0, (0, 1, 0, 0, 0)), "Ω": (1.0, (1, -1, 0, 0, 0)),
    "Ω·mm²/m": (1e-6, (1, -1, 0, 0, 1)), "N/m": (1.0, (1, 1, 1, 0, -2)), "%": (0.01, (0, 0, 0, 0, 0)),
})

REFERENCE = {
    "copper_resistivity_20C": {"value": 1 / 58, "unit": "Ω·mm²/m", "label": "CALCULATED",
                               "source": "IEC 60028 (international annealed copper standard): 1/58 Ω·mm²/m at 20 °C"},
    "standard_gravity": {"value": 9.80665, "unit": "m/s²", "label": "VERIFIED", "source": "CGPM 1901 (exact by definition)"},
}


def _qpow(x, p):
    if x.lo < 0:
        raise ValueError("power of an interval containing negatives")
    return Q(x.lo ** p, x.hi ** p, tuple(d * p for d in x.dim), x.label, x.why)


def section_properties(section):
    """Second moment I, outer fibre distance c and area A for rect, tube, round or a given I."""
    t = section.get("type")
    if t == "rect":
        b, h = _pos(section["width"], "width"), _pos(section["height"], "height")
        return {"I": b * _qpow(h, 3) / 12, "c": h / 2, "A": b * h, "formula": "I = b·h³/12"}
    if t == "round":
        d = _pos(section["diameter"], "diameter")
        return {"I": _qpow(d, 4) * (math.pi / 64), "c": d / 2, "A": d * d * (math.pi / 4), "formula": "I = π·d⁴/64"}
    if t == "tube":
        do, di = _pos(section["outer"], "outer"), section["inner"]
        if di.hi >= do.lo:
            raise ValueError("inner diameter must be smaller than outer")
        do4, di4 = _qpow(do, 4), _qpow(di, 4)
        inertia = Q(math.pi / 64 * (do4.lo - di4.hi), math.pi / 64 * (do4.hi - di4.lo), do4.dim, computed_label(do.label, di.label), ())
        area = Q(math.pi / 4 * (do.lo ** 2 - di.hi ** 2), math.pi / 4 * (do.hi ** 2 - di.lo ** 2), (0, 0, 0, 0, 2), inertia.label, ())
        return {"I": inertia, "c": do / 2, "A": area, "formula": "I = π(D⁴ − d⁴)/64"}
    if t == "given":
        return {"I": section["I"], "c": section["c"], "A": section.get("A"), "formula": "I from profile datasheet"}
    raise ValueError("section type must be rect, round, tube or given")


def _sf_verdicts(sf, printed=False):
    return [{"check": "SF ≥ 2 (static, known material)", "pass": sf.lo >= 2},
            {"check": "SF ≥ 3 (printed, wood or uncertain material)", "pass": sf.lo >= 3}]


def planar_equilibrium(forces, supports):
    """Rigid body in a plane: solve support reactions from ΣFx = 0, ΣFy = 0, ΣM = 0.

    forces: [{"at": [x, y] m, "dir": [dx, dy], "magnitude": Q N, "name"}]
    supports: [{"at": [x, y] m, "type": "pin" | "roller" | "fixed", "normal": [nx, ny] (roller), "name"}]
    Exactly 3 unknown reactions (statically determinate) are required. Forces are intervals, so every
    combination of their extremes is solved and each reaction is reported as its full range.
    """
    unknowns = []
    for s in supports:
        x, y = s["at"]
        if s["type"] == "pin":
            unknowns += [(s, "Rx", (1.0, 0.0), 0.0), (s, "Ry", (0.0, 1.0), 0.0)]
        elif s["type"] == "roller":
            nx, ny = s["normal"]; n = math.hypot(nx, ny)
            unknowns.append((s, "R", (nx / n, ny / n), 0.0))
        elif s["type"] == "fixed":
            unknowns += [(s, "Rx", (1.0, 0.0), 0.0), (s, "Ry", (0.0, 1.0), 0.0), (s, "M", (0.0, 0.0), 1.0)]
        else:
            raise ValueError("support type must be pin, roller or fixed")
    if len(unknowns) < 3:
        raise ValueError("Too few reactions: the structure is a mechanism and cannot hold the load")
    if len(unknowns) > 3:
        raise ValueError(f"{len(unknowns)} unknown reactions: statically indeterminate. Remove a redundant support, or use deflection compatibility / FEA")
    A = [[0.0] * 3 for _ in range(3)]
    for j, (s, kind, (ux, uy), m) in enumerate(unknowns):
        x, y = s["at"]
        A[0][j], A[1][j], A[2][j] = ux, uy, (x * uy - y * ux) + m
    inv = _inv3(A)
    dirs = []
    for f in forces:
        dx, dy = f["dir"]; n = math.hypot(dx, dy)
        if n == 0:
            raise ValueError("force direction cannot be zero")
        dirs.append((dx / n, dy / n, f["at"][0], f["at"][1], f["magnitude"]))
    if len(forces) > 10:
        raise ValueError("At most 10 interval forces (2^n corner evaluation)")
    results = [[] for _ in unknowns]
    for corner in range(1 << len(dirs)):
        b = [0.0, 0.0, 0.0]
        for k, (ux, uy, x, y, mag) in enumerate(dirs):
            v = mag.hi if corner >> k & 1 else mag.lo
            b[0] -= ux * v; b[1] -= uy * v; b[2] -= (x * uy - y * ux) * v
        sol = [sum(inv[i][k] * b[k] for k in range(3)) for i in range(3)]
        for i, r in enumerate(sol):
            results[i].append(r)
    label = weakest(*(f["magnitude"].label for f in forces)) if forces else "CALCULATED"
    label = computed_label(label)
    out = []
    for (s, kind, _, m), vals in zip(unknowns, results):
        unit = "N·m" if kind == "M" else "N"
        out.append({"support": s.get("name", s["type"]), "reaction": kind, "min": min(vals), "max": max(vals), "unit": unit, "label": label})
    return {"reactions": out, "formulas": ["ΣFx = 0", "ΣFy = 0", "ΣM_O = Σ(x·Fy − y·Fx) = 0"],
            "teaches": "Every load must be balanced by the supports; a negative reaction means that support must pull (bolts in tension, not just resting).",
            "label": label}


def simply_supported_beam(span, section, youngs_modulus, strength, point_load=None, position=None, udl=None):
    """Beam on two supports with a point load at `position` from the left and/or a uniform load (N/m)."""
    props = section_properties(section)
    L = _pos(span, "span")
    moments, deflections, notes = [], [], []
    if point_load is not None:
        a = position if position is not None else L / 2
        b = L - a
        bmin = Q(min(a.lo, b.lo), min(a.hi, b.hi), a.dim, computed_label(a.label, b.label), ())
        moments.append(point_load * a * b / L)
        deflections.append(point_load * bmin * _qpow(L * L - bmin * bmin, 1.5) / (youngs_modulus * props["I"] * L * (9 * math.sqrt(3))))
        notes += ["M_max = P·a·b/L", "δ_max = P·b·(L² − b²)^1.5 / (9√3·E·I·L)"]
    if udl is not None:
        moments.append(udl * L * L / 8)
        deflections.append(udl * _qpow(L, 4) * 5 / (youngs_modulus * props["I"] * 384))
        notes += ["M_max = w·L²/8", "δ_max = 5·w·L⁴/(384·E·I)"]
    if not moments:
        raise ValueError("Give a point_load and/or a udl")
    moment = moments[0] if len(moments) == 1 else moments[0] + moments[1]
    deflection = deflections[0] if len(deflections) == 1 else deflections[0] + deflections[1]
    stress = moment * props["c"] / props["I"]
    sf = strength / stress
    return {"max_moment": _show(moment, "N·m"), "second_moment_of_area": _show(props["I"], "mm^4"),
            "max_stress": _show(stress, "MPa"), "max_deflection": _show(deflection, "mm"),
            "deflection_ratio_L_over_delta": _show(L / deflection, ""), "safety_factor": _show(sf, ""),
            "formulas": notes + [props["formula"], "σ = M·c/I", "SF = σ_allow/σ"],
            "verdicts": _sf_verdicts(sf) + [{"check": "δ ≤ L/250 (shelves, frames)", "pass": (L / deflection).lo >= 250}],
            "teaches": "Moment grows with span; stiffness grows with depth cubed (h³), so a deeper section beats a wider one.",
            "label": weakest(sf.label, deflection.label)}


def euler_buckling(length, section, youngs_modulus, axial_load, end_condition="pinned"):
    """Slender column/strut: P_cr = π²·E·I/(K·L)². K: pinned 1.0, fixed-free 2.0, fixed-pinned 0.7, fixed-fixed 0.5."""
    k = {"pinned": 1.0, "fixed-free": 2.0, "fixed-pinned": 0.7, "fixed-fixed": 0.5}.get(end_condition)
    if k is None:
        raise ValueError("end_condition: pinned, fixed-free, fixed-pinned or fixed-fixed")
    props = section_properties(section)
    kl = _pos(length, "length") * k
    pcr = youngs_modulus * props["I"] * (math.pi ** 2) / (kl * kl)
    sf = pcr / _pos(axial_load, "axial_load")
    return {"critical_load": _show(pcr, "N"), "safety_factor": _show(sf, ""), "effective_length_factor_K": k,
            "formulas": ["P_cr = π²·E·I/(K·L)²", props["formula"], "SF = P_cr/P"],
            "verdicts": [{"check": "SF ≥ 3 against buckling", "pass": sf.lo >= 3}],
            "teaches": "Long thin struts fail by bending sideways long before the material crushes; halving length gives 4× the strength.",
            "label": sf.label}


def shaft_torsion(torque, section, shear_strength):
    """Shear stress in a solid or hollow round shaft: τ = T·r/J, J = π·d⁴/32 (solid)."""
    props = section_properties(section)
    if section["type"] not in ("round", "tube"):
        raise ValueError("torsion needs a round or tube section")
    polar = props["I"] * 2
    tau = _pos(torque, "torque") * props["c"] / polar
    sf = shear_strength / tau
    return {"shear_stress": _show(tau, "MPa"), "safety_factor": _show(sf, ""),
            "formulas": ["J = 2·I (round)", "τ = T·r/J"], "verdicts": [{"check": "SF ≥ 2", "pass": sf.lo >= 2}],
            "teaches": "Torsional strength grows with diameter cubed.", "label": sf.label}


def fastener_joint(count, stress_area, proof_strength, shear_strength, tension=None, shear=None, shear_planes=1):
    """Bolted joint: tension per bolt F/n against proof load A_s·S_p; shear per bolt V/(n·planes) against A·τ_allow.
    stress_area, proof and shear strengths come from the fastener's standard or datasheet (via the accuracy gate)."""
    if type(count) is not int or count < 1:
        raise ValueError("count must be a positive integer")
    out, sfs = {"formulas": []}, []
    if tension is not None:
        per = tension / count
        sf = stress_area * proof_strength / per
        out["tension_per_fastener"] = _show(per, "N"); out["tension_safety_factor"] = _show(sf, "")
        out["formulas"] += ["F_bolt = F/n", "SF = A_s·S_p / F_bolt"]; sfs.append(sf)
    if shear is not None:
        per = shear / (count * shear_planes)
        sf = stress_area * shear_strength / per
        out["shear_per_fastener"] = _show(per, "N"); out["shear_safety_factor"] = _show(sf, "")
        out["formulas"] += ["V_bolt = V/(n·planes)", "SF = A_s·τ_allow / V_bolt"]; sfs.append(sf)
    if not sfs:
        raise ValueError("Give tension and/or shear")
    worst = min(sfs, key=lambda s: s.lo)
    out["verdicts"] = [{"check": "SF ≥ 2 per fastener", "pass": worst.lo >= 2}]
    out["teaches"] = "More bolts share the load; printed or wooden parts usually fail around the bolt before the bolt itself."
    out["label"] = worst.label
    return out


def drive_requirement(force, radius, linear_speed, gear_ratio, efficiency, motor_torque=None):
    """Motor sizing for a wheel, pulley, winch or lead arm: torque at motor = F·r/(i·η), speed = v/r·i, power = F·v/η."""
    if gear_ratio.lo <= 0 or not 0 < efficiency.lo <= efficiency.hi <= 1:
        raise ValueError("gear_ratio > 0 and 0 < efficiency ≤ 1")
    load_torque = force * radius
    motor_t = load_torque / (gear_ratio * efficiency)
    omega = linear_speed / radius * gear_ratio
    power = force * linear_speed / efficiency
    out = {"load_torque": _show(load_torque, "N·m"), "required_motor_torque": _show(motor_t, "N·m"),
           "motor_speed": _show(omega, "rpm"), "mechanical_power": _show(power, "W"),
           "formulas": ["T_load = F·r", "T_motor = T_load/(i·η)", "ω_motor = (v/r)·i", "P = F·v/η"],
           "teaches": "Gearing trades speed for torque; power (F·v) can't be geared away.", "label": weakest(motor_t.label, power.label)}
    if motor_torque is not None:
        sf = motor_torque / motor_t
        out["torque_margin"] = _show(sf, "")
        out["verdicts"] = [{"check": "motor torque ≥ 1.5 × required (startup, friction)", "pass": sf.lo >= 1.5}]
    return out


def rotational_dynamics(inertia, target_speed, spin_up_time):
    """Spin a mass up: α = ω/t, T = I·α, L = I·ω, E = ½·I·ω²."""
    alpha = target_speed / _pos(spin_up_time, "spin_up_time")
    torque = inertia * alpha
    momentum = inertia * target_speed
    energy = inertia * target_speed * target_speed * 0.5
    return {"angular_acceleration": _show(alpha, "rad/s²"), "torque_needed": _show(torque, "N·m"),
            "angular_momentum": _show(momentum, "N·m·s"), "kinetic_energy": _show(energy, "J"),
            "formulas": ["α = ω/t", "T = I·α", "L = I·ω", "E = ½·I·ω²"],
            "teaches": "Stored energy grows with speed squared: a fast spinning part is dangerous if it breaks loose.",
            "label": weakest(torque.label, energy.label)}


def wire_drop(current, length_one_way, cross_section, resistivity, supply_voltage=None):
    """Round-trip conductor resistance R = ρ·2L/A, drop V = I·R, loss P = I²·R."""
    r = resistivity * length_one_way * 2 / _pos(cross_section, "cross_section")
    drop = current * r
    loss = current * current * r
    out = {"resistance": _show(r, "Ω"), "voltage_drop": _show(drop, "V"), "power_loss": _show(loss, "W"),
           "formulas": ["R = ρ·2L/A", "ΔV = I·R", "P = I²·R"],
           "teaches": "Thin or long wires waste voltage; motors and LED strips brown out at the far end.", "label": drop.label}
    if supply_voltage is not None:
        frac = drop / supply_voltage
        out["drop_fraction"] = _show(frac, "")
        out["verdicts"] = [{"check": "drop ≤ 3 % of supply", "pass": frac.hi <= 0.03}]
    return out


def battery_runtime(energy, average_power, usable_fraction):
    """Runtime t = E·usable/P_avg."""
    t = energy * usable_fraction / _pos(average_power, "average_power")
    return {"runtime": _show(t, "h"), "formulas": ["t = E·k_usable / P_avg"],
            "teaches": "Peak power drains faster and sags voltage; size for average, check peaks separately.", "label": t.label}


CHECKS = {
    "planar_equilibrium": {"fn": planar_equilibrium, "inputs": {}, "special": "forces/supports lists (see doc)",
                           "teaches": "statics: ΣF = 0, ΣM = 0, support reactions"},
    "simply_supported_beam": {"fn": simply_supported_beam, "inputs": {"span": "mm", "youngs_modulus": "GPa", "strength": "MPa",
                              "point_load": "N", "position": "mm", "udl": "N/m"}, "section": True,
                              "teaches": "shelves, bridges, frames between two supports"},
    "cantilever": {"fn": cantilever, "inputs": {"force": "N", "length": "mm", "youngs_modulus": "GPa", "strength": "MPa"}, "section": True,
                   "teaches": "arms, brackets, wall mounts, overhangs"},
    "snap_flexure": {"fn": snap_flexure, "inputs": {"length": "mm", "thickness": "mm", "release": "mm",
                     "youngs_modulus": "GPa", "strength": "MPa"}, "teaches": "snap arm strain at an imposed release displacement"},
    "euler_buckling": {"fn": euler_buckling, "inputs": {"length": "mm", "youngs_modulus": "GPa", "axial_load": "N"}, "section": True,
                       "teaches": "legs, struts, columns, push rods"},
    "shaft_torsion": {"fn": shaft_torsion, "inputs": {"torque": "N·m", "shear_strength": "MPa"}, "section": True,
                      "teaches": "shafts, axles, couplers"},
    "fastener_joint": {"fn": fastener_joint, "inputs": {"stress_area": "mm²", "proof_strength": "MPa", "shear_strength": "MPa",
                       "tension": "N", "shear": "N"}, "teaches": "bolted and screwed joints"},
    "drive_requirement": {"fn": drive_requirement, "inputs": {"force": "N", "radius": "mm", "linear_speed": "m/s", "gear_ratio": "",
                          "efficiency": "", "motor_torque": "N·m"}, "teaches": "sizing motors for wheels, winches, belts, arms"},
    "rotational_dynamics": {"fn": rotational_dynamics, "inputs": {"inertia": "kg·m²", "target_speed": "rpm", "spin_up_time": "s"},
                            "teaches": "flywheels, spinners, props: torque, angular momentum, stored energy"},
    "gyroscopic_bearing_load": {"fn": gyroscopic_bearing_load, "inputs": {"prop_inertia": "g·mm²", "prop_speed": "rpm", "body_rate": "deg/s",
                                "bearing_spacing": "mm", "thrust": "N"}, "teaches": "spinning rotors that are turned: gyroscopic moment, bearing load"},
    "bearing_life": {"fn": bearing_life, "inputs": {"radial": "N", "axial": "N", "dynamic_rating": "N", "static_rating": "N", "speed": "rpm"},
                     "teaches": "ball-bearing L10 life and static safety"},
    "wire_drop": {"fn": wire_drop, "inputs": {"current": "A", "length_one_way": "mm", "cross_section": "mm²", "resistivity": "Ω·mm²/m",
                  "supply_voltage": "V"}, "teaches": "voltage drop and heat in wires"},
    "battery_runtime": {"fn": battery_runtime, "inputs": {"energy": "Wh", "average_power": "W", "usable_fraction": ""},
                        "teaches": "how long a battery lasts"},
}


def run_check(name, inputs):
    if name == "multirotor_statics":
        raise ValueError("Use the analyze_multirotor tool for multirotors")
    spec = CHECKS.get(name)
    if not spec:
        raise ValueError(f"Unknown check {name}; available: {sorted(CHECKS)}")
    inputs = dict(inputs or {})
    if name == "planar_equilibrium":
        forces = [dict(f, at=[c / 1000 for c in f["at"]], magnitude=from_input(f["magnitude"], "N")) for f in inputs.get("forces", [])]
        supports = [dict(s, at=[c / 1000 for c in s["at"]]) for s in inputs.get("supports", [])]
        result = planar_equilibrium(forces, supports)
        if "release_direction" in inputs:
            release = inputs["release_direction"]
            if len(release) != 2 or not math.hypot(*release):
                raise ValueError("Give a nonzero planar release direction")
            net = Q.of(0, unit="N")
            for force in forces:
                direction = force["dir"]
                projection = sum(x * y for x, y in zip(direction, release)) / (math.hypot(*direction) * math.hypot(*release))
                net += force["magnitude"] * projection
            preload = from_input(inputs["preload"], "mm")
            result["release_force"] = _show(net, "N")
            result["preload"] = _show(preload, "mm")
            result["verdicts"] = [{"check": "Net force opposes release at the loosest friction bound", "pass": net.hi < 0},
                                  {"check": "Minimum contact preload is positive", "pass": preload.lo > 0}]
            result["formulas"] += ["release force = sum(F · release unit vector), excluding the test fixture reaction"]
        return result
    kwargs = {}
    if spec.get("section"):
        sec = dict(inputs.pop("section", {}))
        for key in ("width", "height", "diameter", "outer", "inner", "c"):
            if key in sec:
                sec[key] = from_input(sec[key], "mm")
        if "I" in sec:
            sec["I"] = from_input(sec["I"], "mm^4")
        kwargs["section"] = sec
    for key, value in inputs.items():
        if key in ("count", "shear_planes", "end_condition"):
            kwargs[key] = value
        elif key in spec["inputs"]:
            kwargs[key] = from_input(value, spec["inputs"][key])
        else:
            raise ValueError(f"{name} has no input {key!r}; inputs: {sorted(spec['inputs'])}")
    return spec["fn"](**kwargs)


def describe_checks():
    return {name: {"teaches": spec["teaches"], "inputs": spec["inputs"], "needs_section": bool(spec.get("section")),
                   "doc": (spec["fn"].__doc__ or "").strip()} for name, spec in CHECKS.items()} | {
        "_conventions": "Quantities are {min,max|value, unit, label}; omit unit to use the default shown. Sections: "
                        "{type: rect, width, height} | {type: round, diameter} | {type: tube, outer, inner} | {type: given, I, c}. "
                        "Material/part properties must come from require_part_sheet sources or be labelled ESTIMATED.",
        "_reference_constants": REFERENCE}


# Project features → the checks that must run. Deterministic, so every project gets the same rigour.
FEATURE_CHECKS = {
    "holds_load": ["planar_equilibrium", "simply_supported_beam", "fastener_joint"],
    "overhang_or_arm": ["cantilever", "fastener_joint"],
    "legs_struts_columns": ["euler_buckling"],
    "rotating_shaft": ["shaft_torsion", "bearing_life"],
    "motor_driven": ["drive_requirement", "wire_drop"],
    "accelerates_mass": ["rotational_dynamics", "drive_requirement"],
    "spinning_rotor_turned": ["gyroscopic_bearing_load", "bearing_life"],
    "flies_multirotor": ["multirotor_statics", "cantilever", "gyroscopic_bearing_load"],
    "battery_powered": ["battery_runtime", "wire_drop"],
    "carries_current": ["wire_drop"],
    "printed_or_wooden_parts": ["cantilever", "fastener_joint"],
}
FEATURE_PARTS = {
    "holds_load": ["material", "fastener", "structural_profile"], "overhang_or_arm": ["material", "fastener"],
    "legs_struts_columns": ["material", "structural_profile"], "rotating_shaft": ["bearing", "material"],
    "motor_driven": ["dc_gearmotor | stepper_motor | servo | bldc_motor", "power_supply | battery"],
    "accelerates_mass": ["dc_gearmotor | stepper_motor | bldc_motor"], "spinning_rotor_turned": ["bearing", "propeller"],
    "flies_multirotor": ["bldc_motor", "propeller", "battery_lipo", "flight_controller"],
    "battery_powered": ["battery_lipo | battery_li_ion", "voltage_regulator"], "carries_current": ["wire_cable", "connector"],
    "printed_or_wooden_parts": ["material"],
}


def plan_checks(features):
    unknown = [f for f in features if f not in FEATURE_CHECKS]
    if unknown:
        raise ValueError(f"Unknown features {unknown}; use {sorted(FEATURE_CHECKS)}")
    checks, parts = [], []
    for f in features:
        for c in FEATURE_CHECKS[f]:
            if c not in checks:
                checks.append(c)
        for p in FEATURE_PARTS.get(f, []):
            if p not in parts:
                parts.append(p)
    tool = lambda c: "analyze_multirotor" if c == "multirotor_statics" else f"physics_check('{c}', …)"
    return {"checks": [{"check": c, "run_with": tool(c), "teaches": CHECKS[c]["teaches"] if c in CHECKS else "hover equilibrium"} for c in checks],
            "gate_parts_first": parts,
            "always": ["require_part_sheet for every part before using its numbers",
                       "show results on the 3D guide as force arrows and check chips"],
            "available_features": sorted(FEATURE_CHECKS)}
