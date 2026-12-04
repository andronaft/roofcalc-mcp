"""RoofCalc MCP: roofing math as a read-only MCP server (Python MCP SDK 2.x).

    pip install -r requirements.txt && python server.py      # http://127.0.0.1:8000/mcp
    python server.py --stdio                                 # for Claude Desktop, Cursor and other local clients
The Dre Dev MCP host imports this package next to the other apps' servers and mounts build_app() at /roofcalc.

Pure arithmetic on the user's numbers: nothing is stored, nothing is logged with the inputs, nothing is sent anywhere.
"""
import os
import sys
from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from . import core as c
from .links import AppLinks, WEBSITE_URL, app_links

MAX_LEN = 10_000  # ft or m along one side: far above any roof, low enough that every number stays small
MAX_AREA = 1e6  # ft² or m² of a measured (report) roof
MAX_PITCH = 48.0  # rise per 12 (76°): steeper than any shingle roof
MAX_SECTIONS = 20
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


def _ro(title: str) -> ToolAnnotations:
    """READ_ONLY with the tool's title: directories (Claude's) read annotations.title."""
    return READ_ONLY.model_copy(update={"title": title})
CODE_NOTE = ("Code notes follow the model International Residential Code (IRC); cities adopt and amend it, so check "
             "with your inspector.")
Units = Literal["imperial", "metric"]

server = MCPServer(
    name="roofcalc",
    title="RoofCalc: Roofing Squares and Materials",
    version="0.1.0",
    website_url=WEBSITE_URL,
    instructions=(
        "Roofing math from the RoofCalc app: roof pitch conversions (x/12, degrees, percent, slope and hip/valley "
        "factors), the real sloped roof area and squares from a house footprint and pitch, and the shingle "
        "material list (bundles with waste, starter, hip and ridge cap, underlayment, ice and water barrier by IRC "
        "R905.1.2, drip edge, nails, step flashing), plus tear-off debris and dumpsters. Ask the user for the "
        "footprint length and width, the overhang, the pitch and whether the roof is gable or hip when they are "
        "missing; say which defaults you used (10 % waste for a gable, 15 % for a hip, 3 bundles per square). "
        "Quantities are estimates for ordering: the product wrapper, the manufacturer's instructions and the local "
        "building code win."
    ),
)


def _r(x: float, d: int = 2) -> float:
    return round(x, d)


def _len_in(units: str) -> float:
    return c.FT_PER_M if units == "metric" else 1.0


def _area_in(units: str) -> float:
    return c.SQFT_PER_M2 if units == "metric" else 1.0


def _pitch(rise_per_12: float | None, deg: float | None) -> float:
    if rise_per_12 is not None and deg is not None:
        raise ToolError("Give the pitch once: pitch_rise_per_12 or pitch_degrees, not both.")
    if deg is not None:
        return c.from_degrees(deg)
    return 6.0 if rise_per_12 is None else rise_per_12


# ---------------------------------------------------------------- pitch

class PitchResult(BaseModel):
    pitch: str = Field(description="Rise per 12 in of run, e.g. '6/12'")
    rise_per_12: float
    degrees: float
    percent_grade: float
    slope_factor: float = Field(description="Pitch multiplier: sloped area = plan (footprint) area × this")
    hip_valley_factor: float = Field(description="Hip or valley length per unit of common run")
    rafter_length: float | None = Field(None, description="Common rafter length for rafter_run, same unit")
    shingles_allowed: bool = Field(description="Asphalt shingles need 2/12 or steeper (IRC R905.2.2)")
    double_underlayment: bool = Field(description="Shingles from 2/12 up to 4/12 need two layers (IRC R905.2.2)")
    notes: list[str]
    more: AppLinks


