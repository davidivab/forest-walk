"""Headless tests for forest_walk: game rules, rendering and Herdr balloons.

Run with: python3 -m unittest discover -s tests
"""
import io
import os
import sys
import tempfile
import unittest
import unittest.mock
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import forest_walk as fw  # noqa: E402

DT = 1 / 12


def make_scene(kmh=fw.MIN_KMH, pw=140, ph=72):
    scene = fw.Scene()
    scene.resize(pw, ph)
    scene.kmh = kmh
    return scene


def event(kind, n=1):
    return {"kind": kind, "label": f"agent{n}", "where": "Work > Tab", "title": "task",
            "detail": ["line one", "line two"]}


def run_to_obstacle(scene, kind, presses):
    """Put one obstacle ahead and press space `presses` times just before it arrives."""
    scene.obstacles = [{"z": scene.pos + 3, "kind": kind, "shift": 0, "done": False}]
    scene.next_obstacle_z = scene.pos + 1000
    arrive = (3 - fw.HIT_DEPTH) / (scene.kmh * fw.UNITS_PER_KMH)
    t, pressed = 0.0, 0
    while not scene.obstacles[0]["done"]:
        if pressed < presses and t >= arrive - 0.3 + pressed * 0.2:
            scene.jump()
            pressed += 1
        scene.step(DT)
        t += DT


def run_to_balloon(scene, presses):
    """Advance until the nearest balloon is resolved, jumping `presses` times just before."""
    target = min(scene.balloons, key=lambda b: b["z"])
    pressed = 0
    while True:
        d = target["z"] - scene.pos
        rate = scene.kmh * fw.UNITS_PER_KMH + fw.BALLOON_DRIFT
        if pressed < presses and (d - fw.HIT_DEPTH) / rate <= 0.3 - pressed * 0.15:
            scene.jump()
            pressed += 1
        scene.step(DT)
        if target not in scene.balloons or target["z"] - scene.pos > d + 1:
            return target["key"]


class SpeedAndSteering(unittest.TestCase):
    def test_speed_starts_at_3_and_moves_in_1_kmh_steps_between_3_and_20(self):
        scene = fw.Scene()
        self.assertEqual(scene.kmh, 3)
        scene.faster()
        self.assertEqual(scene.kmh, 4)
        for _ in range(30):
            scene.faster()
        self.assertEqual(scene.kmh, 20)
        for _ in range(30):
            scene.slower()
        self.assertEqual(scene.kmh, 3)

    def test_gait_follows_speed(self):
        self.assertFalse(make_scene(7).running)
        self.assertTrue(make_scene(8).running)
        self.assertTrue(make_scene(12).sprinting)

    def test_path_bends_5_percent_per_press_up_to_30_and_straightens(self):
        scene = make_scene()
        scene.steer(1)
        self.assertAlmostEqual(scene.bend_target, 0.05)
        for _ in range(10):
            scene.steer(1)
        self.assertAlmostEqual(scene.bend_target, 0.30)
        for _ in range(int(12 / DT)):
            scene.step(DT)
        self.assertEqual(scene.bend_target, 0.0)

    def test_arrow_keys_and_spaces_are_parsed(self):
        scene = make_scene(12)
        fw.apply_keys(scene, b"\x1b[A\x1b[C  ")
        self.assertEqual(scene.kmh, 13)
        self.assertAlmostEqual(scene.bend_target, 0.05)
        self.assertEqual(scene.jumps_used, 2)


