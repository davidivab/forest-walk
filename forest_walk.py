#!/usr/bin/env python3
"""Forest walk: a pseudo-3D walk through a forest for the terminal.

Each terminal cell holds two vertical pixels (the upper half block glyph with
separate foreground and background colors) in 24-bit color, which gives smooth
gradients, haze and shading. A simulated day cycle moves the sun and moon
across the sky. Inside Herdr, agents that need you or that finished float in
as balloons.

Keys:
  up / down     walking speed, 3 to 20 km/h in steps of 1 km/h
  left / right  bend the path 5% of the screen width per press, up to 30%;
                it straightens back slowly on its own. Keep turning one way to
                pan the backdrop: a city to the far left, the desert to the far right
  space         jump; press again in the air to double jump. From 12 km/h
                puddles (one jump) and rocks (double jump) appear on the path.
                Herdr agents that need you (red balloon, state blocked) or that
                finished (blue balloon, state done) float in as balloons: double
                jump to catch one and read its message while the walk pauses;
                space closes it and the walk goes on. A missed balloon comes back.
  q             quit; the score is kept for the next session

Pixels are small by default: six per terminal cell (Unicode sextants). Run with
--normal for bigger pixels, two per cell, if your font lacks sextants or to
save CPU.
Run with --demo-balloons to try the balloons with two sample agents.
Run with --version to print the version.
"""
__version__ = "0.2.0"

import bisect
import json
import math
import os
import random
import re
import select
import shutil
import subprocess
import textwrap
import threading
import unicodedata
import sys
import termios
import time
import tty

FPS = 12
MIN_KMH, MAX_KMH = 3, 20
RUN_KMH = 8            # from this speed on the hiker runs instead of walking
SPRINT_KMH = 12        # from this speed on the arms swing, obstacles appear and space jumps
JUMP_HEIGHT = 6.0      # peak of a single jump, in hiker pixels
JUMP_AIRTIME = 0.7     # seconds in the air for a single jump
GRAVITY = 8 * JUMP_HEIGHT / JUMP_AIRTIME ** 2
JUMP_SPEED = GRAVITY * JUMP_AIRTIME / 2
FIRST_OBSTACLE = 8.0   # world units ahead of the hiker for the first obstacle
OBSTACLE_GAP = (4.0, 8.0)
HIT_DEPTH = 1.0        # an obstacle reaches the hiker's feet at this depth
MESSAGE_SECONDS = 1.5
STATE_FILE = os.environ.get(
    "FOREST_WALK_STATE", os.path.expanduser("~/.local/state/forest-walk/state.json"))
BALLOON_START = 10.0   # world units ahead where a new agent balloon appears
BALLOON_GAP = 5.0      # minimum distance between two queued balloons
BALLOON_DRIFT = 0.3    # balloons float toward the hiker on the wind (units per second)
AGENT_POLL_SECONDS = 3.0
# Herdr agent state -> balloon kind: blocked waits for you, done finished its work.
BALLOON_KINDS = {"blocked": "red", "done": "blue"}
BALLOON_COLORS = {
    "red": ((222, 44, 54), (255, 152, 150), (150, 22, 34)),
    "blue": ((52, 112, 226), (156, 196, 255), (26, 58, 150)),
}
BUBBLE_BG = (250, 248, 240)
BUBBLE_FG = (34, 34, 44)
BUBBLE_TITLE = {"red": (196, 36, 48), "blue": (36, 84, 190)}
MISSES_TO_SLOW_DOWN = 3  # consecutive stumbles at score 0 that drop the speed to the minimum
UNITS_PER_KMH = 0.2 / 3  # world units per second for each km/h
BEND_STEP = 0.05       # path bend added per left/right press (fraction of width)
MAX_BEND = 0.30
STRAIGHTEN_RATE = 0.03  # bend removed per second while no key is pressed
DAY_SECONDS = 240      # real seconds for one full simulated day
START_HOUR = 6.0
BAND = 0.3             # length of one ground stripe, in world units
PATH_WIDTH = 0.11      # half path width at the bottom, as a fraction of screen width
HORIZON = 0.40         # horizon height as a fraction of the pixel height
TREE_NEAR = 0.55       # trees closer than this have walked past the camera
TREE_FAR = 30.0        # trees farther than this are not drawn

# Sky by hour: (hour, zenith, middle, horizon, light level, light tint)
DAY_KEYS = [
    (0.0, (6, 8, 22), (12, 16, 40), (26, 30, 60), 0.28, (0.55, 0.65, 1.0)),
    (4.5, (10, 12, 34), (24, 26, 62), (54, 46, 86), 0.32, (0.6, 0.65, 1.0)),
    (6.0, (44, 60, 120), (150, 110, 140), (255, 160, 110), 0.6, (1.0, 0.78, 0.7)),
    (7.5, (40, 80, 160), (110, 160, 215), (230, 210, 190), 0.9, (1.0, 0.93, 0.85)),
    (10.0, (30, 80, 170), (90, 150, 220), (185, 215, 240), 1.0, (1.0, 1.0, 1.0)),
    (15.0, (30, 80, 170), (90, 150, 220), (185, 215, 240), 1.0, (1.0, 1.0, 1.0)),
    (17.5, (40, 70, 150), (140, 150, 200), (250, 200, 150), 0.9, (1.0, 0.9, 0.8)),
    (18.5, (36, 40, 100), (190, 110, 110), (255, 140, 80), 0.6, (1.0, 0.75, 0.65)),
    (20.0, (12, 14, 40), (40, 34, 80), (90, 60, 90), 0.35, (0.6, 0.65, 1.0)),
    (24.0, (6, 8, 22), (12, 16, 40), (26, 30, 60), 0.28, (0.55, 0.65, 1.0)),
]

SUN = (255, 246, 218)
SUN_GLOW = (255, 222, 172)
MOON = (236, 236, 218)
MOON_GLOW = (150, 165, 210)
STAR = (255, 255, 240)
FAR_MOUNTAIN = (146, 140, 176)
SNOW = (236, 236, 246)
MID_MOUNTAIN = (98, 104, 140)
TREELINE = (58, 88, 84)
GRASS = ((74, 142, 62), (64, 128, 54))
GRASS_LIGHT = (104, 170, 80)
GRASS_DARK = (46, 100, 42)
FLOWERS = ((236, 222, 96), (226, 126, 164), (240, 240, 240))
PATH = ((194, 164, 118), (178, 148, 104))
PATH_EDGE = (120, 104, 72)
PEBBLE = (146, 124, 92)
LEAF_LIT = (64, 126, 72)
LEAF_MID = (44, 100, 60)
LEAF_DARK = (28, 74, 48)
TRUNK = (92, 62, 40)
CLOUD = (252, 250, 246)
PUDDLE_WATER = (70, 110, 150)
PUDDLE_SHINE = (176, 204, 228)
ROCK_LIT = (152, 148, 142)
ROCK_DARK = (94, 90, 88)
SPLASH = (164, 204, 236)
SCORE_COLOR = (250, 250, 244)
SCORE_UP = (255, 214, 90)
SCORE_RESET = (240, 96, 80)
SCORE_SHADOW = (18, 20, 30)
DIGITS = {
    "0": ["###", "#.#", "#.#", "#.#", "###"], "1": [".#.", "##.", ".#.", ".#.", "###"],
    "2": ["###", "..#", "###", "#..", "###"], "3": ["###", "..#", "###", "..#", "###"],
    "4": ["#.#", "#.#", "###", "..#", "..#"], "5": ["###", "#..", "###", "..#", "###"],
    "6": ["###", "#..", "###", "#.#", "###"], "7": ["###", "..#", "..#", "..#", "..#"],
    "8": ["###", "#.#", "###", "#.#", "###"], "9": ["###", "#.#", "###", "..#", "###"],
}
HUD_BG = (24, 28, 32)
HUD_FG = (200, 204, 210)