@server.tool(title="Convert a roof pitch (x/12, degrees, percent, multiplier)", annotations=_ro("Convert a roof pitch (x/12, degrees, percent, multiplier)"))
def convert_roof_pitch(
    rise_per_12: float | None = Field(None, ge=0, le=MAX_PITCH, allow_inf_nan=False,
                                      description="Pitch as rise in inches per 12 in of run: 6 for a 6/12 roof"),
    degrees: float | None = Field(None, ge=0, le=85, allow_inf_nan=False, description="Angle from level"),
    rise: float | None = Field(None, ge=0, le=MAX_LEN, allow_inf_nan=False,
                               description="A measured rise, with run, in any one unit"),
    run: float | None = Field(None, gt=0, le=MAX_LEN, allow_inf_nan=False,
                              description="The horizontal run the rise was measured over (a level: 12 in)"),
    percent_grade: float | None = Field(None, ge=0, le=400, allow_inf_nan=False, description="Rise ÷ run × 100"),
    rafter_run: float | None = Field(None, gt=0, le=MAX_LEN, allow_inf_nan=False,
                                     description="Horizontal run of one rafter (half the span), any unit, to get "
                                                 "the rafter length"),
) -> PitchResult:
    """Roof pitch converter and pitch multiplier chart in one: from a pitch in x/12 (rise per 12 inches of run),
    an angle in degrees, a measured rise and run, or a percent grade, gives the pitch in all three forms, the slope
    factor (roof pitch multiplier, √(12² + rise²) ÷ 12: 6/12 → 1.118), the hip and valley factor
    (√(2·12² + rise²) ÷ 12: 6/12 → 1.5), an optional rafter length, and the IRC R905.2.2 shingle slope rules
    (2/12 minimum, double underlayment below 4/12) and R905.10.2 metal roof minimums."""
    given = [v is not None for v in (rise_per_12, degrees, percent_grade)] + [rise is not None or run is not None]
    if sum(given) != 1:
        raise ToolError("Give exactly one pitch: rise_per_12, degrees, rise with run, or percent_grade.")
    if rise is not None or run is not None:
        if rise is None or run is None:
            raise ToolError("rise and run go together, in the same unit.")
        p = c.from_rise_run(rise, run)
    elif degrees is not None:
        p = c.from_degrees(degrees)
    elif percent_grade is not None:
        p = percent_grade / 100 * 12
    else:
        p = rise_per_12
    notes = []
    if p < c.MIN_SHINGLE:
        notes.append("Under 2/12: asphalt shingles are not allowed (IRC R905.2.2); use a low-slope membrane or "
                     "metal rated for it.")
    elif p < c.DOUBLE_UNDERLAYMENT_BELOW:
        notes.append("2/12 up to 4/12: shingles need two layers of underlayment (IRC R905.2.2).")
    if p < c.MIN_RIBBED_METAL:
        notes.append("Exposed-fastener (ribbed) metal panels need 3/12 without lap sealant; standing seam goes down "
                     "to 1/4:12 (IRC R905.10.2).")
    if p >= 8:
        notes.append("8/12 and steeper is usually priced as a steep roof (roof jacks, harnesses, slower work).")
    notes.append(CODE_NOTE)
    return PitchResult(
        pitch=f"{_r(p, 2):g}/12",
        rise_per_12=_r(p, 3), degrees=_r(c.degrees(p), 2), percent_grade=_r(c.percent(p), 2),
        slope_factor=_r(c.factor(p), 4), hip_valley_factor=_r(c.hip_factor(p), 4),
        rafter_length=None if rafter_run is None else _r(rafter_run * c.factor(p), 3),
        shingles_allowed=p >= c.MIN_SHINGLE,
        double_underlayment=c.MIN_SHINGLE <= p < c.DOUBLE_UNDERLAYMENT_BELOW,
        notes=notes,
        more=app_links("pitch"),
    )


# ---------------------------------------------------------------- sections