class ObstaclesAndScore(unittest.TestCase):
    def test_obstacles_only_appear_from_12_kmh(self):
        scene = make_scene(11)
        scene.spawn()
        self.assertEqual(scene.obstacles, [])
        scene.kmh = 12
        scene.spawn()
        self.assertAlmostEqual(scene.obstacles[0]["z"] - scene.pos, fw.FIRST_OBSTACLE)

    def test_puddle_needs_one_jump_and_rock_needs_two(self):
        cases = [("puddle", 1, 1), ("puddle", 0, 0), ("rock", 2, 1), ("rock", 1, 0)]
        for kind, presses, score in cases:
            with self.subTest(kind=kind, presses=presses):
                scene = make_scene(12)
                run_to_obstacle(scene, kind, presses)
                self.assertEqual(scene.score, score)

    def test_a_stumble_resets_the_score(self):
        scene = make_scene(12)
        run_to_obstacle(scene, "puddle", 1)
        run_to_obstacle(scene, "rock", 2)
        self.assertEqual(scene.score, 2)
        run_to_obstacle(scene, "puddle", 0)
        self.assertEqual(scene.score, 0)

    def test_three_stumbles_in_a_row_drop_the_speed_to_3(self):
        scene = make_scene(13)
        run_to_obstacle(scene, "puddle", 0)
        run_to_obstacle(scene, "rock", 0)
        run_to_obstacle(scene, "puddle", 1)  # a clear in between restarts the count
        run_to_obstacle(scene, "puddle", 0)
        run_to_obstacle(scene, "puddle", 0)
        self.assertEqual(scene.kmh, 13)
        run_to_obstacle(scene, "rock", 0)
        self.assertEqual(scene.kmh, 3)

    def test_score_is_drawn_top_right_even_at_zero(self):
        scene = make_scene()
        buf = scene.render()
        corner = [buf[y][x] for y in range(2, 8) for x in range(scene.pw - 8, scene.pw)]
        self.assertIn(fw.SCORE_COLOR, corner)

    def test_score_survives_a_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            original = fw.STATE_FILE
            fw.STATE_FILE = os.path.join(tmp, "state.json")
            try:
                self.assertEqual(fw.load_score(), 0)
                fw.save_score(7)
                self.assertEqual(fw.load_score(), 7)
                with open(fw.STATE_FILE, "w") as f:
                    f.write("not json")
                self.assertEqual(fw.load_score(), 0)
            finally:
                fw.STATE_FILE = original


class AgentBalloons(unittest.TestCase):
    def test_balloons_start_far_and_keep_a_gap_between_them(self):
        scene = make_scene()
        scene.sync_agents({("p1", "blocked", 1): event("red", 1), ("p2", "done", 2): event("blue", 2),
                           ("p3", "done", 3): event("blue", 3)})
        zs = sorted(b["z"] for b in scene.balloons)
        self.assertGreaterEqual(zs[0] - scene.pos, fw.BALLOON_START - 1e-9)
        for a, b in zip(zs, zs[1:]):
            self.assertGreaterEqual(b - a, fw.BALLOON_GAP - 1e-9)

    def test_a_missed_balloon_comes_back_at_the_end_of_the_queue(self):
        scene = make_scene()
        scene.sync_agents({("p1", "blocked", 1): event("red", 1), ("p2", "done", 2): event("blue", 2)})
        key = run_to_balloon(scene, presses=1)
        self.assertIsNone(scene.bubble)
        self.assertIn(key, [b["key"] for b in scene.balloons])

    def test_double_jump_catches_a_balloon_and_space_restores_the_speed(self):
        scene = make_scene(14)
        scene.sync_agents({("p1", "blocked", 1): event("red", 1)})
        key = run_to_balloon(scene, presses=2)
        self.assertEqual(scene.bubble["key"], key)
        self.assertEqual(scene.kmh, 14)
        scene.jump()
        self.assertIsNone(scene.bubble)
        self.assertEqual(scene.kmh, 14)

    def test_an_open_bubble_pauses_the_game(self):
        scene = make_scene(14)
        scene.sync_agents({("p1", "blocked", 1): event("red", 1), ("p2", "done", 2): event("blue", 2)})
        scene.spawn()
        scene.open_bubble(scene.balloons.pop(0))
        scene.jump_y, scene.jump_vy, scene.jumps_used = 3.0, 1.0, 2
        frozen = (scene.pos, scene.meters, scene.hour, scene.gait_phase, scene.jump_y,
                  [b["z"] for b in scene.balloons], [o["z"] for o in scene.obstacles])
        fw.apply_keys(scene, b"\x1b[A\x1b[B\x1b[C")
        for _ in range(24):
            scene.step(DT)
        self.assertEqual(scene.kmh, 14)
        self.assertEqual(scene.bend_target, 0.0)
        self.assertEqual(frozen, (scene.pos, scene.meters, scene.hour, scene.gait_phase, scene.jump_y,
                                  [b["z"] for b in scene.balloons], [o["z"] for o in scene.obstacles]))
        self.assertIn("paused", scene.hud())
        scene.jump()
        scene.step(DT)
        self.assertGreater(scene.pos, frozen[0])

    def test_balloons_can_be_caught_while_walking(self):
        scene = make_scene(3)
        scene.sync_agents({("p1", "done", 1): event("blue", 1)})
        run_to_balloon(scene, presses=2)
        self.assertIsNotNone(scene.bubble)

    def test_a_caught_event_does_not_return_but_a_new_one_does(self):
        scene = make_scene()
        scene.sync_agents({("p1", "blocked", 1): event("red")})
        scene.caught.add(scene.balloons.pop()["key"])
        scene.sync_agents({("p1", "blocked", 1): event("red")})
        self.assertEqual(scene.balloons, [])
        scene.sync_agents({("p1", "blocked", 2): event("red")})
        self.assertEqual(len(scene.balloons), 1)

    def test_handling_the_agent_in_herdr_removes_its_balloon(self):
        scene = make_scene()
        scene.sync_agents({("p1", "blocked", 7): event("red", 1), ("p2", "done", 8): event("blue", 2)})
        scene.sync_agents({("p2", "done", 8): event("blue", 2)})
        self.assertEqual([b["key"] for b in scene.balloons], [("p2", "done", 8)])
        scene.sync_agents({})
        self.assertEqual(scene.balloons, [])

    def test_the_bubble_shows_the_agent_message(self):
        scene = make_scene()
        scene.sync_agents({("p", "done", 1): event("blue", 1)})
        scene.open_bubble(scene.balloons.pop())
        term = object.__new__(fw.Terminal)
        term.fg_cache, term.bg_cache = {}, {}
        out = io.StringIO()
        with redirect_stdout(out):
            term.draw(scene.render(), 140, 36, scene.hud(), scene)
        self.assertIn("agent1", out.getvalue())
        self.assertIn("line two", out.getvalue())

    def test_agent_screen_text_is_cleaned(self):
        text = "───\n  ❯ \nDo you want to proceed?\n\x1b[31m\n"
        self.assertEqual(fw.clean_lines(text, 5), ["Do you want to proceed?"])
        self.assertEqual(fw.safe_text("ok ✅ 漢"), "ok ? ?")


