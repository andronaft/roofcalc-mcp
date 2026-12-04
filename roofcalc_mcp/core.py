"""Roof math ported from the RoofCalc app (roofcalc-app, lib/feature/roof.dart and lib/feature/tools/*.dart).

All internal numbers are US units, as in the app: feet, square feet, inches, pounds, short tons. Pitch is rise in
inches per 12 in of run. Sources for every constant are in the app's docs/SOURCES.md (geometry, IRC sections,
GAF and other published product data). Pure functions, no I/O.
"""
import math
from dataclasses import dataclass

# Metric conversions, the same factors as the app's Units class (lib/feature/units.dart).
FT_PER_M = 1 / 0.3048
SQFT_PER_M2 = 1 / 0.09290304
IN_PER_CM = 1 / 2.54
KG_PER_LB = 0.45359237
TONNE_PER_TON = 0.90718474  # US short ton → tonne


# ---- Pitch (class Pitch) ----

def factor(rise: float) -> float:
    """Slope factor: sloped length (and area) per unit of horizontal run. 6/12 → 1.118."""
    return math.sqrt(144 + rise * rise) / 12


def hip_factor(rise: float) -> float:
    """Hip/valley factor: length of a hip or valley per foot of common run, both planes at one pitch. 6/12 → 1.5."""
    return math.sqrt(288 + rise * rise) / 12


def degrees(rise: float) -> float:
    return math.degrees(math.atan(rise / 12))


def from_degrees(deg: float) -> float:
    return math.tan(math.radians(min(max(deg, 0), 85))) * 12


def percent(rise: float) -> float:
    return rise / 12 * 100


def from_rise_run(rise: float, run: float) -> float:
    return 0 if run <= 0 else rise / run * 12


CRICKET_OVER_IN = 30.0  # IRC R1003.20
MIN_SHINGLE = 2.0  # IRC R905.2.2: asphalt shingles only on 2/12 or steeper
DOUBLE_UNDERLAYMENT_BELOW = 4.0  # IRC R905.2.2: 2/12 up to 4/12 needs two layers of underlayment
MIN_RIBBED_METAL = 3.0  # IRC R905.10.2, lapped non-soldered seams without lap sealant
MIN_SEAM_METAL = 0.25  # IRC R905.10.2, standing seam


# ---- Ice barrier (class IceBarrier, IRC R905.1.2) ----

ICE_INSIDE_WALL_IN = 24.0
ICE_ROLL_WIDTH_IN = 36.0
ICE_LAP_IN = 3.0
DEFAULT_WALL_IN = 6.5  # 2×6 stud + sheathing + siding


def ice_up_slope_in(overhang_in: float, rise: float, wall_in: float = DEFAULT_WALL_IN) -> float:
    """Membrane needed up the slope from the drip edge, in inches."""
    return (max(0, overhang_in) + max(0, wall_in) + ICE_INSIDE_WALL_IN) * factor(rise)


def ice_courses(up_slope_in: float) -> int:
    """Courses of 36 in rolls that cover up_slope_in, each course after the first lapping 3 in."""
    if up_slope_in <= 0:
        return 0
    if up_slope_in <= ICE_ROLL_WIDTH_IN:
        return 1
    return 1 + math.ceil((up_slope_in - ICE_ROLL_WIDTH_IN) / (ICE_ROLL_WIDTH_IN - ICE_LAP_IN) - 1e-9)


def dround(x: float) -> int:
    """Dart's double.round(): halves away from zero (Python's round() goes to even)."""
    return int(math.floor(x + 0.5)) if x >= 0 else -int(math.floor(-x + 0.5))


def packs(need: float, per_pack: float) -> int:
    """Whole packages, ignoring float noise just past a boundary (3.0000000001 → 3)."""
    return 0 if need <= 0 or per_pack <= 0 else math.ceil(need / per_pack - 1e-9)


# ---- One roof section (class RoofSection) ----