class SectionIn(BaseModel):
    name: str = Field("Main roof", max_length=60)
    shape: Literal["gable", "hip", "custom"] = Field(
        "gable", description="gable or hip from the footprint; custom takes the area and edges from a measurement "
                             "report (EagleView, GAF QuickMeasure, drone)")
    length: float = Field(0, ge=0, le=MAX_LEN, allow_inf_nan=False,
                          description="Footprint along the ridge, wall to wall (ft or m)")
    width: float = Field(0, ge=0, le=MAX_LEN, allow_inf_nan=False,
                         description="Footprint span, eave wall to eave wall (ft or m)")
    overhang: float | None = Field(None, ge=0, le=20, allow_inf_nan=False,
                                   description="Overhang past the walls on every side (ft or m); default 1 ft / 0.3 m")
    measured_at_edge: bool = Field(False, description="Length and width were taken at the drip edge, so the overhang "
                                                      "is already in them")
    pitch_rise_per_12: float | None = Field(None, ge=0, le=MAX_PITCH, allow_inf_nan=False,
                                            description="Pitch as rise per 12: 6 for 6/12 (default 6)")
    pitch_degrees: float | None = Field(None, ge=0, le=76, allow_inf_nan=False, description="Or the pitch in degrees")
    valleys: float = Field(0, ge=0, le=MAX_LEN, allow_inf_nan=False,
                           description="Valleys where this section meets another roof (ft or m)")
    custom_area: float = Field(0, ge=0, le=MAX_AREA, allow_inf_nan=False,
                               description="custom shape: sloped roof area from the report (ft² or m²)")
    custom_eaves: float = Field(0, ge=0, le=MAX_LEN * 10, allow_inf_nan=False)
    custom_rakes: float = Field(0, ge=0, le=MAX_LEN * 10, allow_inf_nan=False)
    custom_ridges: float = Field(0, ge=0, le=MAX_LEN * 10, allow_inf_nan=False)
    custom_hips: float = Field(0, ge=0, le=MAX_LEN * 10, allow_inf_nan=False)


def _section(s: SectionIn, units: str) -> c.Section:
    L, A = _len_in(units), _area_in(units)
    pitch = _pitch(s.pitch_rise_per_12, s.pitch_degrees)
    if s.shape == "custom":
        if s.custom_area <= 0:
            raise ToolError(f"Section '{s.name}': a custom section needs custom_area (the sloped area).")
    elif s.length <= 0 or s.width <= 0:
        raise ToolError(f"Section '{s.name}': give the footprint length and width.")
    overhang_ft = 1.0 if s.overhang is None else s.overhang * L
    return c.Section(
        name=s.name, shape=s.shape, length_ft=s.length * L, span_ft=s.width * L, overhang_ft=overhang_ft,
        measured_at_edge=s.measured_at_edge, pitch=pitch, valleys_ft=s.valleys * L,
        custom_area_sqft=s.custom_area * A, custom_eaves_ft=s.custom_eaves * L, custom_rakes_ft=s.custom_rakes * L,
        custom_ridges_ft=s.custom_ridges * L, custom_hips_ft=s.custom_hips * L,
    )


class SectionOut(BaseModel):
    name: str
    shape: str
    pitch: str
    slope_factor: float
    plan_area: float = Field(description="Horizontal area with the overhangs")
    roof_area: float = Field(description="Real sloped surface")
    squares: float = Field(description="Roofing squares: 100 ft² of roof each")
    eaves: float
    rakes: float
    ridges: float
    hips: float
    valleys: float


class RoofArea(BaseModel):
    length_unit: str
    area_unit: str
    plan_area: float
    roof_area: float
    squares: float
    eaves: float = Field(description="Level bottom edges: drip edge, starter, gutters, ice barrier")
    rakes: float = Field(description="Sloped gable edges")
    ridges: float
    hips: float
    valleys: float
    sections: list[SectionOut]
    method: str
    more: AppLinks


def _section_out(s: c.Section, units: str) -> SectionOut:
    L, A = _len_in(units), _area_in(units)
    return SectionOut(
        name=s.name, shape=s.shape, pitch=f"{_r(s.pitch, 2):g}/12", slope_factor=_r(s.factor, 4),
        plan_area=_r(s.plan_sqft / A), roof_area=_r(s.area_sqft / A), squares=_r(s.squares),
        eaves=_r(s.eaves_ft / L), rakes=_r(s.rakes_ft / L), ridges=_r(s.ridges_ft / L), hips=_r(s.hips_ft / L),
        valleys=_r(s.valleys / L),
    )