# Hills: terrain height in camera heights, a sum of (amplitude, length, phase) waves.
HILLS = ((1.5, 4.5, 0.0), (0.45, 1.9, 1.0))
HILL_FADE = 20.0       # hills this far away look half as high
GROUND_FAR = 120.0     # farthest ground depth drawn, in world units
GROUND_STEP = 1.015    # each ground sample lies this factor farther than the last
# Panorama: heading is how far the view has turned, in screen widths (left negative).
HEADING_RATE = 0.4     # screen widths per second for each unit of path bend
HEADING_LIMIT = 1.6
BIOME_START = 0.5      # the city or desert starts this far from straight ahead...
BIOME_FULL = 1.0       # ...and fills the backdrop from here on
CITY = (66, 72, 98)
CITY_DARK = (48, 52, 74)
WINDOW_DAY = (150, 172, 200)
WINDOW_NIGHT = (255, 214, 120)
MESA = (190, 138, 104)
DUNE_LIT = (222, 186, 128)
DUNE_SHADE = (190, 150, 98)

HIKER_COLORS = {
    "H": (214, 180, 110), "h": (160, 125, 70), "r": (70, 45, 30),
    "S": (228, 185, 145), "C": (65, 100, 165), "c": (45, 70, 120),
    "B": (160, 90, 45), "b": (115, 60, 32), "P": (70, 65, 60),
    "p": (45, 42, 40), "K": (30, 26, 24),
}
BODY_WALK = [
    ".....hHHh.....",
    "...hHHHHHHh...",
    ".hHHHHHHHHHHh.",
    "hhhhhhhhhhhhhh",
    ".....rrrr.....",
    ".....SSSS.....",
    "...cCbBBbCc...",
    "..cCbBBBBbCc..",
    "..cCbBBBBbCc..",
    "..SCbbBBbbCS..",
    "..S.cCCCCc.S..",
    "....pPPPPp....",
]
# Running: forearms come up, hands no longer hang at the sides.
BODY_RUN = BODY_WALK[:9] + [".SCCbbBBbbCCS.", "....cCCCCc...."] + BODY_WALK[11:]
# Sprinting: one forearm swings up while the other drops back.
BODY_SPRINT_LEFT_UP = BODY_WALK[:9] + [".SCCbbBBbbCc..", "....cCCCCcS..."] + BODY_WALK[11:]
BODY_SPRINT_RIGHT_UP = BODY_WALK[:9] + ["..cCbbBBbbCCS.", "...ScCCCCc...."] + BODY_WALK[11:]
LEGS_WALK_A = ["....pP..Pp....", "....pP..Pp....", "....pP...Pp...", "...KKK...KK..."]
LEGS_WALK_PASS = ["....pP..Pp....", "....pP..Pp....", "....pP..Pp....", "...KKK..KKK..."]
LEGS_WALK_B = ["....pP..Pp....", "....pP..Pp....", "...pP....Pp...", "...KK....KKK.."]
LEGS_RUN_A = ["....pP..Pp....", "....KKK..Pp...", "..........Pp..", "..........KKK."]
LEGS_RUN_FLIGHT = ["....pP..Pp....", "....pP..Pp....", "....KK..KK....", ".............."]
LEGS_RUN_B = ["....pP..Pp....", "...pP..KKK....", "..pP..........", ".KKK.........."]
# Each gait is a four-frame cycle: (body, legs, lift multiplier).
WALK_CYCLE = [(BODY_WALK, LEGS_WALK_A, 0), (BODY_WALK, LEGS_WALK_PASS, 1),
              (BODY_WALK, LEGS_WALK_B, 0), (BODY_WALK, LEGS_WALK_PASS, 1)]
RUN_CYCLE = [(BODY_RUN, LEGS_RUN_A, 0), (BODY_RUN, LEGS_RUN_FLIGHT, 1),
             (BODY_RUN, LEGS_RUN_B, 0), (BODY_RUN, LEGS_RUN_FLIGHT, 1)]
# Arms swing opposite to the legs: left knee up goes with the right arm forward.
SPRINT_CYCLE = [(BODY_SPRINT_RIGHT_UP, LEGS_RUN_A, 0), (BODY_RUN, LEGS_RUN_FLIGHT, 1),
                (BODY_SPRINT_LEFT_UP, LEGS_RUN_B, 0), (BODY_RUN, LEGS_RUN_FLIGHT, 1)]


def mix(a, b, t):
    return (int(a[0] + (b[0] - a[0]) * t), int(a[1] + (b[1] - a[1]) * t), int(a[2] + (b[2] - a[2]) * t))


def gradient(stops, t):
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        if t <= t1:
            return mix(c0, c1, (t - t0) / (t1 - t0))
    return stops[-1][1]


def haze_amount(p, reach=0.32, strength=0.8):
    """How much a thing at perspective scale p fades into the haze."""
    return max(0.0, min(1.0, (reach - p) / reach)) * strength


def sky_at(hour):
    """Interpolate the sky keyframes for a given hour of the day."""
    for k0, k1 in zip(DAY_KEYS, DAY_KEYS[1:]):
        if k0[0] <= hour <= k1[0]:
            t = (hour - k0[0]) / (k1[0] - k0[0])
            tint = tuple(a + (b - a) * t for a, b in zip(k0[5], k1[5]))
            return (mix(k0[1], k1[1], t), mix(k0[2], k1[2], t), mix(k0[3], k1[3], t),
                    k0[4] + (k1[4] - k0[4]) * t, tint)
    return DAY_KEYS[0][1:]


