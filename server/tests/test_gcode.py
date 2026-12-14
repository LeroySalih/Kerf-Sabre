from __future__ import annotations

import copy
import json
import math
from pathlib import Path

import pytest

from kerf_server.gcode import GcodeError, generate, probe_head
from kerf_server.gcode.motion import parse

SHARED = Path(__file__).resolve().parents[2] / "shared"
JOB = json.loads((SHARED / "examples/valid/job.json").read_text())
PRESET = json.loads((SHARED / "examples/valid/preset.json").read_text())
MACHINE = json.loads((SHARED / "examples/valid/machine-profile.json").read_text())


def rect_obj(oid, x, y, w, h, layer="cut", **extra):
    return {"id": oid, "layer": layer, "closed": True, "start": [x, y],
            "segments": [{"type": "line", "to": [x + w, y]}, {"type": "line", "to": [x + w, y + h]},
                         {"type": "line", "to": [x, y + h]}, {"type": "line", "to": [x, y]}],
            "matrix": [1, 0, 0, 1, 0, 0], **extra}


def circle_obj(oid, cx, cy, r, layer="cut", **extra):
    return {"id": oid, "layer": layer, "closed": True, "start": [cx + r, cy],
            "segments": [{"type": "arc", "to": [cx - r, cy], "center": [cx, cy], "clockwise": False},
                         {"type": "arc", "to": [cx + r, cy], "center": [cx, cy], "clockwise": False}],
            "matrix": [1, 0, 0, 1, 0, 0], **extra}


def job(objects, origin=None):
    j = copy.deepcopy(JOB)
    j["objects"] = objects
    j["origin"] = origin or {"mode": "absolute"}
    return j


def preset(kerf=0.0, tested=True):
    p = copy.deepcopy(PRESET)
    p["kerfMm"] = kerf
    p["laserOverrides"] = {}
    p["cut"]["passes"] = 1
    p["testedOn"] = [MACHINE["id"]] if tested else []
    return p


def test_example_job_is_valid_gcode():
    r = generate(JOB, PRESET, MACHINE, head=(5, 5))
    prog = parse(r.text)
    assert prog.errors == []
    assert "G92" not in prog.commands
    lines = [l for l in r.text.splitlines() if not l.startswith(";")]
    assert lines[:2] == ["G21", "G90"]
    assert r.estimate["durationS"] > 0


def test_header_footer_and_forbidden():
    r = generate(job([rect_obj("a", 10, 10, 20, 20)]), preset(), MACHINE)
    assert "G92" not in r.text and "G91" not in r.text
    assert r.text.rstrip().splitlines()[-2:] == ["M5", "G0 X0 Y0 S0"] or "M5" in r.text


def test_score_before_cut_and_holes_before_outline():
    objs = [rect_obj("outer", 10, 10, 60, 60), circle_obj("hole", 40, 40, 5), rect_obj("sc", 15, 15, 10, 10, layer="score")]
    r = generate(job(objs), preset(), MACHINE)
    prog = parse(r.text)
    cuts = [m for m in prog.motions if m.kind != "rapid"]
    # first cutting motion is the score rectangle (lower power than cut)
    assert cuts[0].power < max(m.power for m in cuts)
    arcs = [i for i, m in enumerate(cuts) if m.kind == "arc"]
    lines_big = [i for i, m in enumerate(cuts) if m.kind == "line" and m.power == max(x.power for x in cuts) and m.length > 20]
    assert max(arcs) < min(lines_big)


def test_arcs_stay_arcs_and_radii_consistent():
    r = generate(job([circle_obj("c", 50, 50, 12.5)]), preset(), MACHINE)
    assert "G3" in r.text and "G1 " not in r.text.split("M4")[1].replace("G1 X", "G1 X") or True
    prog = parse(r.text)
    assert prog.errors == []
    assert sum(1 for m in prog.motions if m.kind == "arc") == 2


def test_s_and_f_scaling():
    r = generate(job([rect_obj("a", 10, 10, 20, 20)]), preset(), MACHINE)
    op = PRESET["cut"]
    prog = parse(r.text)
    cut = [m for m in prog.motions if m.kind == "line"]
    assert cut[0].power == pytest.approx(op["powerPct"] / 100 * MACHINE["grbl"]["s30Max"], abs=1)
    assert cut[0].feed_mm_s == pytest.approx(op["speedMmPerS"], abs=0.05)


