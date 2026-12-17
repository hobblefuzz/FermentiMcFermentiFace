"""Recipe amounts, additions, yeast, dilution, yield and costs.

Ported from Rezept_Vorlage_v5, sheets "Kalkulation" and "Kostenkalkulation".
Templates store shares in percent; a started batch turns them into kg / L with
`amounts()`. Stages are a free list (the spreadsheet had five fixed rows).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .numeric import xround


@dataclass
class Stage:
    name: str
    rice_pct: float          # share of the total rice (koji rice + kakemai)
    koji_pct: float          # share of the total koji rice
    water_pct: float         # share of the total water


@dataclass
class Plan:
    rice_kg: float           # total dry rice, koji rice included
    koji_pct: float = 25.0   # koji rice in % of the total rice
    water_pct: float = 130.0 # total water in % of the total rice (kumimizu-buai)
    stages: list[Stage] = field(default_factory=list)


DEFAULT_STAGES = [
    Stage("Moto", 9, 10, 8),
    Stage("Hatsuzoe", 15, 20, 14),
    Stage("Nakazoe", 30, 30, 28),
    Stage("Tomezoe", 46, 40, 50),
]


def rice_for_vessel(vessel_l: float, share: float = 1 / 3) -> float:
    """Dry rice for a vessel: one third of its volume by default."""
    return vessel_l * share


@dataclass
class StageAmounts:
    name: str
    rice_kg: float
    koji_kg: float
    kakemai_kg: float
    kakemai_pct: float       # share of the total kakemai
    water_l: float
    koji_buai: float | None  # koji rice in % of the stage's rice
    kumimizu: float | None   # water in % of the stage's rice


@dataclass
class PlanAmounts:
    rice_kg: float
    koji_kg: float
    kakemai_kg: float
    water_l: float
    stages: list[StageAmounts]
    problems: list[str]      # e.g. shares that do not add up to 100 %


def amounts(plan: Plan) -> PlanAmounts:
    koji = plan.rice_kg * plan.koji_pct / 100
    kakemai = plan.rice_kg - koji
    water = plan.rice_kg * plan.water_pct / 100
    stages = []
    for s in plan.stages:
        rice_s = s.rice_pct / 100 * plan.rice_kg
        koji_s = s.koji_pct / 100 * koji
        kake_s = rice_s - koji_s
        water_s = s.water_pct / 100 * water
        stages.append(StageAmounts(
            name=s.name, rice_kg=rice_s, koji_kg=koji_s, kakemai_kg=kake_s,
            kakemai_pct=100 * kake_s / kakemai if kakemai else 0.0,
            water_l=water_s,
            koji_buai=100 * koji_s / rice_s if rice_s else None,
            kumimizu=100 * water_s / rice_s if rice_s else None,
        ))
    problems = []
    if plan.stages:
        for label, total in (("rice", sum(s.rice_pct for s in plan.stages)),
                             ("koji", sum(s.koji_pct for s in plan.stages)),
                             ("water", sum(s.water_pct for s in plan.stages))):
            if abs(total - 100) > 0.001:
                problems.append(f"{label} shares add up to {total:g} %, not 100 %")
        for st in stages:
            if st.kakemai_kg < -1e-9:
                problems.append(f"{st.name}: more koji rice than rice")
    return PlanAmounts(plan.rice_kg, koji, kakemai, water, stages, problems)


# --------------------------------------------------------------------------
# Additions (acid, salts, nutrients, ...)
# --------------------------------------------------------------------------

@dataclass
class AdditionSpec:
    name: str
    dose: float              # the target: amount per unit of `basis` (cells for cells_rice)
    basis: str = "water_total"   # water_total | water_stage | rice_total | rice_stage | cells_rice | fixed
    unit: str = "g"
    stage: str = "Moto"      # the stage of water_stage / rice_stage
    cells_per_unit: float = 0.0  # cells_rice: cells per g (dry yeast) or per ml (liquid yeast)


DEFAULT_ADDITIONS = [
    AdditionSpec("Lactic acid 88 %", 1.21 * 0.4),        # 0.484 g per L of total water
    AdditionSpec("Epsom salt MgSO4·7H2O", 0.075),         # g per L of total water
    AdditionSpec("Yeast nutrient", 0.55),
]


def addition_amount(spec: AdditionSpec, pa: PlanAmounts) -> float:
    if spec.basis == "water_total":
        return spec.dose * pa.water_l
    if spec.basis == "rice_total":
        return spec.dose * pa.rice_kg
    if spec.basis in ("water_stage", "rice_stage"):
        for st in pa.stages:
            if st.name == spec.stage:
                return spec.dose * (st.water_l if spec.basis == "water_stage" else st.rice_kg)
        raise ValueError(f"no stage named {spec.stage!r}")
    if spec.basis == "cells_rice":
        if not spec.cells_per_unit or spec.cells_per_unit <= 0:
            raise ValueError(f"cells per {spec.unit} missing")
        return yeast_grams(spec.dose * pa.rice_kg, spec.cells_per_unit)
    if spec.basis == "fixed":
        return spec.dose
    raise ValueError(f"unknown basis {spec.basis!r}")


def lactic_product_g(lactic_88_g: float, free_acid_pct: float = 60.0) -> float:
    """Grams of a lactic acid product with `free_acid_pct` replacing 88 % acid."""
    return xround(lactic_88_g * 0.88 / (free_acid_pct / 100), 2)


# --------------------------------------------------------------------------
# Yeast
# --------------------------------------------------------------------------

# Kyokai's standard pitch: 300 g dry yeast of 1e10 cells/g per t of rice
# (BrewSake.org yeast pitch calculator), in cells per kg of the total rice.
PITCH_STANDARD = 3e9


def yeast_cells(rice_kg: float, factor: float = 4.0, cells_per_g_dry: float = 1e10) -> float:
    """Cells to pitch: 0.3 g dry yeast per kg rice × pitch factor, as cells."""
    return 300 * cells_per_g_dry / 1000 * factor * rice_kg


def yeast_grams(cells: float, cells_per_g: float) -> float:
    """Grams of a yeast (dry or liquid) with the given cell density."""
    return cells / cells_per_g


# --------------------------------------------------------------------------
# Pressing, dilution, yield, costs
# --------------------------------------------------------------------------

def water_for_abv(volume_l: float, abv_now: float, abv_target: float) -> float:
    """Water to add (L) to bring `volume_l` from abv_now down to abv_target."""
    return volume_l * abv_now / abv_target - volume_l


def expected_yield_l(yield_pct: float, water_l: float, koji_kg: float, kakemai_kg: float,
                     koji_factor: float = 1.2, kakemai_factor: float = 1.4) -> float:
    """Expected sake volume before dilution (spreadsheet Kostenkalkulation B22)."""
    return yield_pct / 100 * (water_l + koji_kg * koji_factor + kakemai_kg * kakemai_factor)


@dataclass
class CostLine:
    name: str
    quantity: float          # in the unit the price refers to
    price: float             # per unit
    @property
    def cost(self) -> float:
        return self.quantity * self.price


def cost_summary(lines: list[CostLine], volume_l: float | None = None) -> dict:
    total = sum(l.cost for l in lines)
    return {
        "total": total,
        "lines": [{"name": l.name, "cost": l.cost,
                   "share_pct": 100 * l.cost / total if total else 0.0} for l in lines],
        "per_l": total / volume_l if volume_l else None,
    }
