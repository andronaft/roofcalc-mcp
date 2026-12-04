"""Control values from the RoofCalc app's own tests (test/roof_test.dart) and the site's shingle bundles calculator,
through the MCP client the way ChatGPT or Claude would call the tools.  Run: python -m unittest discover tests"""
import asyncio
import unittest

from roofcalc_mcp import core as c


def call(tool, args):
    from mcp import Client

    from roofcalc_mcp import server

    async def run():
        async with Client(server.server) as client:
            return await client.call_tool(tool, args)

    r = asyncio.run(run())
    return (not r.is_error, r.structured_content if not r.is_error else r.content[0].text)


GABLE = {"length": 50, "width": 30, "overhang": 1, "pitch_rise_per_12": 6}


class Core(unittest.TestCase):
    def test_factors(self):
        # roof_test.dart "slope and hip/valley factors match the framing tables"
        self.assertEqual(c.factor(0), 1)
        self.assertAlmostEqual(c.factor(4), 1.0541, places=4)
        self.assertAlmostEqual(c.factor(8), 1.2019, places=4)
        self.assertAlmostEqual(c.factor(12), 1.4142, places=4)
        self.assertAlmostEqual(c.hip_factor(6), 1.5, places=9)
        self.assertAlmostEqual(c.hip_factor(12), 1.7321, places=4)

    def test_ice_courses(self):
        # roof_test.dart "rows of 36 in membrane with 3 in laps"
        self.assertEqual([c.ice_courses(x) for x in (0, 36, 36.1, 69, 69.1)], [0, 1, 2, 2, 3])

    def test_hip_and_pyramid(self):
        # roof_test.dart "hip 50×30 ft" and "a square hip roof is a pyramid"
        s = c.Section(shape="hip", length_ft=50, span_ft=30, overhang_ft=1, pitch=6)
        self.assertAlmostEqual(s.area_sqft, 1860.41, delta=0.01)
        self.assertEqual(s.eaves_ft, 168)
        self.assertEqual(s.ridges_ft, 20)
        self.assertAlmostEqual(s.hips_ft, 96, places=9)
        p = c.Section(shape="hip", length_ft=30, span_ft=30, overhang_ft=0, pitch=6)
        self.assertEqual(p.ridges_ft, 0)
        self.assertAlmostEqual(p.hips_ft, 4 * 15 * 1.5, places=9)