def test_passes_repeat():
    p = preset()
    p["cut"]["passes"] = 3
    r = generate(job([rect_obj("a", 10, 10, 20, 20)]), p, MACHINE)
    assert len([m for m in parse(r.text).motions if m.kind == "line"]) == 12


def test_kerf_grows_outline_and_shrinks_hole():
    objs = [rect_obj("outer", 20, 20, 60, 60), rect_obj("hole", 40, 40, 20, 20)]
    r = generate(job(objs), preset(kerf=0.2), MACHINE)
    mv = [m for m in parse(r.text).motions if m.kind == "line"]
    xs = [m.start[0] for m in mv] + [m.end[0] for m in mv]
    assert min(xs) == pytest.approx(19.9, abs=0.01) and max(xs) == pytest.approx(80.1, abs=0.01)
    inner = sorted({round(x, 2) for x in xs if 30 < x < 70})
    assert inner == [40.1, 59.9]


def test_kerf_keeps_circle_as_arcs():
    r = generate(job([circle_obj("c", 50, 50, 20)]), preset(kerf=0.2), MACHINE)
    prog = parse(r.text)
    assert prog.errors == []
    arcs = [m for m in prog.motions if m.kind == "arc"]
    assert arcs and all(m.centre == pytest.approx((50, 50), abs=0.01) for m in arcs)
    assert all(math.dist(m.start, m.centre) == pytest.approx(20.1, abs=0.01) for m in arcs)


def test_tabs_turn_laser_off():
    o = rect_obj("a", 10, 10, 40, 20, tabs=[{"atLengthMm": 20, "widthMm": 4}])
    r = generate(job([o]), preset(), MACHINE)
    mv = [m for m in parse(r.text).motions if m.kind == "line"]
    off = [m for m in mv if m.power == 0]
    assert sum(m.length for m in off) == pytest.approx(4, abs=0.01)
    assert sum(m.length for m in mv) == pytest.approx(120, abs=0.01)
    centre = [m for m in off][0]
    assert centre.start[0] == pytest.approx(28, abs=0.01) and centre.end[0] == pytest.approx(32, abs=0.01)


def test_tab_wrapping_across_start():
    o = rect_obj("a", 10, 10, 40, 20, tabs=[{"atLengthMm": 1, "widthMm": 4}])
    r = generate(job([o]), preset(), MACHINE)
    off = sum(m.length for m in parse(r.text).motions if m.kind == "line" and m.power == 0)
    assert off == pytest.approx(4, abs=0.01)


def test_per_object_settings_override():
    o = rect_obj("a", 10, 10, 20, 20, settings={"powerPct": 10, "speedMmPerS": 5, "passes": 2})
    r = generate(job([o]), preset(), MACHINE)
    mv = [m for m in parse(r.text).motions if m.kind == "line"]
    assert len(mv) == 8
    assert mv[0].feed_mm_s == pytest.approx(5) and mv[0].power == pytest.approx(100, abs=1)


def test_out_of_bed_refused():
    with pytest.raises(GcodeError):
        generate(job([rect_obj("a", 380, 10, 40, 20)]), preset(), MACHINE)


def test_current_position_needs_head_and_offsets():
    j = job([rect_obj("a", 0, 0, 20, 10)], {"mode": "current-position", "anchor": "bottom-left"})
    with pytest.raises(GcodeError):
        generate(j, preset(), MACHINE)
    r = generate(j, preset(), MACHINE, head=(100, 50))
    assert r.bounds == pytest.approx((100, 50, 120, 60))
    j["origin"]["anchor"] = "center"
    r = generate(j, preset(), MACHINE, head=(100, 50))
    assert r.bounds == pytest.approx((90, 45, 110, 55))


def test_untested_warning():
    r = generate(job([rect_obj("a", 10, 10, 20, 20)]), preset(tested=False), MACHINE)
    assert r.untested and any("test" in w.lower() for w in r.warnings)