class Options(unittest.TestCase):
    def test_fine_pixels_are_the_default_and_normal_is_opt_in(self):
        self.assertEqual(fw.parse_options([]), {"fine": True, "demo": False})
        self.assertEqual(fw.parse_options(["--normal"]), {"fine": False, "demo": False})
        self.assertEqual(fw.parse_options(["--demo-balloons"]), {"fine": True, "demo": True})

    def test_version_prints_the_package_version(self):
        import re
        self.assertRegex(fw.__version__, r"^\d+\.\d+\.\d+$")
        out = io.StringIO()
        original = sys.argv
        sys.argv = ["forest-walk", "--version"]
        try:
            with redirect_stdout(out):
                fw.main()
        finally:
            sys.argv = original
        self.assertEqual(out.getvalue(), f"forest-walk {fw.__version__}\n")
        with open(os.path.join(os.path.dirname(__file__), "..", "pyproject.toml")) as f:
            pyproject = f.read()
        self.assertTrue(re.search(r'^dynamic = \["version"\]', pyproject, re.M))

    def test_unknown_options_are_rejected(self):
        for args in (["--fine"], ["--nope"]):
            with self.subTest(args=args), self.assertRaises(SystemExit) as raised:
                fw.parse_options(args)
            self.assertIn(args[0], str(raised.exception.code))


class HerdrPlugin(unittest.TestCase):
    ROOT = os.path.join(os.path.dirname(__file__), "..")

    def test_herdr_bin_path_from_the_plugin_runtime_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = os.path.join(tmp, "herdr")
            with open(fake, "w") as f:
                f.write("#!/bin/sh\n")
            os.chmod(fake, 0o755)
            env = {"HERDR_ENV": "1", "HERDR_BIN_PATH": fake, "PATH": tmp + "/none"}
            with unittest.mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(fw.herdr_binary(), fake)
            with unittest.mock.patch.dict(os.environ, {"HERDR_ENV": "1", "PATH": tmp}, clear=True):
                self.assertEqual(fw.herdr_binary(), fake)
            with unittest.mock.patch.dict(os.environ, {"PATH": tmp}, clear=True):
                self.assertIsNone(fw.herdr_binary())

    def test_manifest_matches_the_game(self):
        import tomllib
        with open(os.path.join(self.ROOT, "herdr-plugin.toml"), "rb") as f:
            manifest = tomllib.load(f)
        self.assertEqual(manifest["version"], fw.__version__)
        for key in ("id", "name", "min_herdr_version", "platforms"):
            self.assertIn(key, manifest)
        launcher = manifest["panes"][0]["command"]
        self.assertTrue(os.access(os.path.join(self.ROOT, launcher[-1]), os.X_OK))