class Tools(unittest.TestCase):
    def test_pitch(self):
        # roof_test.dart "degrees, percent and rise/run convert both ways"
        ok, r = call("convert_roof_pitch", {"rise_per_12": 6, "rafter_run": 15})
        self.assertTrue(ok, r)
        self.assertAlmostEqual(r["degrees"], 26.57, delta=0.01)
        self.assertEqual(r["percent_grade"], 50)
        self.assertAlmostEqual(r["slope_factor"], 1.118, delta=0.0001)
        self.assertEqual(r["hip_valley_factor"], 1.5)
        self.assertAlmostEqual(r["rafter_length"], 15 * 1.118034, delta=0.001)
        ok, r = call("convert_roof_pitch", {"degrees": 45})
        self.assertAlmostEqual(r["rise_per_12"], 12, places=6)
        ok, r = call("convert_roof_pitch", {"rise": 3, "run": 6})
        self.assertEqual(r["pitch"], "6/12")
        ok, r = call("convert_roof_pitch", {"rise_per_12": 1.5})
        self.assertFalse(r["shingles_allowed"])
        self.assertIn("utm_source=mcp", r["more"]["google_play"])

    def test_gable_area(self):
        # roof_test.dart "gable 50×30 ft, 1 ft overhang, 6/12"
        ok, r = call("measure_roof_area", {"sections": [GABLE]})
        self.assertTrue(ok, r)
        self.assertEqual(r["plan_area"], 52 * 32)
        self.assertAlmostEqual(r["roof_area"], 1860.41, delta=0.01)
        self.assertAlmostEqual(r["squares"], 18.60, delta=0.01)
        self.assertEqual(r["eaves"], 104)
        self.assertAlmostEqual(r["rakes"], 71.55, delta=0.01)
        self.assertEqual(r["ridges"], 52)

    def test_measured_at_edge_and_metric(self):
        # roof_test.dart "measured at the roof edge: the overhang is not added twice"
        ok, r = call("measure_roof_area", {"sections": [{**GABLE, "length": 52, "width": 32,
                                                         "measured_at_edge": True}]})
        self.assertAlmostEqual(r["roof_area"], 1860.41, delta=0.01)
        ok, m = call("measure_roof_area", {"units": "metric", "sections": [
            {"length": 50 * 0.3048, "width": 30 * 0.3048, "overhang": 0.3048, "pitch_rise_per_12": 6}]})
        self.assertTrue(ok, m)
        self.assertAlmostEqual(m["roof_area"], 1860.41 * 0.09290304, delta=0.01)
        self.assertAlmostEqual(m["squares"], 18.60, delta=0.01)

    def test_site_2000_footprint(self):
        # Site page: a 2,000 sq ft footprint at 6/12 is 2,236 sq ft, 22.4 squares, 74 bundles with 10 % waste.
        ok, r = call("estimate_shingle_materials", {"sections": [
            {"length": 50, "width": 40, "overhang": 0, "pitch_rise_per_12": 6}]})
        self.assertTrue(ok, r)
        self.assertAlmostEqual(r["roof_area_sqft"], 2236, delta=0.5)
        self.assertEqual(r["materials"][0]["quantity"], 74)

    def test_gable_materials(self):
        # roof_test.dart "bundles, starter, cap, drip edge and nails" and "ice & water by code"
        ok, r = call("estimate_shingle_materials", {"sections": [GABLE]})
        self.assertTrue(ok, r)
        q = {m["item"]: m["quantity"] for m in r["materials"]}
        self.assertEqual(q["Shingle bundles"], 62)
        self.assertEqual(r["shingle_pieces"], 62 * 21)
        self.assertEqual(r["nails"], 62 * 21 * 4)
        self.assertEqual(q["Coil roofing nails"], 1)
        self.assertEqual(q["Starter strip"], 2)
        self.assertEqual(q["Hip & ridge cap"], 3)
        self.assertEqual(q["Drip edge"], 18)
        self.assertEqual(q["Ice & water barrier"], 4)
        self.assertEqual(q["Synthetic underlayment"], 2)
        self.assertEqual(r["waste_percent"], 10)
        ok, r = call("estimate_shingle_materials", {"sections": [GABLE], "ice_barrier_courses": 0})
        q = {m["item"]: m["quantity"] for m in r["materials"]}
        self.assertNotIn("Ice & water barrier", q)
        self.assertEqual(q["Synthetic underlayment"], 3)

    def test_low_slope_step_flashing_hip_waste(self):
        # roof_test.dart "low slope doubles the underlayment" and "step flashing: one per course along walls"
        ok, r = call("estimate_shingle_materials", {"sections": [
            {"length": 40, "width": 20, "overhang": 0, "pitch_rise_per_12": 3}], "ice_barrier_courses": 0,
            "wall_flashing_length": 30})
        self.assertTrue(ok, r)
        job = c.Job(sections=[c.Section(length_ft=40, span_ft=20, overhang_ft=0, pitch=3)], ice_courses=0)
        self.assertAlmostEqual(job.underlayment_sqft, 2 * job.area_sqft, places=9)
        self.assertTrue(any("two layers" in w for w in r["warnings"]))
        self.assertIn("64 courses", [m for m in r["materials"] if m["item"] == "Step flashing"][0]["math"])
        ok, r = call("estimate_shingle_materials", {"sections": [{**GABLE, "shape": "hip"}, GABLE]})
        self.assertEqual(r["waste_percent"], 15)  # "the waste preset follows the roof"

    def test_ice_barrier(self):
        # roof_test.dart: 6/12, 12 in overhang, 2×6 wall ≈ 47.5 in up the slope → 2 rows (Fine Homebuilding)
        ok, r = call("size_ice_barrier", {"pitch_rise_per_12": 6, "overhang": 12, "eaves_length": 104})
        self.assertTrue(ok, r)
        self.assertAlmostEqual(r["up_slope_in"], 47.5, delta=0.1)
        self.assertEqual(r["courses"], 2)
        self.assertEqual(r["rolls"], 4)  # 208 ft ÷ 66.7 ft per roll

    def test_tear_off(self):
        # roof_test.dart "tear-off weight and dumpsters": 18.6 sq × 2 layers × 240 lb = 4.47 tons → 2 hauls
        sq = c.Section(length_ft=50, span_ft=30, overhang_ft=1, pitch=6).squares
        ok, r = call("estimate_tear_off_debris", {"squares": sq, "layers": 2})
        self.assertTrue(ok, r)
        self.assertAlmostEqual(r["debris_tons"], 4.465, delta=0.01)
        self.assertEqual(r["dumpsters"], 2)

    def test_limits(self):
        for args in ({"sections": []}, {"sections": [{**GABLE, "length": float("inf")}]},
                     {"sections": [{**GABLE, "length": 1e12}]}, {"sections": [{**GABLE, "pitch_rise_per_12": -1}]},
                     {"sections": [{**GABLE, "name": "x" * 500}]}, {"sections": [GABLE] * 50},
                     {"sections": [{**GABLE, "width": float("nan")}]}):
            ok, _ = call("estimate_shingle_materials", args)
            self.assertFalse(ok, args)
        ok, msg = call("measure_roof_area", {"sections": [{"length": 0, "width": 30}]})
        self.assertFalse(ok)
        self.assertIn("length and width", msg)  # the reason reaches the model, not just "Error executing tool"
        ok, msg = call("convert_roof_pitch", {})
        self.assertFalse(ok)
        self.assertIn("exactly one", msg)
        ok, _ = call("estimate_tear_off_debris", {"squares": 20, "dumpster_capacity": float("inf")})
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