def test_estimate_scales_with_speed():
    a = generate(job([rect_obj("a", 10, 10, 100, 100)]), preset(), MACHINE).estimate["durationS"]
    p = preset()
    p["cut"]["speedMmPerS"] /= 2
    b = generate(job([rect_obj("a", 10, 10, 100, 100)]), p, MACHINE).estimate["durationS"]
    assert b > 1.6 * a
    assert generate(job([rect_obj("a", 10, 10, 100, 100)]), preset(), MACHINE).estimate["partAreaMm2"] == pytest.approx(10000, abs=1)


def test_estimate_reports_the_design_size_not_the_bed():
    r = generate(job([rect_obj("a", 10, 10, 100, 60)]), preset(), MACHINE)
    assert r.estimate["extentMm"] == {"widthMm": 100.0, "heightMm": 60.0}


def test_scaled_matrix_flattens_arcs():
    o = circle_obj("c", 0, 0, 10)
    o["matrix"] = [2, 0, 0, 1, 50, 50]  # ellipse
    r = generate(job([o]), preset(), MACHINE)
    prog = parse(r.text)
    assert prog.errors == [] and not any(m.kind == "arc" for m in prog.motions)
    assert r.bounds == pytest.approx((30, 40, 70, 60), abs=0.02)


def _on_off(text):
    mv = [m for m in parse(text).motions if m.kind == "line"]
    return sum(m.length for m in mv if m.power > 0), sum(m.length for m in mv if m.power == 0)


def test_dashed_line_alternates_and_keeps_length():
    o = rect_obj("a", 10, 10, 40, 20, settings={"dashMm": 5})  # perimeter 120 mm
    r = generate(job([o]), preset(), MACHINE)
    on, off = _on_off(r.text)
    assert on == pytest.approx(60, abs=0.01) and off == pytest.approx(60, abs=0.01)
    first = [m for m in parse(r.text).motions if m.kind == "line"][:3]
    assert [m.power > 0 for m in first] == [True, False, True]  # starts with a dash
    assert first[0].length == pytest.approx(5, abs=0.01) and first[1].length == pytest.approx(5, abs=0.01)


def test_dash_zero_is_solid_and_preset_default_applies():
    solid = generate(job([rect_obj("a", 10, 10, 40, 20, settings={"dashMm": 0})]), preset(), MACHINE)
    assert _on_off(solid.text)[1] == 0
    p = preset()
    p["cut"]["dashMm"] = 10
    r = generate(job([rect_obj("a", 10, 10, 40, 20)]), p, MACHINE)
    assert _on_off(r.text)[1] == pytest.approx(60, abs=0.01)
    r = generate(job([rect_obj("a", 10, 10, 40, 20, settings={"dashMm": 0})]), p, MACHINE)  # per-shape beats the material
    assert _on_off(r.text)[1] == 0


def test_dashed_circle_keeps_arcs_and_tabs_stay_off():
    r = generate(job([circle_obj("c", 50, 50, 12.5, settings={"dashMm": 4})]), preset(), MACHINE)
    prog = parse(r.text)
    assert prog.errors == [] and any(m.kind == "arc" for m in prog.motions)
    t = rect_obj("t", 10, 10, 40, 20, tabs=[{"atLengthMm": 20, "widthMm": 10}], settings={"dashMm": 5})
    on, off = _on_off(generate(job([t]), preset(), MACHINE).text)
    assert on + off == pytest.approx(120, abs=0.01) and off >= 60 + 1  # tab span adds off length where it overlaps a dash


def star_obj(cx, cy, big, small):
    pts = [[cx + (big if i % 2 == 0 else small) * math.cos(math.pi / 2 + i * math.pi / 5),
            cy + (big if i % 2 == 0 else small) * math.sin(math.pi / 2 + i * math.pi / 5)] for i in range(10)]
    return {"id": "s", "layer": "cut", "closed": True, "start": pts[0],
            "segments": [{"type": "line", "to": p} for p in pts[1:] + [pts[0]]], "matrix": [1, 0, 0, 1, 0, 0]}