class HillsAndPanorama(unittest.TestCase):
    def test_the_path_climbs_and_descends_hills(self):
        scene = make_scene()
        ahead = []
        for z in range(80):
            scene.pos = z
            ahead.append(scene.ground_y(6))
        self.assertTrue(any(y < scene.hy for y in ahead), "an uphill rises above the horizon")
        flat = scene.hy + (scene.ph - scene.hy) / 6
        self.assertTrue(any(y > flat + 2 for y in ahead), "a downhill drops below the flat ground")

    def test_ground_covers_the_sky_on_an_uphill_and_hides_what_is_behind_the_crest(self):
        scene = make_scene()
        for z in range(400):
            scene.pos = z / 4
            if scene.ground_y(6) < scene.hy - 3:
                break
        scene.setup_light()
        buf = scene.draw_sky()
        buf += [None] * (scene.ph - len(buf))
        sky_row = list(buf[scene.hy - 2])
        scene.draw_ground(buf)
        self.assertNotEqual(buf[scene.hy - 2], sky_row)
        self.assertLess(scene.ground_clip_at(60), scene.ground_y(60))
        scene.render()  # trees and sprites behind the crest are clipped without errors

    def test_the_backdrop_is_forest_ahead_city_far_left_and_desert_far_right(self):
        scene = make_scene()
        for x in (0, scene.pw // 2, scene.pw - 1):
            self.assertEqual(scene.biome_at(x), (0.0, 1.0, 0.0))
        for _ in range(6):
            scene.steer(-1)
        for frame in range(int(40 / DT)):
            if frame % 12 == 0:
                scene.steer(-1)
            scene.step(DT)
        city, forest, desert = scene.biome_at(scene.pw // 2)
        self.assertGreater(city, 0.9)
        self.assertEqual(desert, 0.0)
        for frame in range(int(80 / DT)):
            if frame % 12 == 0:
                scene.steer(1)
            scene.step(DT)
        city, forest, desert = scene.biome_at(scene.pw // 2)
        self.assertGreater(desert, 0.9)
        self.assertEqual(city, 0.0)
        self.assertLessEqual(abs(scene.heading), fw.HEADING_LIMIT)
        scene.render()


class Rendering(unittest.TestCase):
    def test_every_hour_and_speed_renders_valid_frames_in_both_modes(self):
        for fine in (False, True):
            scene = fw.Scene()
            if fine:
                scene.resize(280, 108, aspect=0.75, per_col=2)
            else:
                scene.resize(140, 72)
            for hour in (0, 5.5, 6.5, 12, 18.6, 22):
                for kmh in (3, 15, 20):
                    with self.subTest(fine=fine, hour=hour, kmh=kmh):
                        scene.hour, scene.kmh = hour, kmh
                        scene.spawn()
                        scene.step(DT)
                        scene.hour = hour
                        buf = scene.render()
                        self.assertEqual(len(buf), scene.ph)
                        self.assertTrue(all(len(row) == scene.pw for row in buf))
                        self.assertTrue(all(0 <= v <= 255 for row in buf for c in row for v in c))

    def test_sun_by_day_and_moon_by_night(self):
        scene = make_scene()
        scene.hour = 12
        self.assertIsNotNone(scene.body_position(6.0))
        self.assertIsNone(scene.body_position(18.0))
        scene.hour = 0
        self.assertIsNone(scene.body_position(6.0))
        self.assertIsNotNone(scene.body_position(18.0))

    def test_sextant_glyph_table(self):
        self.assertEqual(len(set(fw.SEXTANTS)), 64)
        self.assertEqual(fw.SEXTANTS[1], "\U0001FB00")
        self.assertEqual(fw.SEXTANTS[62], "\U0001FB3B")


if __name__ == "__main__":
    unittest.main()
