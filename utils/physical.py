"""Exact comparison of quantities extracted from a source or manuscript line."""

from dataclasses import dataclass
from decimal import Decimal

ABSENT_VALUE = "Value absent from supplied materials"


# Dimension and decimal exponent relative to m/s, Jy, unity, s or m.
# Test these explicit conversions against Astropy without loading a unit
# parser in the text-only worker. A unit is case sensitive.
SCALES = {
    "cm/s": ("velocity", -2), "m/s": ("velocity", 0), "km/s": ("velocity", 3),
    "Jy": ("flux", 0), "mJy": ("flux", -3), "uJy": ("flux", -6),
    "%": ("fraction", -2), "ppm": ("fraction", -6),
    "s": ("time", 0), "ms": ("time", -3),
    "cm": ("length", -2), "m": ("length", 0), "km": ("length", 3),
}


def scaled(value, unit):
    """Move the decimal point exactly without rounding to a float or a tolerance."""
    if unit in ("K", "mag", "dex", "day"):
        # Compare these symbols only to themselves. Magnitudes and dex are logarithmic.
        return unit, value
    dimension, power = SCALES[unit]
    sign, digits, exponent = value.as_tuple()
    return dimension, Decimal((sign, digits, exponent + power))


@dataclass(frozen=True)
class Observation:
    source: str
    line: int
    original: str
    literal: str
    position: int
    magnitude: Decimal
    negative: bool
    unit: str
    method: str
    limit: str
    uncertainty: Decimal | None
    sample: str = ""
    quantity: str = ""
    convention: str = ""
    status: str = ""

    def error_size(self):
        if self.unit and self.uncertainty is not None:
            return scaled(self.uncertainty, self.unit)
        return self.uncertainty

    def same_uncertainty(self, other):
        # A bound quoted in prose need not repeat the log's estimation error.
        if self.quantity and other.limit and not other.quantity and other.uncertainty is None:
            return True
        # Literal magnitude matches with incomplete units cannot be rescaled.
        if not self.unit or not other.unit:
            return self.uncertainty == other.uncertainty
        return self.error_size() == other.error_size()

    def same_precision(self, other):
        # Only compare written precision in the same units. Conversion can
        # produce integer trailing zeros with ambiguous significance.
        if not self.unit or self.unit != other.unit:
            return True
        return self.magnitude.same_quantum(other.magnitude) and (
            other.uncertainty is None or self.uncertainty.same_quantum(other.uncertainty)
        )


class SourceIndex:
    """Match one complete observation. Never combine signs, methods or errors across rows."""

    def __init__(self, observations):
        self.literal = {}
        self.physical = {}
        self.errors = set()
        for obs in observations:
            self.literal.setdefault(obs.magnitude, []).append(obs)
            if obs.uncertainty is not None:
                self.errors.add(obs.error_size())
            if obs.unit:
                key = scaled(obs.magnitude, obs.unit)
                self.physical.setdefault(key, []).append(obs)

    def conflict(self, draft):
        candidates = self.literal.get(draft.magnitude, [])
        if draft.unit:
            equivalent = self.physical.get(scaled(draft.magnitude, draft.unit))
            if equivalent:
                candidates = equivalent
            elif units := {obs.unit for obs in candidates if obs.unit}:
                return "Unit differs from " + ", ".join(sorted(units))
        if not candidates:
            key = scaled(draft.magnitude, draft.unit) if draft.unit else draft.magnitude
            if key in self.errors:
                if draft.negative:
                    return "Sign differs from the unsigned uncertainty"
                return "Uncertainty used as a standalone measurement"
            return ABSENT_VALUE
        # A tick label, caption or panel point cannot override a fully
        # attributed record in the log for the same measurement.
        records = [obs for obs in candidates if obs.quantity] or [obs for obs in candidates if obs.sample]
        if records and draft.quantity:
            candidates = records
            for field in ("quantity", "sample", "method", "convention", "status"):
                expected = getattr(draft, field)
                if not expected or not any(getattr(obs, field) for obs in candidates):
                    continue
                candidates = [
                    obs for obs in candidates
                    if getattr(obs, field).replace("−", "-").casefold() == expected.replace("−", "-").casefold()
                ]
                if not candidates:
                    return f"{field.capitalize()} differs from supplied measurement records"
        elif draft.method and any(obs.method or obs.sample for obs in candidates):
            candidates = [
                obs for obs in candidates
                if draft.method.casefold() in (obs.method.casefold(), obs.sample.casefold())
            ]
            if not candidates:
                return "Method or sample differs from supplied materials"
        candidates = [obs for obs in candidates if obs.negative == draft.negative]
        if not candidates:
            return "Sign differs from supplied materials"
        candidates = [obs for obs in candidates if obs.limit == draft.limit]
        if not candidates:
            return "Limit differs from supplied materials"
        candidates = [obs for obs in candidates if obs.same_uncertainty(draft)]
        if not candidates:
            return "Uncertainty differs from supplied materials"
        if not any(obs.same_precision(draft) for obs in candidates):
            return "Precision differs from supplied materials"
        return None