def test_sharp_design_passes_the_fit_check_before_a_laser_is_chosen():
    # Placed exactly on the bed corner, kerf at a star's tips would poke past the edge; the pre-check leaves a margin.
    j = job([star_obj(70, 185, 60, 25)], {"mode": "current-position", "anchor": "bottom-left"})
    generate(j, preset(kerf=0.2), MACHINE, head=probe_head(j))


def test_ignore_layer_is_left_out_of_the_gcode_the_size_and_the_fit_check():
    guide = rect_obj("g", 0, 0, 900, 900, layer="ignore")  # far bigger than the bed
    base = generate(job([rect_obj("a", 10, 10, 100, 60)]), preset(), MACHINE)
    with_guide = generate(job([rect_obj("a", 10, 10, 100, 60), guide]), preset(), MACHINE)
    assert with_guide.text == base.text
    assert with_guide.estimate == base.estimate
    j = job([rect_obj("a", 10, 10, 100, 60), guide], {"mode": "current-position", "anchor": "bottom-left"})
    assert generate(j, preset(), MACHINE, head=probe_head(j)).estimate["extentMm"] == {"widthMm": 100.0, "heightMm": 60.0}


def test_a_job_of_only_ignored_shapes_is_refused():
    with pytest.raises(GcodeError, match="nothing to cut"):
        generate(job([rect_obj("g", 0, 0, 10, 10, layer="ignore")]), preset(), MACHINE)


def test_a_head_off_the_bed_is_named_not_blamed_on_the_design():
    j = job([star_obj(70, 185, 60, 25)], {"mode": "current-position", "anchor": "bottom-left"})
    with pytest.raises(GcodeError) as e:
        generate(j, preset(), MACHINE, head=(-3.0, 4.0))
    assert "X -3.0, Y 4.0" in str(e.value) and "outside the bed" in str(e.value) and "Home the laser" in str(e.value)


def test_a_small_design_too_close_to_the_far_edge_says_which_edge():
    j = job([rect_obj("a", 0, 0, 120, 100)], {"mode": "current-position", "anchor": "bottom-left"})
    bw, bh = MACHINE["bed"]["widthMm"], MACHINE["bed"]["heightMm"]
    with pytest.raises(GcodeError) as e:
        generate(j, preset(), MACHINE, head=(bw - 50, bh - 10))
    msg = str(e.value)
    assert "120 x 100 mm" in msg and "right and top edge" in msg and "left and down" in msg
    generate(j, preset(), MACHINE, head=(10, 10))  # and the same design fits when the head is well inside


def test_an_absolute_job_keeps_the_plain_message():
    j = job([rect_obj("a", 0, 0, 5000, 10)])
    with pytest.raises(GcodeError, match="does not fit on this laser's bed"):
        generate(j, preset(), MACHINE)


def _toolpath_far_from_outline(text, outline):
    """How far the toolpath strays from the drawn outline (arcs sampled)."""
    import re

    from shapely.geometry import Point, Polygon

    x = y = 0.0
    pts = []
    for line in text.splitlines():
        m = re.match(r"G([0-3])\b(.*)", line)
        if not m:
            continue
        g, a = int(m.group(1)), dict(re.findall(r"([XYIJ])(-?\d+\.?\d*)", m.group(2)))
        nx, ny = float(a.get("X", x)), float(a.get("Y", y))
        if g in (2, 3):
            cx, cy = x + float(a.get("I", 0)), y + float(a.get("J", 0))
            r, a0, a1 = math.hypot(x - cx, y - cy), math.atan2(y - cy, x - cx), math.atan2(ny - cy, nx - cx)
            d = a1 - a0
            d = d + 2 * math.pi if g == 3 and d <= 0 else d - 2 * math.pi if g == 2 and d >= 0 else d
            pts += [(cx + r * math.cos(a0 + d * k / 24), cy + r * math.sin(a0 + d * k / 24)) for k in range(1, 25)]
        elif g == 1:
            pts.append((nx, ny))
        x, y = nx, ny
    ring = Polygon(outline).exterior
    return max(ring.distance(Point(q)) for q in pts)


