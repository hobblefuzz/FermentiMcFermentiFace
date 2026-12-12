"""Rice batches: net weights from tares, weight gain per stage, dry-rice equivalent.

Ported from Rezept_Vorlage_v5, sheet "Reis". Weights are in grams.
"""

from __future__ import annotations

from .numeric import xround

STAGES = ("soaked", "steamed", "dekoji", "dried")

# Expected weight gain over the dry input, in % (spreadsheet "Soll-Abw.").
DEFAULT_TARGETS = {"soaked": 30.0, "steamed": 40.0, "dekoji": 20.0, "dried": 18.0}


def net(gross_g: float, tares_g: list[float]) -> float:
    """Net weight: gross minus every tare used (cloth, bowl, baskets, ...)."""
    return gross_g - sum(tares_g)


def gain_pct(input_g: float, weight_g: float) -> float:
    """Weight gain over the dry input in % (spreadsheet "Abw. [%]")."""
    return xround(weight_g / input_g * 100 - 100, 1)


def stage_report(input_g: float, weights_g: dict[str, float],
                 targets: dict[str, float] | None = None) -> dict[str, dict]:
    """Per stage: net weight, gain % and difference to the target gain."""
    targets = targets or DEFAULT_TARGETS
    out = {}
    for st in STAGES:
        w = weights_g.get(st)
        if w is None:
            continue
        g = gain_pct(input_g, w)
        t = targets.get(st)
        out[st] = {"weight_g": w, "gain_pct": g,
                   "diff_pct": xround(g - t, 1) if t is not None else None}
    return out


def dry_equivalent(amount_g: float, input_g: float, weights_g: dict[str, float]) -> float:
    """Dry rice contained in `amount_g` of the batch in its latest weighed stage.

    Koji is weighed after dekoji or drying; the analysis needs dry rice.
    """
    for st in reversed(STAGES):
        w = weights_g.get(st)
        if w:
            return amount_g * input_g / w
    return amount_g            # never weighed after the input: still dry rice