AREA_METHOD = ("Sloped area = plan area (footprint plus the overhang on every side) × slope factor √(12² + rise²) ÷ "
               "12, every plane of a section at one pitch. Gable: eaves 2 × length, rakes 4 × half-span × factor, "
               "ridge = length. Hip: eaves all round, ridge = long side − short side, four hips each over half the "
               "short side × hip factor √(2·12² + rise²) ÷ 12. 1 square = 100 ft² of roof.")


@server.tool(title="Roof area and squares from the footprint and pitch", annotations=_ro("Roof area and squares from the footprint and pitch"))
def measure_roof_area(
    sections: list[SectionIn] = Field(min_length=1, max_length=MAX_SECTIONS,
                                      description="Roof sections (main house, garage, porch…), each with its pitch"),
    units: Units = Field("imperial", description="imperial: ft and ft²; metric: m and m²"),
) -> RoofArea:
    """Real sloped roof area and roofing squares from a house footprint and the roof pitch, the way roofers measure
    from the ground: footprint length × width plus the overhangs, times the pitch multiplier (slope factor).
    Gable, hip (including pyramid) and report-measured sections, each at its own pitch, plus the edge lengths a
    material list needs: eaves, rakes, ridges, hips and valleys. A 50 × 30 ft gable with 1 ft overhangs at 6/12 is
    1,860 ft², 18.6 squares."""
    secs = [_section(s, units) for s in sections]
    job = c.Job(sections=secs)
    L, A = _len_in(units), _area_in(units)
    return RoofArea(
        length_unit="m" if units == "metric" else "ft", area_unit="m²" if units == "metric" else "ft²",
        plan_area=_r(job.plan_sqft / A), roof_area=_r(job.area_sqft / A), squares=_r(job.squares),
        eaves=_r(job.eaves_ft / L), rakes=_r(job.rakes_ft / L), ridges=_r(job.ridges_ft / L),
        hips=_r(job.hips_ft / L), valleys=_r(job.valleys_ft / L),
        sections=[_section_out(s, units) for s in secs],
        method=AREA_METHOD,
        more=app_links("area"),
    )


# ---------------------------------------------------------------- materials

class MaterialLine(BaseModel):
    item: str
    quantity: int
    package: str
    math: str = Field(description="What the roof needs ÷ what one package covers, rounded up")


class ShingleMaterials(BaseModel):
    roof_area_sqft: float
    roof_area_m2: float
    squares: float
    waste_percent: float
    squares_with_waste: float
    materials: list[MaterialLine]
    shingle_pieces: int
    nails: int
    ice_barrier_courses: list[str] = Field(description="Rows of 36 in membrane at each section's eaves")
    edges_ft: dict[str, float] = Field(description="eaves, rakes, ridges, hips, valleys in feet")
    warnings: list[str]
    method: str
    more: AppLinks


def _fmt(x: float) -> str:
    if abs(x) < 100:
        return f"{x:.2f}".rstrip("0").rstrip(".")
    return f"{x:,.1f}" if abs(x) < 1000 else f"{x:,.0f}"