@dataclass
class Section:
    name: str = "Main roof"
    shape: str = "gable"  # gable | hip | custom
    length_ft: float = 0  # footprint along the ridge, wall to wall
    span_ft: float = 0  # eave wall to eave wall
    overhang_ft: float = 1
    measured_at_edge: bool = False
    pitch: float = 6
    valleys_ft: float = 0
    custom_area_sqft: float = 0
    custom_eaves_ft: float = 0
    custom_rakes_ft: float = 0
    custom_ridges_ft: float = 0
    custom_hips_ft: float = 0

    @property
    def factor(self) -> float:
        return factor(self.pitch)

    @property
    def _added(self) -> float:
        return 0 if self.measured_at_edge else 2 * max(0, self.overhang_ft)

    @property
    def plan_length(self) -> float:
        return max(0, self.length_ft) + self._added

    @property
    def plan_span(self) -> float:
        return max(0, self.span_ft) + self._added

    @property
    def _has_footprint(self) -> bool:
        return self.length_ft > 0 and self.span_ft > 0

    @property
    def _edges(self) -> bool:
        return self._has_footprint or self.shape == "custom"

    @property
    def plan_sqft(self) -> float:
        if self.shape == "custom":
            return 0 if self.custom_area_sqft <= 0 else self.custom_area_sqft / self.factor
        return self.plan_length * self.plan_span if self._has_footprint else 0

    @property
    def area_sqft(self) -> float:
        if self.shape == "custom":
            return max(0, self.custom_area_sqft)
        return self.plan_sqft * self.factor

    @property
    def squares(self) -> float:
        return self.area_sqft / 100

    @property
    def eaves_ft(self) -> float:
        if not self._edges:
            return 0
        return {"gable": 2 * self.plan_length, "hip": 2 * (self.plan_length + self.plan_span),
                "custom": max(0, self.custom_eaves_ft)}[self.shape]

    @property
    def rakes_ft(self) -> float:
        if not self._edges:
            return 0
        return {"gable": 4 * (self.plan_span / 2) * self.factor, "hip": 0,
                "custom": max(0, self.custom_rakes_ft)}[self.shape]

    @property
    def ridges_ft(self) -> float:
        if not self._edges:
            return 0
        long, short = max(self.plan_length, self.plan_span), min(self.plan_length, self.plan_span)
        return {"gable": self.plan_length, "hip": long - short, "custom": max(0, self.custom_ridges_ft)}[self.shape]

    @property
    def hips_ft(self) -> float:
        if not self._edges:
            return 0
        short = min(self.plan_length, self.plan_span)
        return {"gable": 0, "hip": 4 * (short / 2) * hip_factor(self.pitch),
                "custom": max(0, self.custom_hips_ft)}[self.shape]

    @property
    def valleys(self) -> float:
        return max(0, self.valleys_ft)

    @property
    def ice_courses(self) -> int:
        """Courses of ice barrier this section's eaves need under IRC R905.1.2."""
        return ice_courses(ice_up_slope_in(self.overhang_ft * 12, self.pitch))


# ---- Waste presets (class Presets, RoofJob.shapeWaste) ----

WASTE_PRESETS = {"simple gable": 0.10, "hip": 0.15, "cut-up": 0.20}
DEBRIS_LB_PER_SQUARE = {"3-tab": 200.0, "laminate": 240.0, "premium": 300.0}  # per layer, IKO dumpster guide


def shape_waste(sections: list[Section]) -> float:
    """15 % as soon as one section is a hip, 10 % for gables (Fine Homebuilding, industry practice)."""
    return 0.15 if any(s.shape == "hip" for s in sections) else 0.10


# ---- Materials for a shingle roof (class RoofJob) ----

SHINGLE_EXPOSURE_IN = 5.625  # GAF Timberline HDZ: one step flashing per course (IRC R905.2.8.3)
DRIP_EDGE_LAP_FT = 2 / 12  # IRC R905.2.8.5