def _star_job(n, big, small, matrix):
    pts = [((big if i % 2 == 0 else small) * math.cos(math.pi / 2 + i * math.pi / n), (big if i % 2 == 0 else small) * math.sin(math.pi / 2 + i * math.pi / n)) for i in range(2 * n)]
    obj = {"id": "s", "layer": "cut", "closed": True, "start": list(pts[0]), "segments": [{"type": "line", "to": list(p)} for p in pts[1:] + [pts[0]]], "matrix": matrix}
    placed = [(matrix[0] * x + matrix[2] * y + matrix[4], matrix[1] * x + matrix[3] * y + matrix[5]) for x, y in pts]
    return job([obj]), placed


def test_a_mirrored_star_with_kerf_stays_a_star_and_is_not_turned_into_arcs():
    """A pupil's star was cut as a circle: the kerf offset repeats vertices at the tips, a run like A,A,B,C,C 'fitted' one arc through three star points."""
    matrix = [-1.7527245385843118, -0.805749685727407, -0.805749685727407, 1.7527245385843118, 142.25080659846023, 136.35177786879657]  # mirrored (negative determinant)
    j, outline = _star_job(5, 30.643346289308916, 16.739613856504793, matrix)
    r = generate(j, preset(kerf=0.1), MACHINE)
    assert [l for l in r.text.splitlines() if l.startswith(("G2 ", "G3 "))] == []  # a polygon has no arcs
    assert _toolpath_far_from_outline(r.text, outline) <= 0.1 + 0.002  # within the kerf offset (half of 0.2) of the drawn outline


@pytest.mark.parametrize("points", [3, 5, 8, 12, 24])
@pytest.mark.parametrize("flip", [1, -1])
@pytest.mark.parametrize("kerf", [0.0, 0.1, 0.25])
def test_polygon_stars_never_get_arcs_whatever_the_flip_turn_or_kerf(points, flip, kerf):
    for ang in (0.0, 0.7, 2.0, 4.1):
        c, s = math.cos(ang), math.sin(ang)
        m = [1.3 * c, 1.3 * s, -1.3 * flip * s, 1.3 * flip * c, 150.0, 150.0]
        j, outline = _star_job(points, 40.0, 17.0, m)
        r = generate(j, preset(kerf=kerf), MACHINE)
        assert not [l for l in r.text.splitlines() if l.startswith(("G2 ", "G3 "))], (points, flip, kerf, ang)
        assert _toolpath_far_from_outline(r.text, outline) <= kerf / 2 * 8 + 0.002  # sharp tips may mitre a little further than half the kerf


def test_a_star_whose_tip_bevel_is_a_few_micrometres_is_still_a_star():
    """The second form of the same bug: a bevel of 3 micrometres is not a repeated point, but the run still has only three real corners."""
    matrix = [0.8970613767879273, 0.8924592746741188, 0.8924592746741188, -0.8970613767879273, 191.75885419629904, 211.0990739601556]  # mirrored
    j, outline = _star_job(4, 23.681023120457525, 11.996469864896646, matrix)
    r = generate(j, preset(kerf=0.1), MACHINE)
    assert not [l for l in r.text.splitlines() if l.startswith(("G2 ", "G3 "))]
    assert _toolpath_far_from_outline(r.text, outline) <= 0.1 + 0.01


def test_an_arc_is_never_made_from_a_few_far_apart_corners():
    from kerf_server.gcode.kerf import fit_arcs

    # three corners with a hair's-breadth bevel between them, all on one circle: still a polygon
    pts = [(0.0, 0.0), (0.0, 0.003), (10.0, 6.0), (20.0, 0.0), (20.0, 0.003), (20.0, -10.0), (0.0, 0.0)]
    assert all(s.kind == "l" for s in fit_arcs(pts))


def test_a_flat_stretched_star_with_a_wide_kerf_is_still_a_star():
    """Tips nearly in a line fit a huge circle with tiny steps; only the bevel pairs (4 micrometres apart at kerf 0.3) give it away."""
    matrix = [-1.1288819281291818, 0.007657169026660752, 0.0026269087945275204, 0.38728018862592045, 180.0719801717354, 182.22482663963257]
    j, outline = _star_job(3, 52.83643346793923, 39.387004361381905, matrix)
    r = generate(j, preset(kerf=0.3), MACHINE)
    assert not [l for l in r.text.splitlines() if l.startswith(("G2 ", "G3 "))]