@server.tool(title="Shingle bundles and roofing material list", annotations=_ro("Shingle bundles and roofing material list"))
def estimate_shingle_materials(
    sections: list[SectionIn] = Field(min_length=1, max_length=MAX_SECTIONS,
                                      description="Roof sections, as in measure_roof_area"),
    units: Units = Field("imperial", description="Unit of the section lengths and areas: imperial ft, metric m"),
    waste_percent: float | None = Field(None, ge=0, le=50, allow_inf_nan=False,
                                        description="Shingle waste; default 10 % for gables, 15 % with any hip "
                                                    "section (20 % for a cut-up roof)"),
    bundle_coverage_sqft: float = Field(100 / 3, ge=5, le=200, allow_inf_nan=False,
                                        description="ft² per bundle from the wrapper: 33.3 = 3 bundles per square"),
    pieces_per_bundle: float = Field(21, ge=1, le=100, allow_inf_nan=False,
                                     description="21 laminated/architectural (GAF Timberline HDZ), 26 three-tab"),
    nails_per_shingle: float = Field(4, ge=0, le=12, allow_inf_nan=False,
                                     description="4 by IRC R905.2.6, 6 in high-wind areas"),
    starter_ft_per_bundle: float = Field(120, ge=10, le=1000, allow_inf_nan=False,
                                         description="GAF Pro-Start ≈ 120 lin ft"),
    starter_on_rakes: bool = True,
    cap_ft_per_bundle: float = Field(25, ge=5, le=500, allow_inf_nan=False, description="GAF Seal-A-Ridge 25 lin ft"),
    underlayment_roll_sqft: float = Field(1000, ge=50, le=10000, allow_inf_nan=False,
                                          description="Synthetic underlayment roll, 10 squares common"),
    underlayment_lap_percent: float = Field(10, ge=0, le=50, allow_inf_nan=False),
    ice_barrier_courses: int | None = Field(None, ge=0, le=10,
                                            description="Rows of ice and water barrier at the eaves; omit for IRC "
                                                        "R905.1.2 (to 24 in inside the wall), 0 where not required"),
    ice_barrier_in_valleys: bool = True,
    ice_roll_sqft: float = Field(200, ge=20, le=2000, allow_inf_nan=False,
                                 description="36 in × 66.7 ft roll = 200 ft²"),
    drip_edge_piece_ft: float = Field(10, ge=2, le=40, allow_inf_nan=False),
    ridge_vent: bool = False,
    ridge_vent_piece_ft: float = Field(4, ge=1, le=40, allow_inf_nan=False),
    wall_flashing_length: float = Field(0, ge=0, le=MAX_LEN, allow_inf_nan=False,
                                        description="Where the roof meets a wall or chimney (ft or m), for step "
                                                    "flashing"),
) -> ShingleMaterials:
    """How many bundles of shingles, and the rest of the asphalt shingle material list, for a roof measured from
    its footprint and pitch: bundles with waste (3 bundles per square), starter strip on eaves and rakes, hip and
    ridge cap, synthetic underlayment (doubled from 2/12 to 4/12 by IRC R905.2.2), ice and water shield rolls at
    the eaves by IRC R905.1.2 (from the eave to 24 in inside the wall) and in valleys, drip edge pieces lapped 2 in
    (R905.2.8.5), coil nail boxes (4 nails per shingle, R905.2.6), ridge vent and step flashing (one per 5 5/8 in
    course, R905.2.8.3). Each line shows its math. Package sizes default to common GAF products; use the wrapper's."""
    secs = [_section(s, units) for s in sections]
    waste = c.shape_waste(secs) if waste_percent is None else waste_percent / 100
    job = c.Job(
        sections=secs, waste=waste, bundle_sqft=bundle_coverage_sqft, pieces_per_bundle=pieces_per_bundle,
        nails_per_shingle=nails_per_shingle, underlayment_roll_sqft=underlayment_roll_sqft,
        underlayment_lap=underlayment_lap_percent / 100,
        ice_courses=-1 if ice_barrier_courses is None else ice_barrier_courses,
        ice_in_valleys=ice_barrier_in_valleys, ice_roll_sqft=ice_roll_sqft, drip_edge_piece_ft=drip_edge_piece_ft,
        starter_lf_per_bundle=starter_ft_per_bundle, starter_on_rakes=starter_on_rakes,
        cap_lf_per_bundle=cap_ft_per_bundle, ridge_vent=ridge_vent, ridge_vent_piece_ft=ridge_vent_piece_ft,
        wall_ft=wall_flashing_length * _len_in(units),
    )
    if job.area_sqft <= 0:
        raise ToolError("The roof has no area: give each section's footprint or custom_area.")

    def line(q: str, item: str, package: str, need_unit: str, per_unit: str) -> MaterialLine | None:
        need, per = job.packed(q)
        n = c.packs(need, per)
        if n == 0:
            return None
        return MaterialLine(item=item, quantity=n, package=package,
                            math=f"{_fmt(need)} {need_unit} ÷ {_fmt(per)} {per_unit} = {need / per:.2f} → {n}")

    lines = [
        line("bundles", "Shingle bundles", "bundle", f"ft² (roof {_fmt(job.area_sqft)} ft² × {job.waste_factor:.2f})",
             "ft² per bundle"),
        line("starter", "Starter strip", "bundle", "ft of eaves" + (" and rakes" if starter_on_rakes else ""),
             "ft per bundle"),
        line("cap", "Hip & ridge cap", "bundle", "ft of ridges and hips", "ft per bundle"),
        line("underlayment", "Synthetic underlayment", "roll",
             f"ft² (incl. {underlayment_lap_percent:g} % laps" + (", 2 layers below 4/12)" if job.low_slope_sqft else ")"),
             "ft² per roll"),
        line("ice", "Ice & water barrier", "roll (36 in wide)", "ft of eave courses" +
             (" and valleys" if ice_barrier_in_valleys and job.valleys_ft else ""), "ft per roll"),
        line("drip_edge", "Drip edge", "piece", "ft of eaves and rakes", "ft per piece (2 in lap)"),
        line("nail_boxes", "Coil roofing nails", "box", "nails", "nails per box"),
        line("ridge_vent", "Ridge vent", "piece", "ft of ridge", "ft per piece"),
        line("step_flashing_boxes", "Step flashing", "box", f"pieces ({job.step_flashings} courses)",
             "pieces per box"),
    ]
    warnings = []
    if job.too_flat_for_shingles:
        warnings.append("A section is under 2/12: asphalt shingles are not allowed there (IRC R905.2.2). Use a "
                        "low-slope membrane for that part.")
    if job.low_slope_sqft > 0:
        warnings.append("Sections from 2/12 up to 4/12 get two layers of underlayment (IRC R905.2.2); counted.")
    if any(s.shape == "hip" for s in secs) and waste < 0.15:
        warnings.append("Hip roofs usually need about 15 % shingle waste.")
    if ice_barrier_courses is None:
        warnings.append("Ice barrier is counted by IRC R905.1.2 with a 6.5 in wall; it is required only where the "
                        "local code says ice dams are a risk. Set ice_barrier_courses to 0 where it is not.")
    warnings.append(CODE_NOTE)
    edges = {"eaves": job.eaves_ft, "rakes": job.rakes_ft, "ridges": job.ridges_ft, "hips": job.hips_ft,
             "valleys": job.valleys_ft}
    return ShingleMaterials(
        roof_area_sqft=_r(job.area_sqft), roof_area_m2=_r(job.area_sqft / c.SQFT_PER_M2), squares=_r(job.squares),
        waste_percent=_r(waste * 100, 1), squares_with_waste=_r(job.squares * job.waste_factor),
        materials=[l for l in lines if l is not None],
        shingle_pieces=job.shingles, nails=job.nails,
        ice_barrier_courses=[f"{s.name}: {job.courses_for(s)}" for s in secs],
        edges_ft={k: _r(v) for k, v in edges.items()},
        warnings=warnings,
        method=AREA_METHOD + " Every package count is the need ÷ the package, rounded up to whole packages, the "
                             "same way the RoofCalc app counts them.",
        more=app_links("materials"),
    )


