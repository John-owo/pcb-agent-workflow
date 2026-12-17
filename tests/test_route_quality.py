"""Checks for scripts/route_quality.py on a small synthetic board and on the example board."""

from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "route_quality.py"
EXAMPLE_PCB = ROOT / "examples" / "max-m10s-breakout-revc" / "MAX-M10S-Passive.kicad_pcb"

sys.path.insert(0, str(SCRIPT.parent))
import route_quality  # noqa: E402


def seg(x1, y1, x2, y2, net, w=0.25, layer="F.Cu"):
    return f'(segment (start {x1} {y1}) (end {x2} {y2}) (width {w}) (layer "{layer}") (net "{net}"))'


# 50 x 30 mm board. Pads: A (net SIG) at (10,10) and (30,10); B (net PWR) at (10,20) and (20,20).
BOARD = "\n".join([
    '(kicad_pcb (version 20250114) (generator "test")',
    '(gr_rect (start 0 0) (end 50 30) (layer "Edge.Cuts"))',
    '(footprint "T:Two" (layer "F.Cu") (at 10 10)',
    '  (property "Reference" "U1")',
    '  (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "SIG"))',
    '  (pad "2" smd rect (at 0 10) (size 1 1) (layers "F.Cu") (net "PWR")))',
    '(footprint "T:Two" (layer "F.Cu") (at 30 10 90)',
    '  (property "Reference" "U2")',
    '  (pad "1" smd rect (at 0 0 90) (size 1 1) (layers "F.Cu") (net "SIG")))',
    '(footprint "T:One" (layer "F.Cu") (at 20 20)',
    '  (property "Reference" "U3")',
    '  (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "PWR")))',
    # SIG: a detour 10,10 -> 10,0.3 -> 30,0.3 -> 30,10 (runs along the top edge), clean joins
    seg(10, 10, 10, 0.3, "SIG"), seg(10, 0.3, 30, 0.3, "SIG"), seg(30, 0.3, 30, 10, "SIG"),
    # PWR: 10,20 -> 20,20 in two widths, plus a T-junction stub, an overlap-only join and a dangling end
    seg(10, 20, 15, 20, "PWR", w=0.8), seg(15, 20, 20, 20, "PWR", w=0.4),
    seg(12, 20, 12, 25, "PWR"),            # starts on the centre line of the first segment: T-junction
    seg(17, 20.1, 17, 24, "PWR"),          # starts 0.1 mm off the centre line, inside 0.4 mm copper
    seg(40, 25, 43, 27, "PWR"),            # odd angle, both ends dangling
    ')',
])


class RouteQualityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pcb = Path(self.tmp.name) / "t.kicad_pcb"
        self.pcb.write_text(BOARD, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_measurements(self):
        r = route_quality.analyse(self.pcb)
        nets = {n["net"]: n for n in r["nets"]}
        sig = nets["SIG"]
        self.assertAlmostEqual(sig["length_mm"], 9.7 + 20 + 9.7, places=2)
        self.assertAlmostEqual(sig["mst_mm"], 20.0, places=2)
        self.assertAlmostEqual(sig["detour_ratio"], 1.97, places=2)
        self.assertAlmostEqual(sig["min_edge_gap_mm"], 0.175, places=3)
        self.assertIn("SIG", r["flagged"]["near_edge"])
        self.assertNotIn("SIG", r["flagged"]["detour"])  # 1.97 is below 2.0
        self.assertIn("PWR", r["flagged"]["multi_width"])
        self.assertEqual(nets["PWR"]["odd_angle_segments"], 1)

    def test_endpoint_kinds(self):
        r = route_quality.analyse(self.pcb)
        kinds = r["totals"]["endpoint_kinds"]
        self.assertEqual(kinds.get("t_junction"), 1)
        self.assertEqual(kinds.get("overlap_only"), 1)
        # 17,24 stub end, 12,25 stub end, and both ends of the odd-angle segment
        self.assertEqual(kinds.get("dangling"), 4)
        self.assertNotIn("pad_offcentre", kinds)
        sig_issues = [e for e in r["endpoint_issues"] if e["net"] == "SIG"]
        self.assertEqual(sig_issues, [])

    def test_detour_threshold_and_ignore(self):
        r = route_quality.analyse(self.pcb, detour_thr=1.5)
        self.assertIn("SIG", r["flagged"]["detour"])
        r = route_quality.analyse(self.pcb, detour_thr=1.5, ignore_nets=("SIG",))
        self.assertNotIn("SIG", r["flagged"]["detour"])

    def test_cli_and_read_only(self):
        before = self.pcb.read_bytes()
        out_json = Path(self.tmp.name) / "rq.json"
        out_md = Path(self.tmp.name) / "rq.md"
        done = subprocess.run([sys.executable, str(SCRIPT), str(self.pcb), "--out-json", str(out_json),
                               "--out-md", str(out_md)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.pcb.read_bytes(), before)
        self.assertEqual(json.loads(out_json.read_text(encoding="utf-8"))["board"], "t.kicad_pcb")
        self.assertIn("# Routing quality", out_md.read_text(encoding="utf-8"))

    def test_no_outline_is_an_error(self):
        self.pcb.write_text('(kicad_pcb (version 1) (segment (start 0 0) (end 1 0) (width 0.2) '
                            '(layer "F.Cu") (net "A")))', encoding="utf-8")
        done = subprocess.run([sys.executable, str(SCRIPT), str(self.pcb)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)

    def test_kicad9_numeric_nets_rotated_pad_and_escapes(self):
        # KiCad 6-9 style: tracks carry only the net number; pads carry number and name.
        # U1 at (10,10) rotated 90: local pad (2,0) lands at (10,8). The pad is 2 x 0.6 local,
        # rotated 90 in the file, so it spans 0.6 mm in x and 2 mm in y on the board.
        board = "\n".join([
            '(kicad_pcb (version 20240108) (generator "test")',
            '(net 0 "") (net 1 "/GND") (net 2 "/A\\"Q")',
            '(gr_rect (start 0 0) (end 40 40) (layer "Edge.Cuts"))',
            '(footprint "T:R" (layer "F.Cu") (at 10 10 90)',
            '  (property "Reference" "U1")',
            '  (pad "1" smd rect (at 2 0 90) (size 2 0.6) (layers "F.Cu") (net 2 "/A\\"Q"))',
            '  (pad "2" smd rect (at -2 0 90) (size 2 0.6) (layers "F.Cu") (net 1 "/GND")))',
            '(footprint "T:One" (layer "F.Cu") (at 30 30)',
            '  (property "Reference" "U2")',
            '  (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 1 "/GND")))',
            # ends 0.8 mm off the pad centre along y: inside the rotated pad only
            '(segment (start 10 8.8) (end 10 2) (width 0.2) (layer "F.Cu") (net 2))',
            # /GND from U1.2 (10,12) to U2 (30,30) with a big detour
            '(segment (start 10 12) (end 10 39) (width 0.2) (layer "F.Cu") (net 1))',
            '(segment (start 10 39) (end 30 39) (width 0.2) (layer "F.Cu") (net 1))',
            '(segment (start 30 39) (end 30 30) (width 0.2) (layer "F.Cu") (net 1))',
            ')',
        ])
        self.pcb.write_text(board, encoding="utf-8")
        r = route_quality.analyse(self.pcb)
        nets = {n["net"]: n for n in r["nets"]}
        self.assertEqual(set(nets), {"/GND", '/A"Q'})
        offc = [e for e in r["endpoint_issues"] if e["kind"] == "pad_offcentre"]
        self.assertEqual([(e["net"], e["detail"], e["x"], e["y"]) for e in offc], [('/A"Q', "U1.1", 10.0, 8.8)])
        self.assertEqual(nets["/GND"]["pads"], 2)
        self.assertGreater(nets["/GND"]["detour_ratio"], 2.0)
        self.assertNotIn("/GND", r["flagged"]["detour"])  # default ignore GND also covers /GND
        r = route_quality.analyse(self.pcb, ignore_nets=())
        self.assertIn("/GND", r["flagged"]["detour"])

    def test_example_board_runs(self):
        r = route_quality.analyse(EXAMPLE_PCB)
        self.assertGreater(r["totals"]["segments"], 0)
        self.assertEqual(r["totals"]["nets_routed"], len(r["nets"]))
        self.assertTrue(all(n["length_mm"] > 0 for n in r["nets"]))


if __name__ == "__main__":
    unittest.main()