@dataclass
class Job:
    sections: list[Section]
    waste: float = 0.10
    bundle_sqft: float = 100 / 3
    pieces_per_bundle: float = 21
    nails_per_shingle: float = 4
    nails_per_box: float = 7200
    underlayment_roll_sqft: float = 1000
    underlayment_lap: float = 0.10
    ice_courses: int = -1  # -1 = by code, per section
    ice_in_valleys: bool = True
    ice_roll_sqft: float = 200
    drip_edge_piece_ft: float = 10
    starter_lf_per_bundle: float = 120
    starter_on_rakes: bool = True
    cap_lf_per_bundle: float = 25
    ridge_vent: bool = False
    ridge_vent_piece_ft: float = 4
    wall_ft: float = 0
    step_flashing_per_box: float = 100

    def _sum(self, f) -> float:
        return sum(f(s) for s in self.sections)

    @property
    def area_sqft(self):
        return self._sum(lambda s: s.area_sqft)

    @property
    def plan_sqft(self):
        return self._sum(lambda s: s.plan_sqft)

    @property
    def squares(self):
        return self.area_sqft / 100

    @property
    def eaves_ft(self):
        return self._sum(lambda s: s.eaves_ft)

    @property
    def rakes_ft(self):
        return self._sum(lambda s: s.rakes_ft)

    @property
    def ridges_ft(self):
        return self._sum(lambda s: s.ridges_ft)

    @property
    def hips_ft(self):
        return self._sum(lambda s: s.hips_ft)

    @property
    def valleys_ft(self):
        return self._sum(lambda s: s.valleys)

    @property
    def low_slope_sqft(self):
        """Area that needs two layers of underlayment (2/12 up to 4/12, IRC R905.2.2)."""
        return self._sum(lambda s: s.area_sqft if s.pitch < DOUBLE_UNDERLAYMENT_BELOW else 0)

    @property
    def too_flat_for_shingles(self) -> bool:
        return any(s.area_sqft > 0 and s.pitch < MIN_SHINGLE for s in self.sections)

    @property
    def waste_factor(self):
        return 1 + max(0, self.waste)

    # need ÷ per-package for every packaged item (RoofJob.packed)
    def packed(self, q: str) -> tuple[float, float]:
        return {
            "bundles": lambda: (self.area_sqft * self.waste_factor, self.bundle_sqft),
            "starter": lambda: (self.starter_ft, self.starter_lf_per_bundle),
            "cap": lambda: (self.cap_ft, self.cap_lf_per_bundle),
            "underlayment": lambda: (self.underlayment_sqft * (1 + max(0, self.underlayment_lap)),
                                     self.underlayment_roll_sqft),
            "ice": lambda: (self.ice_ft, self.ice_roll_ft),
            "drip_edge": lambda: (self.drip_edge_ft, self.drip_edge_piece_ft - DRIP_EDGE_LAP_FT),
            "nail_boxes": lambda: (float(self.nails), self.nails_per_box),
            "ridge_vent": lambda: (self.ridges_ft if self.ridge_vent else 0, self.ridge_vent_piece_ft),
            "step_flashing_boxes": lambda: (float(self.step_flashings), self.step_flashing_per_box),
        }[q]()

    def count(self, q: str) -> int:
        return packs(*self.packed(q))

    @property
    def bundles(self) -> int:
        return self.count("bundles")

    @property
    def shingles(self) -> int:
        return dround(self.bundles * max(0, self.pieces_per_bundle))

    @property
    def nails(self) -> int:
        return dround(self.shingles * max(0, self.nails_per_shingle))

    @property
    def starter_ft(self):
        return self.eaves_ft + (self.rakes_ft if self.starter_on_rakes else 0)

    @property
    def cap_ft(self):
        """Hip & ridge cap runs over ridges and hips (and over the ridge vent)."""
        return self.ridges_ft + self.hips_ft

    @property
    def drip_edge_ft(self):
        return self.eaves_ft + self.rakes_ft

    def courses_for(self, s: Section) -> int:
        return s.ice_courses if self.ice_courses < 0 else self.ice_courses

    @property
    def ice_eaves_ft(self):
        return self._sum(lambda s: s.eaves_ft * self.courses_for(s))

    @property
    def ice_ft(self):
        return self.ice_eaves_ft + (self.valleys_ft if self.ice_in_valleys else 0)

    @property
    def ice_roll_ft(self):
        return self.ice_roll_sqft / (ICE_ROLL_WIDTH_IN / 12)

    @property
    def ice_sqft(self):
        return min(self.area_sqft, self.ice_ft * ICE_ROLL_WIDTH_IN / 12)

    @property
    def underlayment_sqft(self):
        """Synthetic underlayment over the rest of the deck, plus a second layer on low slopes."""
        return max(0, self.area_sqft - self.ice_sqft) + self.low_slope_sqft

    @property
    def step_flashings(self) -> int:
        return 0 if self.wall_ft <= 0 else math.ceil(self.wall_ft * 12 / SHINGLE_EXPOSURE_IN - 1e-9)


# ---- Tear-off (TearOffScreen, RoofJob.debrisTons) ----

def debris_tons(squares: float, layers: float, lb_per_square: float) -> float:
    return squares * max(0, dround(layers)) * max(0, lb_per_square) / 2000