# ---------------------------------------------------------------- ice barrier

class IceBarrierResult(BaseModel):
    up_slope_in: float = Field(description="Membrane needed up the slope from the drip edge, inches")
    up_slope_cm: float
    courses: int = Field(description="Rows of 36 in membrane, 3 in head laps")
    membrane_length: float | None = Field(None, description="Linear length of membrane along the eaves × rows")
    length_unit: str
    rolls: int | None
    method: str
    more: AppLinks


@server.tool(title="Ice and water shield rows and rolls (IRC R905.1.2)", annotations=_ro("Ice and water shield rows and rolls (IRC R905.1.2)"))
def size_ice_barrier(
    pitch_rise_per_12: float | None = Field(None, ge=0, le=MAX_PITCH, allow_inf_nan=False,
                                            description="Pitch as rise per 12 (default 6)"),
    pitch_degrees: float | None = Field(None, ge=0, le=76, allow_inf_nan=False),
    overhang: float = Field(12, ge=0, le=120, allow_inf_nan=False,
                            description="Eave overhang past the outside of the wall, in inches (cm when metric)"),
    wall_thickness: float | None = Field(None, ge=0, le=60, allow_inf_nan=False,
                                         description="Outside of siding to inside of stud, inches (cm when "
                                                     "metric); default 6.5 in for a 2×6 wall"),
    eaves_length: float | None = Field(None, gt=0, le=MAX_LEN * 10, allow_inf_nan=False,
                                       description="Total eave length (ft, m when metric), to count rolls"),
    roll_sqft: float = Field(200, ge=20, le=2000, allow_inf_nan=False, description="36 in × 66.7 ft roll = 200 ft²"),
    units: Units = "imperial",
) -> IceBarrierResult:
    """How far up the roof ice and water shield must go and how many rows and rolls it takes, by the IRC R905.1.2
    ice barrier rule: from the eave edge to at least 24 in inside the exterior wall line, measured along the slope:
    (overhang + wall thickness + 24 in) × slope factor, in 36 in wide rows lapped 3 in. Fine Homebuilding's worked
    example (6/12, 12 in overhang, 2×6 wall) needs about 47 in: 2 rows."""
    pitch = _pitch(pitch_rise_per_12, pitch_degrees)
    k = c.IN_PER_CM if units == "metric" else 1.0
    wall = c.DEFAULT_WALL_IN if wall_thickness is None else wall_thickness * k
    up = c.ice_up_slope_in(overhang * k, pitch, wall)
    rows = c.ice_courses(up)
    L = _len_in(units)
    length = rolls = None
    if eaves_length is not None:
        length = eaves_length * rows
        rolls = c.packs(length * L, roll_sqft / (c.ICE_ROLL_WIDTH_IN / 12))
    return IceBarrierResult(
        up_slope_in=_r(up, 1), up_slope_cm=_r(up * 2.54, 1), courses=rows,
        membrane_length=None if length is None else _r(length), length_unit="m" if units == "metric" else "ft",
        rolls=rolls,
        method=f"({_fmt(overhang * k)} in overhang + {wall:g} in wall + 24 in) × slope factor "
               f"{c.factor(pitch):.4f} = {up:.1f} in up the slope; 36 in rows, each after the first lapping 3 in. "
               "Required only where the local code says ice dams are a risk. " + CODE_NOTE,
        more=app_links("ice_barrier"),
    )