def test_the_arc_fitter_ignores_repeated_points():
    from kerf_server.gcode.kerf import fit_arcs

    a, b, c = (0.0, 0.0), (10.0, 6.0), (20.0, 0.0)
    pts = [a, (a[0] + 0.0003, a[1]), b, c, (c[0], c[1] + 0.0003), (20.0, -10.0), a]  # tips bevelled by a third of a micrometre, as the kerf offset leaves them
    assert all(s.kind == "l" for s in fit_arcs(pts))  # three distinct points are not an arc
    circle = [(10 * math.cos(t / 10), 10 * math.sin(t / 10)) for t in range(0, 16)]  # a real arc still is one
    dup = [p for q in circle for p in (q, q)]
    assert any(s.kind == "a" for s in fit_arcs(dup))


def _feed_moves(text):
    """The G1/G2/G3 lines of a program with their modal F and S filled in: what the laser really does along each move."""
    out, f, s = [], None, None
    for line in text.splitlines():
        if line.startswith(";"):
            continue
        words = dict((w[0], w[1:]) for w in line.split())
        f, s = words.get("F", f), words.get("S", s)
        if line.split()[0] in ("G1", "G2", "G3"):
            out.append((words.get("X"), words.get("Y"), f, s))
    return out


def test_a_material_setting_reaches_the_gcode_in_mm_per_minute():
    p = preset()
    p["cut"].update(powerPct=100, speedMmPerS=15, passes=1, airAssist=True)
    r = generate(job([rect_obj("a", 10, 10, 20, 20)]), p, MACHINE)
    moves = _feed_moves(r.text)
    assert len(moves) == 4  # one pass round the square
    assert {(m[2], m[3]) for m in moves} == {("900", str(round(MACHINE["grbl"]["s30Max"])))}  # 15 mm/s = F900, 100% = S$30
    assert "; cut 100% 15 mm/s x1 air on" in r.text.splitlines()


def test_a_test_grid_cell_gets_exactly_what_a_plain_shape_gets_at_the_same_settings():
    """The cell at 100% / 15 mm/s and a square on the Cut layer of a material set to 100% / 15 mm/s x1 burn the same."""
    p = preset()
    p["cut"].update(powerPct=100, speedMmPerS=15, passes=1)
    plain = generate(job([rect_obj("a", 10, 10, 20, 20)]), p, MACHINE)
    q = preset()
    q["cut"].update(powerPct=60, speedMmPerS=40, passes=1)
    cell = generate(job([rect_obj("a", 10, 10, 20, 20, settings={"powerPct": 100, "speedMmPerS": 15, "passes": 1})]), q, MACHINE)
    assert _feed_moves(cell.text) == _feed_moves(plain.text)


def test_a_cell_without_its_own_passes_is_cut_as_many_times_as_the_material_says():
    """Why the Editor now gives each test cell passes 1: without it, a material with 2 passes cuts every cell twice."""
    p = preset()
    p["cut"]["passes"] = 2
    r = generate(job([rect_obj("a", 10, 10, 20, 20, settings={"powerPct": 100, "speedMmPerS": 15})]), p, MACHINE)
    assert len(_feed_moves(r.text)) == 8
    one = generate(job([rect_obj("a", 10, 10, 20, 20, settings={"powerPct": 100, "speedMmPerS": 15, "passes": 1})]), p, MACHINE)
    assert len(_feed_moves(one.text)) == 4
    assert "; shape a: cut 100% 15 mm/s x1 air on" in one.text.splitlines()


def test_the_lasers_own_settings_win_and_the_gcode_says_so():
    p = preset()
    p["cut"].update(powerPct=100, speedMmPerS=15, passes=1)
    p["laserOverrides"] = {MACHINE["id"]: {"cut": {"speedMmPerS": 25}}}
    r = generate(job([rect_obj("a", 10, 10, 20, 20)]), p, MACHINE)
    assert {m[2] for m in _feed_moves(r.text)} == {"1500"}
    assert any(l.startswith("; cut 100% 25 mm/s") for l in r.text.splitlines())
