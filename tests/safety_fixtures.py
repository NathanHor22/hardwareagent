"""Explicit answers for inert fixtures that exercise non-safety build gates."""

REASONS = {
    "high_voltage": "The fixture does not have high-voltage or wall wiring.",
    "heat": "The fixture has no powered heating load.",
    "lithium": "The fixture has no lithium cells.",
    "moving": "These steps stage an unpowered static fixture.",
    "transmitter": "The fixture has no powered transmitter.",
    "near_eye": "The fixture is used on the bench, away from the face.",
    "own_wiring": "No wiring is fabricated in this fixture.",
}


def inert_safety(**answers):
    hazards = {key: {"answer":"no", "because":value} for key, value in REASONS.items()}
    hazards.update(answers)
    return {"hazards": hazards}
