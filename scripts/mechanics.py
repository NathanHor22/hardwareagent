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
    if section["type"] == "rect":
        w, h = _pos(section["width"], "width"), _pos(section["height"], "height")
        inertia = w * h * h * h / 12
        c = h / 2
        formula_i = "I = b·h³/12"
    elif section["type"] == "tube":
        do, di = _pos(section["outer"], "outer"), section["inner"]
        if di.hi >= do.lo:
            raise ValueError("inner diameter must be smaller than outer")
        do4 = do * do * do * do
        di4 = di * di * di * di
        inertia = Q(math.pi / 64 * (do4.lo - di4.hi), math.pi / 64 * (do4.hi - di4.lo), do4.dim, computed_label(do.label, di.label), ())
        c = do / 2
        formula_i = "I = π(D⁴ − d⁴)/64"
    else:
        raise ValueError("section type must be rect or tube")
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
