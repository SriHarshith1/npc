"""MuJoCo models for the microbot swarm, built from parameters.

Two models so far:

* ``hinge_box``: the P0 warm-up. A fixed box with a lid on a hinge, driven by a
  position actuator.
* ``fold_pair``: the P1/P2 question. Bot A lies flat and is held in place (as if
  latched to the rest of the swarm). Bot B shares an edge with it and folds 180°
  about that edge, ending upside down on top of A.

Units are SI throughout (metres, kilograms, newton-metres, radians).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import mujoco

# MG90S micro servo, from the usual datasheet figures.
MG90S_STALL_TORQUE = 0.1765  # N·m (1.8 kg·cm at 4.8 V)
MG90S_SPEED = math.radians(60) / 0.1  # rad/s (0.1 s per 60° at 4.8 V, no load)


@dataclass(frozen=True)
class BotParams:
    """Physical parameters of one triangular-prism bot."""

    side: float = 0.08  # edge length of the triangle, m
    thickness: float = 0.015  # prism height, m
    mass: float = 0.060  # kg
    stall_torque: float = MG90S_STALL_TORQUE  # N·m the hinge servo can give
    no_load_speed: float = MG90S_SPEED  # rad/s
    friction: float = 0.8  # sliding friction coefficient against the floor
    kp: float = 5.0  # position gain of the hinge servo, N·m/rad

    @property
    def damping(self) -> float:
        """Joint damping that caps the speed at the servo's no-load speed."""
        return self.stall_torque / self.no_load_speed

    @property
    def com_lever(self) -> float:
        """Horizontal distance from the folding edge to the centre of mass when flat.

        For an equilateral triangle this is the inradius, side / (2·√3).
        """
        return self.side / (2 * math.sqrt(3))

    @property
    def static_fold_torque(self) -> float:
        """Peak gravity torque the hinge must hold during a slow fold (bot flat)."""
        return self.mass * 9.81 * self.com_lever


def _triangle_vertices(side: float, thickness: float, sign: int, z0: float) -> str:
    """Vertices of a triangular prism with one edge on the y axis.

    ``sign`` = +1 puts the triangle on the +x side, -1 on the -x side.
    The prism spans z0 .. z0 + thickness.
    """
    apex = sign * side * math.sqrt(3) / 2
    pts = [(0.0, -side / 2), (0.0, side / 2), (apex, 0.0)]
    verts = []
    for z in (z0, z0 + thickness):
        for x, y in pts:
            verts.append(f"{x:.6f} {y:.6f} {z:.6f}")
    return "  ".join(verts)


def fold_pair_xml(p: BotParams = BotParams()) -> str:
    """MJCF for two bots: A fixed, B folding 180° over their shared edge."""
    h = p.thickness
    return f"""
<mujoco model="fold_pair">
  <compiler angle="radian"/>
  <option timestep="0.0005" gravity="0 0 -9.81" integrator="implicitfast"/>
  <asset>
    <mesh name="bot_a" vertex="{_triangle_vertices(p.side, h, -1, 0.0)}"/>
    <mesh name="bot_b" vertex="{_triangle_vertices(p.side, h, +1, -h)}"/>
  </asset>
  <worldbody>
    <geom name="floor" type="plane" size="0.5 0.5 0.01" friction="{p.friction} 0.005 0.0001"/>
    <body name="bot_a" pos="0 0 0">
      <geom name="bot_a" type="mesh" mesh="bot_a" mass="{p.mass}" rgba="0.3 0.5 0.9 1"/>
    </body>
    <!-- B's frame sits on the shared top edge, which is the hinge line. -->
    <body name="bot_b" pos="0 0 {h}">
      <joint name="fold" type="hinge" axis="0 -1 0" range="0 {math.pi}" limited="true"
             damping="{p.damping:.6f}" armature="1e-5"/>
      <geom name="bot_b" type="mesh" mesh="bot_b" mass="{p.mass}"
            friction="{p.friction} 0.005 0.0001" rgba="0.9 0.5 0.3 1"/>
    </body>
  </worldbody>
  <contact>
    <!-- A and B are joined at the hinge; their faces only meet at the very end. -->
    <exclude body1="bot_a" body2="bot_b"/>
  </contact>
  <actuator>
    <position name="fold_servo" joint="fold" kp="{p.kp}" ctrlrange="0 {math.pi}"
              forcelimited="true" forcerange="-{p.stall_torque} {p.stall_torque}"/>
  </actuator>
</mujoco>
"""


FOOT_MASS = 0.008  # kg of the bot's mass that sits in the edge connector (magnet + mount)
FOOT_WIDTH = 0.004  # m, how far the connector reaches in from the edge