class Scene:
    def __init__(self):
        self.pos = 0.0
        self.meters = 0.0
        self.kmh = MIN_KMH
        self.hour = START_HOUR
        self.gait_phase = 0.0
        self.bend = 0.0
        self.bend_target = 0.0
        self.sky_offset = 0.0
        self.heading = 0.0       # panorama: <0 looks toward the city, >0 toward the desert
        self.ground_ds = []      # ground samples by depth and the first sky row they leave
        self.ground_clips = []
        self.clock = 0.0
        self.trees = []
        self.next_tree_z = 1.0
        self.clouds = []
        self.stars = []
        self.size = None
        self.obstacles = []
        self.next_obstacle_z = None
        self.jump_y = 0.0
        self.jump_vy = 0.0
        self.jumps_used = 0      # 0 on the ground, 1 after a jump, 2 after a double jump
        self.score = 0          # obstacles cleared since the last stumble
        self.misses_in_row = 0
        self.score_flash = None  # (color, until) right after the score changes
        self.message = ""
        self.message_until = 0.0
        self.splash_until = 0.0
        self.balloons = []        # agent balloons floating toward the hiker
        self.caught = set()       # agent events already read, so they do not come back
        self.bubble = None        # message of the caught balloon, while it is open

    @property
    def running(self):
        return self.kmh >= RUN_KMH

    def resize(self, pw, ph, aspect=1.0, per_col=1):
        """Set the pixel canvas size.

        aspect is pixel width / pixel height and per_col the pixels per terminal
        column, so shapes keep their proportions in every rendering mode.
        """
        self.size = (pw, ph)
        self.pw, self.ph = pw, ph
        self.aspect, self.per_col = aspect, per_col
        # Sprite pixels per canvas pixel, so the hiker and score keep their screen size.
        base = max(1, (ph * 2 // (3 if per_col == 2 else 2)) // 70)
        self.sprite_sy = base * (1.5 if per_col == 2 else 1)
        self.sprite_sx = base * per_col
        self.hy = int(ph * HORIZON)
        self.clouds = []
        rng = random.Random(7)
        self.stars = [(rng.uniform(0, pw), rng.uniform(0, self.hy * 0.85), rng.uniform(0.35, 1.0),
                       rng.uniform(0, math.tau)) for _ in range(int(pw * self.hy / 55))]

    # ---- input --------------------------------------------------------

    def faster(self):
        if not self.bubble:
            self.kmh = min(MAX_KMH, self.kmh + 1)

    def slower(self):
        if not self.bubble:
            self.kmh = max(MIN_KMH, self.kmh - 1)

    @property
    def sprinting(self):
        return self.kmh >= SPRINT_KMH

    def jump(self):
        """Space: close an open message, else jump; press again in the air to double jump."""
        if self.bubble:
            self.close_bubble()
            return
        if self.jumps_used >= 2:
            return
        self.jump_vy = JUMP_SPEED
        self.jumps_used += 1

    def steer(self, direction):
        if self.bubble:
            return
        self.bend_target = max(-MAX_BEND, min(MAX_BEND, self.bend_target + direction * BEND_STEP))

    # ---- simulation ---------------------------------------------------

    def spawn(self):
        while self.next_tree_z < self.pos + TREE_FAR:
            for sign in (-1, 1):
                if random.random() < 0.85:
                    self.trees.append({
                        "z": self.next_tree_z + random.uniform(0, 0.2),
                        "side": sign * random.uniform(1.6, 7.0),
                        "scale": random.uniform(0.75, 1.3),
                    })
            self.next_tree_z += random.uniform(0.22, 0.5)
        self.trees = [t for t in self.trees if t["z"] - self.pos > TREE_NEAR]
        if self.sprinting:
            if self.next_obstacle_z is None:
                self.next_obstacle_z = self.pos + FIRST_OBSTACLE
            while self.next_obstacle_z < self.pos + TREE_FAR:
                self.obstacles.append({
                    "z": self.next_obstacle_z,
                    "kind": "puddle" if random.random() < 0.6 else "rock",
                    "shift": random.uniform(-0.3, 0.3),
                    "done": False,
                })
                self.next_obstacle_z += random.uniform(*OBSTACLE_GAP)
            self.obstacles = [o for o in self.obstacles if o["z"] - self.pos > TREE_NEAR]
        else:
            self.obstacles = []
            self.next_obstacle_z = None
        while len(self.clouds) < 4:
            self.clouds.append(self.make_cloud(random.uniform(0, self.pw)))

    def make_cloud(self, x):
        unit = max(2.0, self.ph * 0.022)
        blobs = [(0, 0, 1.3), (1.6, 0.3, 1.0), (-1.5, 0.4, 0.9), (0.6, -0.7, 1.0), (2.8, 0.6, 0.7)]
        cells = set()
        for bx, by, br in blobs[: random.randint(3, 5)]:
            r = br * unit
            wide = 1.4 / self.aspect
            cx, cy = bx * unit * wide, by * unit
            for dy in range(int(-r) - 1, int(r) + 2):
                for dx in range(int(-r * wide) - 1, int(r * wide) + 2):
                    if (dx / wide) ** 2 + dy ** 2 <= r * r:
                        cells.add((int(cx + dx), int(cy + dy)))
        return {
            "x": x,
            "y": random.uniform(self.hy * 0.12, self.hy * 0.5),
            "cells": cells,
            "speed": random.uniform(0.6, 2.2) * self.per_col,
            "width": int(unit * 8 / self.aspect),
        }

    def step(self, dt):
        self.clock += dt
        if self.bubble:  # an open message pauses the walk
            return
        units = self.kmh * UNITS_PER_KMH * dt
        self.pos += units
        self.meters += self.kmh / 3.6 * dt
        self.hour = (self.hour + 24 * dt / DAY_SECONDS) % 24
        if self.jumps_used:
            self.jump_y += self.jump_vy * dt
            self.jump_vy -= GRAVITY * dt
            if self.jump_y <= 0:
                self.jump_y, self.jump_vy, self.jumps_used = 0.0, 0.0, 0
        self.resolve_obstacles()
        self.move_balloons(dt)
        # Steps per second grow with speed; each step is two animation frames.
        cadence = 1.6 + 0.12 * (self.kmh - MIN_KMH) if not self.running else 2.6 + 0.09 * (self.kmh - RUN_KMH)
        self.gait_phase = (self.gait_phase + cadence * 2 * dt) % 4
        if self.bend_target > 0:
            self.bend_target = max(0.0, self.bend_target - STRAIGHTEN_RATE * dt)
        elif self.bend_target < 0:
            self.bend_target = min(0.0, self.bend_target + STRAIGHTEN_RATE * dt)
        self.bend += (self.bend_target - self.bend) * min(1.0, dt * 3)
        self.heading = max(-HEADING_LIMIT, min(HEADING_LIMIT, self.heading + self.bend * HEADING_RATE * dt))
        shift = self.bend * units * 80
        self.sky_offset += shift
        for cloud in self.clouds:
            cloud["x"] -= cloud["speed"] * dt + shift * 0.2 * self.per_col
            if cloud["x"] < -cloud["width"]:
                cloud.update(self.make_cloud(self.pw + random.uniform(0, 30)))
            elif cloud["x"] > self.pw + cloud["width"] + 30:
                cloud.update(self.make_cloud(-cloud["width"]))

    def resolve_obstacles(self):
        """Decide each obstacle once, the moment it reaches the hiker's feet.

        A puddle is cleared by being in the air; a rock needs a double jump.
        """
        for obstacle in self.obstacles:
            if obstacle["done"] or obstacle["z"] - self.pos > HIT_DEPTH:
                continue
            obstacle["done"] = True
            airborne = self.jumps_used > 0
            needed = 1 if obstacle["kind"] == "puddle" else 2
            if airborne and self.jumps_used >= needed:
                self.score += 1
                self.misses_in_row = 0
                self.score_flash = (SCORE_UP, self.clock + 0.6)
                self.say("nice jump!")
                continue
            # A stumble breaks the streak; several in a row send the hiker back to walking.
            self.score = 0
            self.misses_in_row += 1
            self.score_flash = (SCORE_RESET, self.clock + 0.6)
            if obstacle["kind"] == "puddle":
                self.splash_until = self.clock + 0.6
            if self.misses_in_row >= MISSES_TO_SLOW_DOWN:
                self.misses_in_row = 0
                self.kmh = MIN_KMH
                self.say(f"{MISSES_TO_SLOW_DOWN} stumbles in a row: back to {MIN_KMH} km/h")
            elif obstacle["kind"] == "puddle":
                self.say("splash! (space once for puddles)")
            else:
                self.say("ouch, a rock! (space twice for rocks)")

    # ---- agent balloons ----------------------------------------------

    def sync_agents(self, events):
        """Match balloons to the agent events Herdr currently reports.

        events maps an event key to its info; an event that is gone (the agent
        was answered or its result was seen) takes its balloon with it.
        """
        self.balloons = [b for b in self.balloons if b["key"] in events]
        self.caught &= set(events)
        queued = {b["key"] for b in self.balloons}
        open_key = self.bubble["key"] if self.bubble else None
        for key, info in events.items():
            if key in queued or key in self.caught or key == open_key:
                continue
            self.balloons.append({"key": key, "info": info, "z": self.free_balloon_z()})
            self.say(f"{info['kind']} balloon: {info['where']}")

    def free_balloon_z(self, skip=None):
        """Far spot for a balloon, at least BALLOON_GAP behind every other queued one."""
        z = self.pos + BALLOON_START
        others = [b["z"] for b in self.balloons if b is not skip]
        if others:
            z = max(z, max(others) + BALLOON_GAP)
        return z

    def move_balloons(self, dt):
        for balloon in self.balloons:
            balloon["z"] -= BALLOON_DRIFT * dt
        for balloon in list(self.balloons):
            if balloon["z"] - self.pos > HIT_DEPTH:
                continue
            if self.jumps_used >= 2 and not self.bubble:
                self.balloons.remove(balloon)
                self.caught.add(balloon["key"])
                self.open_bubble(balloon)
            else:
                # Missed (or a message is already open): it floats back to the far end of the queue.
                balloon["z"] = self.free_balloon_z(skip=balloon)
                if not self.bubble:
                    self.say(f"missed the {balloon['info']['kind']} balloon - it will come back (double jump)")

    def open_bubble(self, balloon):
        self.bubble = {"key": balloon["key"], **balloon["info"]}

    def close_bubble(self):
        self.bubble = None

    def say(self, text):
        self.message = text
        self.message_until = self.clock + MESSAGE_SECONDS

    def terrain(self, z):
        """Ground height at world depth z, in camera heights."""
        return sum(a * math.sin(z / length + phase) for a, length, phase in HILLS)

    def ground_y(self, d, base=None):
        """Screen row of the ground d units ahead; the ground at d = 1 stays at the bottom."""
        if base is None:
            base = self.terrain(self.pos + 1)
        # Far hills flatten out so they do not hide the whole backdrop.
        rise = (self.terrain(self.pos + d) - base) / (1 + d / HILL_FADE)
        return self.hy + (self.ph - self.hy) / d * (1 - rise)

    def ground_clip_at(self, d):
        """First row hidden by nearer ground for something d units ahead."""
        i = bisect.bisect_left(self.ground_ds, d)
        return self.ground_clips[i - 1] if i else self.ph

    def biome_at(self, x):
        """(city, forest, desert) weights of the backdrop at pixel column x."""
        v = self.heading + x / self.pw - 0.5
        span = BIOME_FULL - BIOME_START
        city = max(0.0, min(1.0, (-v - BIOME_START) / span))
        desert = max(0.0, min(1.0, (v - BIOME_START) / span))
        return city, 1.0 - city - desert, desert

    def path_center(self, p):
        p = min(p, 1.0)
        return self.pw / 2 + self.bend * (1 - p) ** 2 * self.pw

    # ---- lighting -----------------------------------------------------

    def setup_light(self):
        zenith, middle, horizon, light, tint = sky_at(self.hour)
        self.sky_stops = [(0.0, zenith), (0.55, middle), (1.0, horizon)]
        self.horizon_color = horizon
        self.haze = mix(horizon, (170, 170, 170), 0.25)
        self.light = light
        self.factors = tuple(light * t for t in tint)
        self.night = max(0.0, min(1.0, (0.62 - light) / 0.3))

    def lit(self, c):
        fr, fg, fb = self.factors
        return (min(255, int(c[0] * fr)), min(255, int(c[1] * fg)), min(255, int(c[2] * fb)))

    def tone(self, c, fade):
        """Fade a color into the haze by distance, then apply time-of-day light."""
        return self.lit(mix(c, self.haze, fade))

    # ---- drawing -------------------------------------------------------

    def render(self):
        self.setup_light()
        buf = self.draw_sky()
        buf += [None] * (self.ph - len(buf))
        self.draw_clouds(buf)
        self.draw_mountains(buf)
        self.draw_ground(buf)
        self.draw_obstacles(buf)
        self.draw_trees(buf)
        self.draw_balloons(buf)
        self.draw_hiker(buf)
        self.draw_score(buf)
        return buf

    def body_position(self, start_hour):
        """Screen position of a sun or moon that rises at start_hour and sets 12 h later."""
        t = ((self.hour - start_hour) % 24) / 12
        if t > 1:
            return None
        x = self.pw * (0.06 + 0.88 * t)
        y = self.hy * (1.05 - 0.9 * math.sin(t * math.pi))
        return x, y

    def draw_sky(self):
        pw, hy = self.pw, self.hy
        rows = [[gradient(self.sky_stops, y / max(1, hy))] * pw for y in range(hy + 1)]
        if self.night > 0:
            for i, (sx, sy, bright, phase) in enumerate(self.stars):
                x = int((sx - self.sky_offset * 0.05 * self.per_col) % pw)
                y = int(sy)
                twinkle = 0.75 + 0.25 * math.sin(self.clock * 2 + phase)
                rows[y][x] = mix(rows[y][x], STAR, self.night * bright * twinkle)
        radius = max(2.0, self.ph * 0.035)
        sun = self.body_position(6.0)
        if sun:
            glow_color = mix(SUN_GLOW, self.horizon_color, 0.4)
            self.draw_disc(rows, sun, radius, SUN, glow_color, 0.65)
        moon = self.body_position(18.0)
        if moon:
            self.draw_disc(rows, moon, radius * 0.8, MOON, MOON_GLOW, 0.35 * self.night)
            # A sky-colored disc offset to one side turns the moon into a crescent.
            mx, my = moon
            r = radius * 0.8
            for y in range(max(0, int(my - r)), min(hy + 1, int(my + r) + 1)):
                a = self.aspect
                for x in range(max(0, int(mx - r * 0.3 / a)), min(pw, int(mx + r * 1.4 / a) + 1)):
                    if math.hypot((x - mx) * a - r * 0.55, y - (my - r * 0.2)) <= r * 0.85:
                        rows[y][x] = gradient(self.sky_stops, y / max(1, hy))
        return rows

    def draw_disc(self, rows, center, radius, color, glow_color, glow):
        cx, cy = center
        reach = radius * 7
        for y in range(max(0, int(cy - reach)), min(self.hy + 1, int(cy + reach) + 1)):
            row = rows[y]
            for x in range(max(0, int(cx - reach / self.aspect)), min(self.pw, int(cx + reach / self.aspect) + 1)):
                d = math.hypot((x - cx) * self.aspect, y - cy)
                if d <= radius:
                    row[x] = color
                elif glow > 0:
                    amount = math.exp(-(d - radius) / (radius * 2.5)) * glow
                    if amount > 0.02:
                        row[x] = mix(row[x], glow_color, amount)

    def draw_clouds(self, buf):
        color = mix(self.lit(CLOUD), self.horizon_color, 0.3)
        for cloud in self.clouds:
            ox, oy = int(cloud["x"]), int(cloud["y"])
            for dx, dy in cloud["cells"]:
                x, y = ox + dx, oy + dy
                if 0 <= x < self.pw and 0 <= y <= self.hy:
                    buf[y][x] = mix(buf[y][x], color, 0.82)

    def draw_mountains(self, buf):
        """Backdrop: forest mountains ahead, a city skyline far left, dunes far right."""
        hy, off = self.hy, self.sky_offset
        far_color = self.tone(FAR_MOUNTAIN, 0.35)
        mesa = self.tone(MESA, 0.35)
        snow = self.tone(SNOW, 0.2)
        mid_color = self.tone(MID_MOUNTAIN, 0.2)
        treeline = self.tone(TREELINE, 0.1)
        city_colors = (self.tone(CITY, 0.25), self.tone(CITY_DARK, 0.25))
        window = mix(self.tone(WINDOW_DAY, 0.25), WINDOW_NIGHT, self.night)
        dune_lit, dune_shade = self.tone(DUNE_LIT, 0.2), self.tone(DUNE_SHADE, 0.2)
        rows_per_window = max(1, round(self.ph / 72))
        for x in range(self.pw):
            city, forest, desert = self.biome_at(x)
            col = x / self.per_col  # shapes are defined per terminal column
            fx = col + off * 0.15
            far = hy * (0.20 + 0.10 * math.sin(fx * 0.021) + 0.06 * math.sin(fx * 0.057 + 1.3)
                        + 0.03 * math.sin(fx * 0.13 + 0.4))
            far *= 0.45 + 0.55 * forest + 0.45 * desert
            top = hy - int(far)
            color = mix(far_color, mesa, desert)
            for y in range(max(0, top), hy + 1):
                buf[y][x] = snow if forest > 0.5 and far > hy * 0.27 and y - top < 2 else color
            if forest > 0:
                mx = col + off * 0.3
                mid = forest * hy * (0.10 + 0.06 * math.sin(mx * 0.035 + 2) + 0.04 * math.sin(mx * 0.09))
                for y in range(max(0, hy - int(mid)), hy + 1):
                    buf[y][x] = mid_color
            if city > 0:
                cx = col + off * 0.3
                lot = int(cx // 7)
                h = (lot * 2654435761) & 0xFFFF
                inside = cx - lot * 7
                if inside < 6 - h % 2:  # a gap of one column between some buildings
                    tall = city * hy * (0.16 + 0.40 * (h % 97) / 96)
                    top = hy - int(tall)
                    wall = city_colors[h % 2]
                    lit_col = int(inside) % 2 == 1 and 0 < inside < 5
                    for y in range(max(0, top), hy + 1):
                        floor = (y - top) // rows_per_window
                        pane = lit_col and floor % 2 == 1 and y < hy - 1
                        # By day every pane shows; at night only some rooms have the light on.
                        on = pane and (self.night < 0.5 or (h >> (floor % 12)) & 1)
                        buf[y][x] = window if on else wall
            if desert > 0:
                dx = col + off * 0.45
                dune = desert * hy * (0.14 + 0.06 * math.sin(dx * 0.03) + 0.04 * math.sin(dx * 0.011 + 2))
                shade = math.cos(dx * 0.03) * 1.05 + math.cos(dx * 0.011 + 2) * 0.22 > 0
                for y in range(max(0, hy - int(dune)), hy + 1):
                    buf[y][x] = dune_shade if shade else dune_lit
            if forest > 0:
                tx = col + off * 0.6
                spike = 1 - abs((tx * 0.35) % 2 - 1)
                line = hy * (0.03 + 0.015 * math.sin(tx * 0.05)) + spike * hy * 0.03 * (0.6 + 0.4 * math.sin(tx * 0.7))
                for y in range(max(0, hy - int(line * forest)), hy + 1):
                    buf[y][x] = treeline

    def draw_ground(self, buf):
        """Draw the ground from near to far so hill crests hide what lies behind them."""
        ph, hy = self.ph, self.hy
        self.flowers = [self.lit(f) for f in FLOWERS]
        base = self.terrain(self.pos + 1)
        self.ground_ds, self.ground_clips = [], []
        clip = ph  # rows from clip down are already ground
        prev_d, prev_y = 1.0, float(ph)
        d = 1.0
        while d < GROUND_FAR:
            d *= GROUND_STEP
            y = self.ground_y(d, base)
            top = max(0, int(y))
            if top < clip:
                for row in range(top, clip):
                    t = (prev_y - row) / (prev_y - y) if prev_y != y else 1.0
                    buf[row] = self.ground_row(prev_d + (d - prev_d) * max(0.0, min(1.0, t)))
                clip = top
            self.ground_ds.append(d)
            self.ground_clips.append(clip)
            prev_d, prev_y = d, y
        for row in range(hy + 1, clip):  # beyond the farthest sample, flat haze
            buf[row] = self.ground_row(GROUND_FAR)

    def ground_row(self, d):
        """One row of grass and path d units ahead."""
        pw = self.pw
        p = 1 / d
        depth = self.pos + d
        stripe = int(depth / BAND) % 2
        fade = haze_amount(p, 0.35, 0.7)
        grass = self.tone(GRASS[stripe], fade)
        path = self.tone(PATH[stripe], fade)
        edge = self.tone(PATH_EDGE, fade)
        row = [grass] * pw
        center = self.path_center(p)
        half = p * pw * PATH_WIDTH
        left, right = int(center - half), int(center + half) + 1
        lo, hi = max(0, left), min(pw, right)
        if hi > lo:
            row[lo:hi] = [path] * (hi - lo)
        border = max(1, int(half * 0.08))
        for x in list(range(left - border, left)) + list(range(right, right + border)):
            if 0 <= x < pw:
                row[x] = edge
        if fade < 0.6:
            pebble = self.tone(PEBBLE, fade)
            light_tuft = self.tone(GRASS_LIGHT, fade)
            dark_tuft = self.tone(GRASS_DARK, fade)
            grain = int(depth * 14)
            count = int(pw * 0.16 * p + 2)
            for i in range(count):
                h = ((grain * 73856093) ^ (i * 19349663)) * 2654435761 >> 5 & 0xFFFFFF
                x = int(center) + (h % (2 * pw)) - pw
                if not 0 <= x < pw:
                    continue
                if left <= x < right:
                    if h % 7 == 0:
                        row[x] = pebble
                elif h % 53 == 0 and p > 0.3:
                    row[x] = self.flowers[h % 3]
                else:
                    row[x] = light_tuft if h % 2 else dark_tuft
        return row

    def draw_trees(self, buf):
        pw, ph, hy = self.pw, self.ph, self.hy
        visible = [t for t in self.trees if TREE_NEAR < t["z"] - self.pos < TREE_FAR]
        visible.sort(key=lambda t: t["z"], reverse=True)
        for tree in visible:
            d = tree["z"] - self.pos
            p = 1 / d
            base_y = self.ground_y(d)
            limit = min(ph, self.ground_clip_at(d))
            base_x = self.path_center(p) + tree["side"] * p * pw * PATH_WIDTH
            height = p * ph * 0.55 * tree["scale"]
            fade = haze_amount(p)
            lit, mid, dark = (self.tone(c, fade) for c in (LEAF_LIT, LEAF_MID, LEAF_DARK))
            shadow = self.tone(mix(LEAF_DARK, (0, 0, 0), 0.35), fade)
            trunk = self.tone(TRUNK, fade)
            if height < 2.5:
                y, x = int(base_y) - 1, int(base_x)
                if 0 <= y < limit and 0 <= x < pw:
                    buf[y][x] = dark
                continue
            top = base_y - height
            trunk_h = max(1, int(height * 0.13))
            foliage_bottom = base_y - trunk_h
            width = height * 0.42 / self.aspect
            for y in range(max(0, int(top)), min(limit, int(foliage_bottom) + 1)):
                r = (y - top) / max(1e-6, foliage_bottom - top)
                tier_pos = r * 3
                t = tier_pos - min(2, int(tier_pos))
                half = width / 2 * (0.3 + 0.7 * r) * (0.55 + 0.45 * t)
                xl, xr = int(base_x - half), int(base_x + half) + 1
                a, b = int(base_x - half * 0.15), int(base_x + half * 0.35)
                row = buf[y]
                edge_shade = t > 0.85
                for s0, s1, color in ((xl, a, lit), (a, b, mid), (b, xr, dark)):
                    s0, s1 = max(0, s0), min(pw, s1)
                    if s1 > s0:
                        row[s0:s1] = [shadow if edge_shade else color] * (s1 - s0)
            trunk_w = max(1, int(width * 0.1))
            x0 = max(0, int(base_x - trunk_w / 2))
            x1 = min(pw, int(base_x - trunk_w / 2) + trunk_w)
            for y in range(max(0, int(foliage_bottom)), min(limit, int(base_y))):
                if x1 > x0:
                    buf[y][x0:x1] = [trunk] * (x1 - x0)

    def draw_obstacles(self, buf):
        pw, ph, hy = self.pw, self.ph, self.hy
        sky_tint = self.sky_stops[1][1]
        for obstacle in sorted(self.obstacles, key=lambda o: o["z"], reverse=True):
            d = obstacle["z"] - self.pos
            if d <= TREE_NEAR:
                continue
            p = 1 / d
            cy = self.ground_y(d)
            limit = min(ph, self.ground_clip_at(d))
            cx = self.path_center(p) + obstacle["shift"] * p * pw * PATH_WIDTH
            fade = haze_amount(p)
            if obstacle["kind"] == "puddle":
                # Water picks up a bit of the sky color, with a shine on the far edge.
                water = self.tone(mix(PUDDLE_WATER, sky_tint, 0.35), fade)
                shine = self.tone(mix(PUDDLE_SHINE, sky_tint, 0.25), fade)
                rx = p * pw * PATH_WIDTH * 0.75
                ry = max(0.6, rx * 0.22 * self.aspect)
                for y in range(int(cy - ry), int(cy + ry) + 1):
                    if not 0 <= y < limit:
                        continue
                    dy = (y - cy) / ry
                    if abs(dy) > 1:
                        continue
                    half = rx * math.sqrt(1 - dy * dy)
                    for x in range(max(0, int(cx - half)), min(pw, int(cx + half) + 1)):
                        on_shine = dy < -0.2 and -0.6 < (x - cx) / rx < 0.1
                        buf[y][x] = shine if on_shine else water
            else:
                lit = self.tone(ROCK_LIT, fade)
                dark = self.tone(ROCK_DARK, fade)
                rx = p * pw * PATH_WIDTH * 0.45
                height = rx * 1.1 * self.aspect
                for y in range(int(cy - height), int(cy) + 1):
                    if not 0 <= y < limit:
                        continue
                    rel = (cy - y) / max(height, 0.5)
                    half = rx * math.sqrt(max(0.0, 1 - rel * rel))
                    split = cx - half * 0.2
                    for x in range(max(0, int(cx - half)), min(pw, int(cx + half) + 1)):
                        buf[y][x] = lit if x < split else dark

    def blit(self, buf, lines, left, top, sx, sy, paint):
        """Draw a sprite scaled by (sx, sy); paint maps a sprite key to a color or None."""
        pw, ph = self.pw, self.ph
        for ry, line in enumerate(lines):
            y0, y1 = max(0, top + round(ry * sy)), min(ph, top + round((ry + 1) * sy))
            for rx, key in enumerate(line):
                color = paint(key)
                if color is None:
                    continue
                x0, x1 = max(0, left + round(rx * sx)), min(pw, left + round((rx + 1) * sx))
                for y in range(y0, y1):
                    buf[y][x0:x1] = [color] * max(0, x1 - x0)

    def draw_score(self, buf):
        """Big pixel digits in the top-right corner, always visible."""
        sx, sy = self.sprite_sx, self.sprite_sy
        text = str(self.score)
        color = SCORE_COLOR
        if self.score_flash and self.clock < self.score_flash[1]:
            color = self.score_flash[0]
        digit_w = round(4 * sx)
        left = self.pw - len(text) * digit_w - round(3 * sx)
        top = round(2 * sy)
        # Shadow pass first so it never covers a lit pixel of the next digit.
        for offset, paint in ((1, SCORE_SHADOW), (0, color)):
            for i, ch in enumerate(text):
                self.blit(buf, DIGITS[ch], left + i * digit_w + offset, top + offset, sx, sy,
                          lambda key, paint=paint: paint if key == "#" else None)

    def draw_splash(self, buf, bottom, scale):
        color = self.lit(SPLASH)
        for i in range(18):
            angle = math.pi * (0.1 + 0.8 * ((i * 37 + self.frame_seed) % 100) / 100)
            reach = scale * (3 + (i * 13) % 9)
            x = int(self.pw / 2 + math.cos(angle) * reach * 1.6 / self.aspect)
            y = int(bottom - math.sin(angle) * reach)
            if 0 <= x < self.pw and 0 <= y < self.ph:
                buf[y][x] = color

    def draw_hiker(self, buf):
        pw, ph = self.pw, self.ph
        sx, sy = self.sprite_sx, self.sprite_sy
        scale = sy
        if self.jumps_used:
            body, legs = BODY_RUN, LEGS_RUN_FLIGHT
            lift = int(self.jump_y * scale)
        else:
            if self.sprinting:
                cycle = SPRINT_CYCLE
            elif self.running:
                cycle = RUN_CYCLE
            else:
                cycle = WALK_CYCLE
            body, legs, lift_on = cycle[int(self.gait_phase) % 4]
            if self.running:
                # Higher, longer flights the faster the run.
                lift = lift_on * int(scale * (1.5 + 2.5 * (self.kmh - RUN_KMH) / (MAX_KMH - RUN_KMH)))
            else:
                lift = lift_on * max(1, int(scale // 2))
        rows = body + legs
        width = round(len(rows[0]) * sx)
        left = pw // 2 - width // 2
        bottom = ph - 2
        top = bottom - round(len(rows) * sy) + 1 - lift
        if self.clock < self.splash_until:
            self.frame_seed = int(self.clock * 12)
            self.draw_splash(buf, bottom, scale)
        # Soft shadow under the feet; it shrinks while the hiker is in the air.
        sw = width * 0.45 * max(0.3, 1 - 0.03 * lift)
        sh = max(1, int(scale))
        for y in range(bottom - sh + 1, min(ph, bottom + sh + 1)):
            for x in range(int(pw / 2 - sw), int(pw / 2 + sw) + 1):
                if 0 <= x < pw and ((x - pw / 2) / sw) ** 2 + ((y - bottom) / (sh + 0.5)) ** 2 <= 1:
                    buf[y][x] = mix(buf[y][x], (0, 0, 0), 0.3)
        colors = {k: self.lit(c) for k, c in HIKER_COLORS.items()}
        self.blit(buf, rows, left, top, sx, sy, colors.get)

    def draw_balloons(self, buf):
        pw, ph, hy = self.pw, self.ph, self.hy
        sy = self.sprite_sy
        for balloon in sorted(self.balloons, key=lambda b: b["z"], reverse=True):
            d = balloon["z"] - self.pos
            if d <= TREE_NEAR:
                continue
            p = 1 / d
            ground = self.ground_y(d)
            limit = min(ph, self.ground_clip_at(d))
            cx = self.path_center(p)
            # Hovers at double-jump height: above the hiker's head at the hiker's depth.
            altitude = 26 * sy * p
            r = max(1.0, 4.5 * sy * p)
            cy = ground - altitude
            body, shine, shade = (mix(c, self.lit(c), 0.35) for c in BALLOON_COLORS[balloon["info"]["kind"]])
            rx, ry = r / self.aspect * 0.85, r * 1.1
            string = mix((225, 225, 225), self.lit((225, 225, 225)), 0.5)
            # String hanging from the knot, with a slight wave.
            for y in range(int(cy + ry), int(min(ph - 1, ground - altitude * 0.35))):
                x = int(cx + math.sin(y * 0.35 + self.clock * 2) * max(1.0, r * 0.25) / self.aspect)
                if 0 <= x < pw and 0 <= y < limit:
                    buf[y][x] = string
            for y in range(max(0, int(cy - ry)), min(limit, int(cy + ry) + 1)):
                dy = (y - cy) / ry
                if abs(dy) > 1:
                    continue
                half = rx * math.sqrt(1 - dy * dy) * (1 - 0.15 * max(0.0, dy))  # narrower at the bottom
                row = buf[y]
                for x in range(max(0, int(cx - half)), min(pw, int(cx + half) + 1)):
                    dx = (x - cx) / max(rx, 0.5)
                    if dx < -0.15 and dy < -0.25:
                        row[x] = shine
                    elif dx > 0.35 or dy > 0.6:
                        row[x] = shade
                    else:
                        row[x] = body
            knot_y = int(cy + ry)
            if 0 <= knot_y < limit:
                for x in range(int(cx - max(1, r * 0.2)), int(cx + max(1, r * 0.2)) + 1):
                    if 0 <= x < pw:
                        buf[knot_y][x] = shade

    def bubble_lines(self, width):
        """Text lines of the open message, wrapped to width."""
        info = self.bubble
        lines = [("title", f"{info['label']}  -  {info['where']}")]
        if info["title"]:
            lines += [("text", t) for t in textwrap.wrap(info["title"], width)]
        lines.append(("rule", ""))
        for line in info["detail"]:
            lines += [("text", t) for t in textwrap.wrap(line, width) or [""]]
        lines += [("text", ""), ("hint", "space: close and keep walking")]
        return lines

    def hud(self):
        hours = int(self.hour)
        minutes = int((self.hour - hours) * 60)
        gait = "running" if self.running else "walking"
        gait = "paused" if self.bubble else gait
        text = f" {hours:02d}:{minutes:02d}   {self.kmh:2d} km/h {gait}   {self.meters:6.0f} m"
        if self.clock < self.message_until:
            text += f"   {self.message}"
        text += "   -   up/down speed   left/right path   space jump   q quit"
        return text


CHROME = set("─━│┃╭╮╰╯┌┐└┘├┤┬┴┼═║-_=·.•●○◐◑◒◓⏺✻✳*>❯⎿ ")


def safe_text(text):
    """Printable, single-width text, so it lines up inside the message box."""
    out = []
    for ch in text:
        if unicodedata.category(ch).startswith("C"):
            continue
        out.append("?" if unicodedata.east_asian_width(ch) in ("W", "F") else ch)
    return "".join(out)


def clean_lines(text, keep):
    """Last meaningful lines of an agent's screen, without frames and spinners."""
    lines = []
    for raw in text.splitlines():
        raw = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07", "", raw)  # terminal color/title codes
        line = re.sub(r"\s{2,}", "  ", safe_text(raw).strip())
        if line and not set(line) <= CHROME:
            lines.append(line)
    return lines[-keep:]


def herdr_binary():
    """The herdr CLI to poll, or None outside Herdr. Plugin panes get HERDR_BIN_PATH."""
    if os.environ.get("HERDR_ENV") != "1":
        return None
    given = os.environ.get("HERDR_BIN_PATH")
    if given and os.access(given, os.X_OK):
        return given
    return shutil.which("herdr")


class AgentWatcher:
    """Polls Herdr in a background thread for agents that are blocked or done."""

    def __init__(self):
        self.events = {}
        self.details = {}
        self.lock = threading.Lock()
        self.binary = herdr_binary()
        if self.binary:
            threading.Thread(target=self.loop, daemon=True).start()

    def snapshot(self):
        with self.lock:
            return dict(self.events)

    def herdr(self, *args):
        return subprocess.run([self.binary, *args], capture_output=True, text=True, timeout=5).stdout

    def loop(self):
        while True:
            try:
                self.poll()
            except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                pass  # Herdr busy or restarting: keep the last view and try again
            time.sleep(AGENT_POLL_SECONDS)

    def poll(self):
        agents = json.loads(self.herdr("agent", "list"))["result"]["agents"]
        workspaces = {w["workspace_id"]: w.get("label", "")
                      for w in json.loads(self.herdr("workspace", "list"))["result"]["workspaces"]}
        tabs = {t["tab_id"]: t.get("label", "") for t in json.loads(self.herdr("tab", "list"))["result"]["tabs"]}
        events = {}
        for agent in agents:
            status = agent.get("agent_status")
            kind = BALLOON_KINDS.get(status)
            if not kind:
                continue
            # One event per state change, so a new question brings a new balloon.
            key = (agent["pane_id"], status, agent.get("state_change_seq"))
            if key not in self.details:
                # Reading does not mark the agent as seen in Herdr.
                source = "detection" if kind == "red" else "recent-unwrapped"
                screen = self.herdr("agent", "read", agent["pane_id"], "--source", source, "--lines", "60")
                self.details[key] = clean_lines(screen, 10)
            name = agent.get("name") or agent.get("agent") or "agent"
            events[key] = {
                "kind": kind,
                "label": f"{name} needs your attention" if kind == "red" else f"{name} finished",
                "where": " > ".join(x for x in (workspaces.get(agent.get("workspace_id")),
                                                tabs.get(agent.get("tab_id"))) if x),
                "title": safe_text(agent.get("terminal_title_stripped") or ""),
                "detail": self.details[key],
            }
        self.details = {k: v for k, v in self.details.items() if k in events}
        with self.lock:
            self.events = events


class DemoWatcher:
    """Two sample agents for trying the balloons without real Herdr events."""

    def snapshot(self):
        return {
            ("demo", "blocked"): {
                "kind": "red", "label": "api needs your attention", "where": "Shop > Backend",
                "title": "Add the payments webhook",
                "detail": ["Do you want to run: docker compose up -d --build app?",
                           "1. Yes   2. Yes, and don't ask again   3. No, tell Claude what to do"],
            },
            ("demo", "done"): {
                "kind": "blue", "label": "claude finished", "where": "Blog > Frontend",
                "title": "Fix the duplicated newsletter email",
                "detail": ["Fixed the double email: the webhook now ignores repeated events.",
                           "Tests: 42 passed. Next step: subscribe with a test address."],
            },
        }


class Terminal:
    """Raw terminal output: alternate screen, hidden cursor, 24-bit color."""

    def __init__(self):
        self.fd = sys.stdin.fileno()
        self.saved = termios.tcgetattr(self.fd)
        self.fg_cache, self.bg_cache = {}, {}

    def __enter__(self):
        tty.setcbreak(self.fd)
        sys.stdout.write("\x1b[?1049h\x1b[?25l\x1b[2J")
        sys.stdout.flush()
        return self

    def __exit__(self, *exc):
        sys.stdout.write("\x1b[0m\x1b[?25h\x1b[?1049l")
        sys.stdout.flush()
        termios.tcsetattr(self.fd, termios.TCSADRAIN, self.saved)

    def keys(self):
        data = b""
        while select.select([self.fd], [], [], 0)[0]:
            chunk = os.read(self.fd, 64)
            if not chunk:
                break
            data += chunk
        return data

    def fg(self, c):
        code = self.fg_cache.get(c)
        if code is None:
            code = self.fg_cache[c] = f"\x1b[38;2;{c[0]};{c[1]};{c[2]}m"
        return code

    def bg(self, c):
        code = self.bg_cache.get(c)
        if code is None:
            code = self.bg_cache[c] = f"\x1b[48;2;{c[0]};{c[1]};{c[2]}m"
        return code

    def draw(self, buf, cols, rows, hud, scene=None):
        if len(self.fg_cache) > 60000:
            self.fg_cache.clear()
            self.bg_cache.clear()
        out = []
        for cy in range(rows):
            out.append(f"\x1b[{cy + 1};1H")
            top, bottom = buf[2 * cy], buf[2 * cy + 1]
            last_fg = last_bg = None
            for x in range(cols):
                f, b = top[x], bottom[x]
                if f != last_fg:
                    out.append(self.fg(f))
                    last_fg = f
                if b != last_bg:
                    out.append(self.bg(b))
                    last_bg = b
                out.append("▀")
        self.finish(out, cols, rows, hud, scene)

    def finish(self, out, cols, rows, hud, scene):
        """Overlay the message bubble and the status line, then write the frame."""
        if scene is not None and scene.bubble:
            self.draw_bubble(out, scene, cols, rows)
        out.append(f"\x1b[{rows + 1};1H{self.bg(HUD_BG)}{self.fg(HUD_FG)}{hud[: cols - 1]}\x1b[K")
        sys.stdout.write("".join(out))
        sys.stdout.flush()

    def draw_bubble(self, out, scene, cols, rows):
        """Comic-style speech bubble with the caught agent's message."""
        inner = max(20, min(cols - 8, 72))
        lines = scene.bubble_lines(inner)[: max(3, rows - 9)]
        box_w = inner + 4
        left = max(1, (cols - box_w) // 2 + 1)
        top = max(2, (rows - len(lines) - 6) // 3)
        paper, ink = self.bg(BUBBLE_BG), self.fg(BUBBLE_FG)
        title = self.fg(BUBBLE_TITLE[scene.bubble["kind"]])
        out.append(f"\x1b[{top};{left}H{paper}{ink}\u256d{'\u2500' * (box_w - 2)}\u256e")
        for i, (style, text) in enumerate(lines):
            text = text[:inner]
            if style == "title":
                body = f"{title}\x1b[1m{text.ljust(inner)}\x1b[22m{ink}"
            elif style == "rule":
                body = "\u2504" * inner
            elif style == "hint":
                body = f"\x1b[2m{text.ljust(inner)}\x1b[22m"
            else:
                body = text.ljust(inner)
            out.append(f"\x1b[{top + 1 + i};{left}H{paper}{ink}\u2502 {body} \u2502")
        bottom = top + 1 + len(lines)
        out.append(f"\x1b[{bottom};{left}H{paper}{ink}\u2570{'\u2500' * (box_w - 2)}\u256f")
        # Tail pointing down at the hiker.
        tip = cols // 2
        out.append(f"\x1b[{bottom + 1};{tip - 1}H{paper}   \x1b[{bottom + 2};{tip}H{paper} ")

    def draw_fine(self, buf, cols, rows, hud, scene=None):
        """Six pixels per cell (2 wide x 3 tall) using Unicode sextant glyphs.

        A cell can only show two colors, so cells with more are reduced to the
        two most different ones.
        """
        if len(self.fg_cache) > 60000:
            self.fg_cache.clear()
            self.bg_cache.clear()
        out = []
        for cy in range(rows):
            out.append(f"\x1b[{cy + 1};1H")
            r0, r1, r2 = buf[3 * cy], buf[3 * cy + 1], buf[3 * cy + 2]
            last_fg = last_bg = None
            for x in range(cols):
                x2 = 2 * x
                px = (r0[x2], r0[x2 + 1], r1[x2], r1[x2 + 1], r2[x2], r2[x2 + 1])
                back = px[0]
                if px.count(back) == 6:
                    if back != last_bg:
                        out.append(self.bg(back))
                        last_bg = back
                    out.append(" ")
                    continue
                # The second color is the one farthest from the first pixel.
                front = max(px, key=lambda c: abs(c[0] - back[0]) + abs(c[1] - back[1]) + abs(c[2] - back[2]))
                bits = 0
                for i, c in enumerate(px):
                    if c == front or (c != back and
                                      abs(c[0] - front[0]) + abs(c[1] - front[1]) + abs(c[2] - front[2]) <
                                      abs(c[0] - back[0]) + abs(c[1] - back[1]) + abs(c[2] - back[2])):
                        bits |= 1 << i
                if front != last_fg:
                    out.append(self.fg(front))
                    last_fg = front
                if back != last_bg:
                    out.append(self.bg(back))
                    last_bg = back
                out.append(SEXTANTS[bits])
        self.finish(out, cols, rows, hud, scene)


def sextant_glyphs():
    """Glyph for each 6-bit pattern; bit i is pixel i reading left-right, top-down."""
    glyphs = []
    for n in range(64):
        if n == 0:
            glyphs.append(" ")
        elif n == 63:
            glyphs.append("\u2588")
        elif n == 21:
            glyphs.append("\u258c")  # left column: left half block
        elif n == 42:
            glyphs.append("\u2590")  # right column: right half block
        else:
            glyphs.append(chr(0x1FB00 + n - 1 - (n > 21) - (n > 42)))
    return glyphs


SEXTANTS = sextant_glyphs()


def apply_keys(scene, keys):
    scene_actions = {
        b"\x1b[A": scene.faster, b"\x1b[B": scene.slower,
        b"\x1b[C": lambda: scene.steer(1), b"\x1b[D": lambda: scene.steer(-1),
    }
    i = 0
    while i < len(keys):
        seq = keys[i:i + 3]
        if seq in scene_actions:
            scene_actions[seq]()
            i += 3
        else:
            if keys[i:i + 1] == b" ":
                scene.jump()
            i += 1


def load_score():
    """Score kept from the last session; 0 when there is none or it is unreadable."""
    try:
        with open(STATE_FILE) as f:
            score = json.load(f).get("score", 0)
    except (OSError, ValueError, AttributeError):
        return 0
    return score if isinstance(score, int) and score > 0 else 0


def save_score(score):
    """Keep the current streak for the next session (written atomically)."""
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"score": score}, f)
        os.replace(tmp, STATE_FILE)
    except OSError:
        pass  # losing the score must never crash the exit


def parse_options(args):
    """Fine pixels are the default; --normal switches to two pixels per cell."""
    unknown = [a for a in args if a not in ("--normal", "--demo-balloons")]
    if unknown:
        sys.exit(f"forest-walk: unknown option {unknown[0]} (see --help)")
    return {"fine": "--normal" not in args, "demo": "--demo-balloons" in args}


def main():
    args = sys.argv[1:]
    if "-h" in args or "--help" in args:
        print(__doc__.strip())
        return
    if "--version" in args:
        print(f"forest-walk {__version__}")
        return
    options = parse_options(args)
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        sys.exit("forest-walk: needs an interactive terminal")
    scene = Scene()
    scene.score = load_score()
    try:
        watcher = DemoWatcher() if options["demo"] else AgentWatcher()
        run(scene, watcher, fine=options["fine"])
    except KeyboardInterrupt:
        pass
    finally:
        save_score(scene.score)


def run(scene, watcher, fine=False):
    last = time.time()
    with Terminal() as term:
        while True:
            started = time.time()
            dt = min(0.25, started - last)
            last = started
            keys = term.keys()
            if b"q" in keys or b"Q" in keys:
                return
            apply_keys(scene, keys)
            cols, lines = os.get_terminal_size()
            if cols < 40 or lines < 16:
                sys.stdout.write("\x1b[H\x1b[2JMake the pane larger")
                sys.stdout.flush()
                time.sleep(0.2)
                continue
            rows = lines - 1
            if fine:
                if scene.size != (cols * 2, rows * 3):
                    scene.resize(cols * 2, rows * 3, aspect=0.75, per_col=2)
            elif scene.size != (cols, rows * 2):
                scene.resize(cols, rows * 2)
            scene.sync_agents(watcher.snapshot())
            scene.spawn()
            scene.step(dt)
            draw = term.draw_fine if fine else term.draw
            draw(scene.render(), cols, rows, scene.hud(), scene)
            time.sleep(max(0.0, 1 / FPS - (time.time() - started)))


if __name__ == "__main__":
    main()