# ---------------------------------------------------------------- tear-off

class TearOff(BaseModel):
    squares: float
    layers: int
    debris_lb: float
    debris_kg: float
    debris_tons: float = Field(description="US short tons (2,000 lb)")
    debris_tonnes: float
    dumpsters: int
    dumpster_capacity: str
    method: str
    more: AppLinks


@server.tool(title="Roof tear-off debris weight and dumpsters", annotations=_ro("Roof tear-off debris weight and dumpsters"))
def estimate_tear_off_debris(
    squares: float | None = Field(None, gt=0, le=10000, allow_inf_nan=False,
                                  description="Roof size in squares (100 ft² each)"),
    roof_area: float | None = Field(None, gt=0, le=MAX_AREA, allow_inf_nan=False,
                                    description="Or the roof area in ft² (m² when metric)"),
    layers: int = Field(1, ge=1, le=5, description="Layers of old shingles coming off"),
    shingle_type: Literal["3-tab", "laminate", "premium"] = Field(
        "laminate", description="Debris per square per layer incl. underlayment and nails: 3-tab 200 lb, laminate "
                                "240 lb, premium 300 lb (IKO)"),
    lb_per_square: float | None = Field(None, gt=0, le=2000, allow_inf_nan=False,
                                        description="Your own debris weight per square per layer, instead"),
    dumpster_capacity: float = Field(3, gt=0, le=50, allow_inf_nan=False,
                                     description="Weight one dumpster or haul may carry: US tons (tonnes when "
                                                 "metric)"),
    units: Units = "imperial",
) -> TearOff:
    """Weight of old roofing from a tear-off and how many dumpsters or hauls it fills: squares × layers × debris
    per square (3-tab 200 lb, laminated architectural 240 lb, premium 300 lb per square per layer, underlayment and
    nails included, IKO's roofing dumpster guide) ÷ the dumpster's weight limit. A 18.6-square roof with two layers
    of laminate is about 4.5 tons: two 3-ton dumpsters."""
    if (squares is None) == (roof_area is None):
        raise ToolError("Give the roof size once: squares or roof_area.")
    sq = squares if squares is not None else roof_area * _area_in(units) / 100
    lb = lb_per_square if lb_per_square is not None else c.DEBRIS_LB_PER_SQUARE[shingle_type]
    tons = c.debris_tons(sq, layers, lb)
    cap_tons = dumpster_capacity / c.TONNE_PER_TON if units == "metric" else dumpster_capacity
    return TearOff(
        squares=_r(sq), layers=layers, debris_lb=_r(tons * 2000, 0), debris_kg=_r(tons * 2000 * c.KG_PER_LB, 0),
        debris_tons=_r(tons), debris_tonnes=_r(tons * c.TONNE_PER_TON), dumpsters=c.packs(tons, cap_tons),
        dumpster_capacity=f"{dumpster_capacity:g} {'t' if units == 'metric' else 'tons'}",
        method=f"{_r(sq)} squares × {layers} layer(s) × {lb:g} lb ÷ 2,000 = {tons:.2f} tons; dumpsters rounded up. "
               "Check the hauler's weight limit and local disposal rules.",
        more=app_links("tear_off"),
    )