def latch_fold_xml(p: BotParams = BotParams(), gap: float = 0.0005) -> str:
    """MJCF for the full P2 sequence: latch, fold, release.

    * Bot A is a free body welded to the world (``anchor``): it stands in for a bot
      latched into the rest of the swarm.
    * Bot B is a free body made of two parts. Its ``foot`` is the edge connector
      (the magnet). Its ``body`` hangs off the foot on the servo hinge.
    * ``latch`` welds B's foot to A. It starts off; switching it on is the magnet
      engaging, switching it off is the release.

    Contact between A and B stays on, so after the release B must rest on A by
    gravity and friction alone. ``gap`` keeps the facing edges from touching at rest.
    """
    h, s = p.thickness, p.side
    body_mass = p.mass - FOOT_MASS
    return f"""
<mujoco model="latch_fold">
  <compiler angle="radian"/>
  <option timestep="0.0005" gravity="0 0 -9.81" integrator="implicitfast" cone="elliptic"/>
  <default><geom friction="{p.friction} 0.005 0.0001" solref="0.004 1"/></default>
  <asset>
    <mesh name="bot_a" vertex="{_triangle_vertices(s, h, -1, 0.0)}"/>
    <mesh name="bot_b" vertex="{_triangle_vertices(s, h, +1, -h)}"/>
  </asset>
  <worldbody>
    <geom name="floor" type="plane" size="0.5 0.5 0.01"/>
    <body name="bot_a" pos="{-gap} 0 0">
      <freejoint name="bot_a"/>
      <geom name="bot_a" type="mesh" mesh="bot_a" mass="{p.mass}" rgba="0.3 0.5 0.9 1"/>
    </body>
    <body name="foot" pos="0 0 {h}">
      <freejoint name="bot_b"/>
      <geom name="foot" type="box" pos="{FOOT_WIDTH / 2} 0 {-h / 2}"
            size="{FOOT_WIDTH / 2} {0.4 * s} {h / 2}" mass="{FOOT_MASS}" rgba="0.2 0.2 0.2 1"/>
      <body name="body">
        <joint name="fold" type="hinge" axis="0 -1 0" range="0 {math.pi}" limited="true"
               damping="{p.damping:.6f}" armature="1e-5"/>
        <geom name="bot_b" type="mesh" mesh="bot_b" mass="{body_mass}" rgba="0.9 0.5 0.3 1"/>
      </body>
    </body>
  </worldbody>
  <contact>
    <!-- The magnet face: the connector sits against A's edge, held by the latch. -->
    <exclude body1="bot_a" body2="foot"/>
  </contact>
  <equality>
    <weld name="anchor" body1="bot_a"/>
    <!-- Stiffer than the default (0.02 s): the default pulls only ~0.4 N near the seat,
         less than floor friction; a small neodymium magnet pulls several N there. -->
    <weld name="latch" body1="foot" body2="bot_a" active="false" solref="0.005 1"/>
  </equality>
  <actuator>
    <position name="fold_servo" joint="fold" kp="{p.kp}" ctrlrange="0 {math.pi}"
              forcelimited="true" forcerange="-{p.stall_torque} {p.stall_torque}"/>
  </actuator>
</mujoco>
"""


def hinge_box_xml(
    size: float = 0.08,
    thickness: float = 0.015,
    lid_mass: float = 0.03,
    stall_torque: float = MG90S_STALL_TORQUE,
    kp: float = 5.0,
) -> str:
    """MJCF for the P0 warm-up: a fixed base box with a hinged lid."""
    half, ht = size / 2, thickness / 2
    return f"""
<mujoco model="hinge_box">
  <compiler angle="radian"/>
  <option timestep="0.0005" integrator="implicitfast"/>
  <worldbody>
    <geom name="floor" type="plane" size="0.5 0.5 0.01"/>
    <geom name="base" type="box" pos="0 0 {ht}" size="{half} {half} {ht}" rgba="0.3 0.5 0.9 1"/>
    <!-- Lid frame sits on the base's back top edge (x = -half), the hinge line. -->
    <body name="lid" pos="{-half} 0 {thickness}">
      <joint name="hinge" type="hinge" axis="0 -1 0" range="0 {math.pi}" limited="true"
             damping="{stall_torque / MG90S_SPEED:.6f}" armature="1e-5"/>
      <geom name="lid" type="box" pos="{half} 0 {ht / 2}" size="{half} {half} {ht / 2}"
            mass="{lid_mass}" rgba="0.9 0.5 0.3 1"/>
    </body>
  </worldbody>
  <contact><exclude body1="world" body2="lid"/></contact>
  <actuator>
    <position name="servo" joint="hinge" kp="{kp}" ctrlrange="0 {math.pi}"
              forcelimited="true" forcerange="-{stall_torque} {stall_torque}"/>
  </actuator>
</mujoco>
"""


def load(xml: str) -> tuple[mujoco.MjModel, mujoco.MjData]:
    model = mujoco.MjModel.from_xml_string(xml)
    return model, mujoco.MjData(model)