# Plain-text routes next to /mcp: the OpenAI domain check and a health check for the proxy and uptime monitors.
from starlette.requests import Request
from starlette.responses import PlainTextResponse


@server.custom_route("/.well-known/openai-apps-challenge", methods=["GET"])
async def openai_apps_challenge(request: Request) -> PlainTextResponse:
    token = os.environ.get("OPENAI_APPS_CHALLENGE", "").strip()
    return PlainTextResponse(token, status_code=200 if token else 404)


@server.custom_route("/health", methods=["GET"])
async def health(request: Request) -> PlainTextResponse:
    return PlainTextResponse("ok")


def build_app():
    """PUBLIC_HOST (e.g. mcp.zhukovskyi.space) is the Host the proxy passes; other hosts are refused (DNS rebinding
    protection). Without it only localhost works."""
    from mcp.server.transport_security import TransportSecuritySettings

    port = os.environ.get("PORT", "8000")
    hosts = ["127.0.0.1", f"127.0.0.1:{port}", "localhost", f"localhost:{port}"]
    origins = ["https://chatgpt.com", "https://chat.openai.com", "https://platform.openai.com", "https://claude.ai"]
    origins += [o.strip() for o in os.environ.get("EXTRA_ALLOWED_ORIGINS", "").split(",") if o.strip()]
    public = os.environ.get("PUBLIC_HOST", "").strip()
    if public:
        hosts.append(public)
        origins.append(f"https://{public}")
    security = TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=origins)
    app = server.streamable_http_app(stateless_http=True, json_response=True, transport_security=security,
                                     host=os.environ.get("HOST", "127.0.0.1"),
                                     streamable_http_path=os.environ.get("MCP_PATH", "/mcp"))
    return NoStreamOnGet(app)  # .app is the inner Starlette app; the multi-server host starts its lifespan


class NoStreamOnGet:
    """Stateless JSON server: GET on the MCP path answers 405 at once instead of holding an event stream open."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] == "GET" and scope["path"].rstrip("/").endswith("/mcp"):
            await PlainTextResponse("MCP endpoint: send JSON-RPC with POST.", status_code=405,
                                    headers={"Allow": "POST"})(scope, receive, send)
            return
        await self.app(scope, receive, send)


def main():
    if "--stdio" in sys.argv:
        server.run("stdio")
    else:
        import uvicorn

        uvicorn.run(build_app(), host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")),
                    proxy_headers=True, forwarded_allow_ips="127.0.0.1", access_log=True)
