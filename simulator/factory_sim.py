#!/usr/bin/env python3
"""
Contoso Motors - Plant 1 : Manufacturing IoT simulator for Microsoft Fabric RTI demos
=====================================================================================

Simulates one automotive assembly plant and publishes to a single MQTT broker using
three industry-realistic message styles:

  1. OPC UA PubSub JSON  (Press shop + Body-in-white weld robots)
       topic: opcua/json/data/{PublisherId}
  2. Sparkplug B, decoded to JSON the way Ignition / Cirrus Link publishes it
     (Paint shop + General Assembly)
       topic: spBv1.0/{GroupId}/{MsgType}/{EdgeNodeId}[/{DeviceId}]
  3. Modbus TCP gateway output - raw holding registers, no names/units
     (Utilities: compressors, chiller, power meters)
       topic: modbus/{GatewayId}/{UnitId}

A shared plant model ties everything together: vehicles (VINs) flow
Body-in-white -> Paint -> Painted Body Storage -> General Assembly, shifts and
breaks stop the line, compressed air / cooling / energy are driven by line load,
and scripted failure scenarios create cross-source cause-and-effect.

Scenarios can be started at launch (SCENARIOS env var, JSON) or live during a demo
by publishing to the control topic `sim/control`, e.g.
   {"scenario": "humidity_excursion", "action": "start", "duration_s": 900}
   {"scenario": "air_leak", "action": "stop"}

Requires: paho-mqtt >= 2.0   (pip install paho-mqtt)
Set DRY_RUN=1 to print messages to stdout instead of publishing.
"""

import json
import math
import os
import random
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone


# --------------------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------------------
def env(name, default, cast=str):
    v = os.getenv(name)
    if v is None or v == "":
        return default
    if cast is bool:
        return v.strip().lower() in ("1", "true", "yes", "y")
    return cast(v)


CFG = {
    "host": env("MQTT_HOST", "localhost"),
    "port": env("MQTT_PORT", 1883, int),
    "user": env("MQTT_USER", None),
    "password": env("MQTT_PASS", None),
    "tls": env("MQTT_TLS", False, bool),
    "client_id": env("MQTT_CLIENT_ID", "contoso-plant1-sim"),
    "dry_run": env("DRY_RUN", False, bool),
    "dry_run_quiet": env("DRY_RUN_QUIET", False, bool),
    "seed": env("SEED", None, int),
    "group": env("SPB_GROUP", "Plant1"),
    "takt_s": env("TAKT_S", 60, int),               # target seconds per vehicle
    "pbs_slots": env("PBS_SLOTS", 10, int),          # painted body storage buffer (paint->GA lag)
    "opc_interval_s": env("OPC_INTERVAL_S", 1, int),
    "spb_scan_s": env("SPB_SCAN_S", 1, int),
    "modbus_poll_s": env("MODBUS_POLL_S", 5, int),
    "rebirth_every_s": env("REBIRTH_EVERY_S", 1800, int),  # periodic DBIRTH so late subscribers get metadata
    "tz_offset_h": env("PLANT_TZ_OFFSET_H", -5, float),   # plant local time for shifts (EST default)
    "backfill_h": env("BACKFILL_HOURS", 0, float),   # start N hours in the past and catch up fast
    "accel": env("ACCEL", 1.0, float),               # >1 runs faster than real time (after backfill)
    "run_for_s": env("RUN_FOR_S", 0, int),           # 0 = forever (simulated seconds)
    "scenarios": env("SCENARIOS", "{}"),
    "control_topic": env("CONTROL_TOPIC", "sim/control"),
    "log_every_s": env("LOG_EVERY_S", 300, int),
}

if CFG["seed"] is not None:
    random.seed(CFG["seed"])

GOOD, UNCERTAIN, BAD = 0, 0x40000000, 0x80000000
STATUS_SYMBOL = {GOOD: "Good", UNCERTAIN: "Uncertain", BAD: "Bad"}


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def jitter(x, pct):
    return x * (1 + random.gauss(0, pct))


# --------------------------------------------------------------------------------------
# Scenario engine
# --------------------------------------------------------------------------------------
SCENARIO_DEFS = {
    # name: (target, default duration s, ramp-up s, description)
    "tip_wear":            ("WeldCell03 (R1,R2)", 7200, 3600, "Tip dresser skipped; WeldsSinceDress grows, WeldCurrent climbs"),
    "gearbox_degradation": ("WeldCell02-R1 Axis2", 21600, 21600, "Slow rise in Axis2 torque, gearbox temp and noise"),
    "air_leak":            ("Compressed air header / Comp02", 3600, 600, "Header pressure drops, compressors load up, robot air faults"),
    "humidity_excursion":  ("Paint Booth1", 1800, 300, "Booth humidity climbs to ~78 %RH; paint blush rejects appear ~17 takts later"),
    "ga_bottleneck":       ("GA-ST4", 3600, 60, "Station 4 cycle time > takt; upstream Blocked, downstream Starved"),
    "die_imbalance":       ("PressLine1 Press2", 7200, 3600, "Right-corner tonnage drifts above left on one die"),
    "station_offline":     ("GA-ST5 Sparkplug device", 300, 0, "Device sends DDEATH, then DBIRTH when it recovers"),
    "idle_energy_waste":   ("Paint Oven1", 28800, 0, "Oven does not set back during breaks; idle kW stays high"),
}


class Scenarios:
    def __init__(self):
        self.lock = threading.Lock()
        self.active = {}  # name -> dict(start, end, ramp, severity)

    def start(self, name, now_ms, start_in_s=0, duration_s=None, severity=1.0, ramp_s=None):
        if name not in SCENARIO_DEFS:
            print(f"[scenario] unknown scenario '{name}'", flush=True)
            return
        _, d_dur, d_ramp, _ = SCENARIO_DEFS[name]
        dur = d_dur if duration_s is None else duration_s
        start = now_ms + int(start_in_s * 1000)
        with self.lock:
            self.active[name] = {
                "start": start,
                "end": None if dur in (0, None) or dur < 0 else start + int(dur * 1000),
                "ramp": (d_ramp if ramp_s is None else ramp_s) * 1000,
                "severity": float(severity),
            }
        print(f"[scenario] {name} scheduled at {iso(start)} duration={dur}s severity={severity}", flush=True)

    def stop(self, name):
        with self.lock:
            if self.active.pop(name, None):
                print(f"[scenario] {name} stopped", flush=True)

    def level(self, name, now_ms):
        """0..severity: 0 when inactive, ramps linearly to severity over the ramp period."""
        with self.lock:
            s = self.active.get(name)
            if not s or now_ms < s["start"]:
                return 0.0
            if s["end"] is not None and now_ms > s["end"]:
                self.active.pop(name, None)
                print(f"[scenario] {name} ended", flush=True)
                return 0.0
            if s["ramp"] <= 0:
                return s["severity"]
            return s["severity"] * clamp((now_ms - s["start"]) / s["ramp"], 0, 1)

    def on(self, name, now_ms):
        return self.level(name, now_ms) > 0

    def handle_command(self, payload, now_ms):
        try:
            cmd = json.loads(payload)
            name, action = cmd["scenario"], cmd.get("action", "start")
            if action == "stop":
                self.stop(name)
            else:
                self.start(name, now_ms, cmd.get("start_in_s", 0), cmd.get("duration_s"),
                           cmd.get("severity", 1.0), cmd.get("ramp_s"))
        except Exception as e:  # noqa: BLE001
            print(f"[scenario] bad control message {payload!r}: {e}", flush=True)


# --------------------------------------------------------------------------------------
# Shift calendar
# --------------------------------------------------------------------------------------
SHIFTS = [("A", 6), ("B", 14), ("C", 22)]          # local start hour, 8h each
BREAKS = [(120, 15), (240, 30), (360, 15)]          # minutes after shift start, length


def local_dt(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc) + timedelta(hours=CFG["tz_offset_h"])


def shift_info(ms):
    t = local_dt(ms)
    mins = t.hour * 60 + t.minute
    for name, h in SHIFTS:
        start = h * 60
        into = (mins - start) % 1440
        if into < 480:
            on_break = any(b <= into < b + ln for b, ln in BREAKS)
            return name, on_break
    return "A", False


# --------------------------------------------------------------------------------------
# Plant model
# --------------------------------------------------------------------------------------
MODELS = [("SD4E2", "Sedan", 0.55), ("SU5E2", "SUV", 0.35), ("PU6E2", "Pickup", 0.10)]
COLORS = ["Glacier White", "Obsidian Black", "Velocity Red", "Lunar Silver", "Pacific Blue"]
DIES = [("D-HOOD-01", 620), ("D-DOOR-FL", 540), ("D-ROOF-02", 700), ("D-FENDER-R", 480)]
GA_TORQUE_TARGET = {1: 25.0, 2: 45.0, 3: 120.0, 4: 65.0, 5: 140.0, 6: 30.0}  # Nm per station
GA_STATION_CYCLE = {1: 0.86, 2: 0.88, 3: 0.90, 4: 0.92, 5: 0.87, 6: 0.85}   # fraction of takt


class Vehicle:
    _serial = random.randint(100000, 400000)

    def __init__(self):
        Vehicle._serial += 1
        r, acc = random.random(), 0
        for code, name, p in MODELS:
            acc += p
            if r <= acc:
                break
        self.model = name
        self.vin = f"3CM{code}{random.randint(0, 9)}TP{Vehicle._serial:06d}"  # 17 chars
        self.color = random.choice(COLORS)
        self.paint_humidity = None
        self.torque_nok = False
        self.weld_issue = False


class Press:
    def __init__(self, idx):
        self.name = f"Press{idx}"
        self.idx = idx
        self.stroke_count = random.randint(1_000_000, 3_000_000)
        self.motor_temp = 58.0
        self.tonnage = self.t_left = self.t_right = 0.0
        self.stroke_acc = 0.0


class Robot:
    def __init__(self, cell, r):
        self.cell = cell
        self.name = f"{cell}-R{r}"
        self.welds_since_dress = random.randint(0, 150)
        self.tip_dress_count = random.randint(2000, 9000)
        self.weld_current = 10.4
        self.weld_voltage = 1.25
        self.weld_time = 250
        self.axis_torque = [5.0] * 6
        self.gear_temp = [38.0, 38.0]  # axis2, axis3
        self.cycle_time = 0.0
        self.fault_code = 0
        self.fault_until = 0
        self.program = "P100"


class GAStation:
    def __init__(self, n):
        self.n = n
        self.device = f"GA-ST{n}"
        self.state = "Idle"
        self.andon = False
        self.andon_until = 0
        self.good = random.randint(20000, 60000)
        self.reject = random.randint(50, 300)
        self.cycle_time = 0.0
        self.vin = ""
        self.torque_nm = GA_TORQUE_TARGET[n]
        self.torque_angle = 0.0
        self.torque_result = "OK"
        self.insp_result = "PASS"
        self.defect = "NONE"
        self.online = True
        self.offline_until = 0


class Plant:
    def __init__(self, scen):
        self.sc = scen
        self.presses = [Press(i) for i in range(1, 5)]
        self.die_idx = 0
        self.die_since = 0
        self.die_change_until = 0
        self.robots = [Robot(f"WeldCell0{c}", r) for c in range(1, 5) for r in (1, 2)]
        self.stations = {n: GAStation(n) for n in range(1, 7)}
        # VIN positions: 4 weld cells, Booth1, Oven1, PBS buffer, GA ST1..6
        self.biw = [None] * 4
        self.booth = None
        self.oven = None
        self.pbs = [None] * CFG["pbs_slots"]
        self.ga = {n: None for n in range(1, 7)}
        self.takt_acc = 0.0
        self.takt_elapsed = 0.0
        self.line_stop_until = 0
        self.shift, self.on_break = "A", False
        self.line_running = False
        # paint
        self.booth_temp, self.booth_rh, self.airflow, self.downdraft, self.paint_flow = 23.0, 60.0, 0.42, 15.0, 0.0
        self.zone = [150.0, 170.0, 180.0, 175.0]
        self.oven_speed, self.gas_flow = 4.5, 120.0
        # utilities
        self.header_psi = 100.0
        self.comp = [{"psi": 100.0, "amps": 0.0, "load": 0, "hours": random.randint(20000, 60000) * 3600.0,
                      "fault": 0, "temp": 80.0} for _ in range(3)]
        self.chiller = {"supply": 7.0, "ret": 12.0, "status": 1}
        self.meters = {k: {"kw": 0.0, "kwh": float(random.randint(1_000_000, 9_000_000))}
                       for k in ("Press", "BIW", "Paint", "GA", "Utilities")}
        self.finished = 0
        self.cycle_no = 0

    # ---------------------------------------------------------------- one simulated second
    def step(self, now, dt=1.0):
        sc = self.sc
        self.shift, self.on_break = shift_info(now)
        air_low = self.header_psi < 92.0
        line_fault = now < self.line_stop_until
        self.line_running = not self.on_break and not line_fault

        # --- takt / vehicle flow ------------------------------------------------------
        bottleneck = sc.level("ga_bottleneck", now)
        eff_takt = CFG["takt_s"] * (1 + 0.30 * bottleneck)
        advanced = False
        if self.line_running:
            self.takt_acc += dt
            self.takt_elapsed += dt
            if self.takt_acc >= eff_takt:
                self.takt_acc -= eff_takt
                self.advance_line(now, eff_takt)
                self.takt_elapsed = 0.0
                advanced = True

        self.step_press(now, dt)
        self.step_robots(now, dt, air_low, advanced)
        self.step_paint(now, dt)
        self.step_ga(now, dt, eff_takt, bottleneck)
        self.step_utilities(now, dt)

    def advance_line(self, now, eff_takt):
        sc = self.sc
        self.cycle_no += 1
        # GA end -> inspection at ST6
        done = self.ga[6]
        if done:
            st6 = self.stations[6]
            fail_p = 0.012
            defect = "NONE"
            if done.paint_humidity and done.paint_humidity > 70:
                fail_p += 0.45 * clamp((done.paint_humidity - 70) / 8, 0, 1)
                defect = "PAINT_BLUSH"
            if done.torque_nok:
                fail_p, defect = 1.0, "TORQUE_NOK"
            if done.weld_issue and random.random() < 0.5:
                fail_p, defect = 1.0, "WELD_SPLATTER"
            if random.random() < fail_p:
                st6.insp_result = "FAIL"
                st6.defect = defect if defect != "NONE" else random.choice(["TRIM_GAP", "PAINT_DIRT", "WATER_LEAK"])
                st6.reject += 1
            else:
                st6.insp_result, st6.defect = "PASS", "NONE"
            self.finished += 1
        # shift GA
        for n in range(6, 1, -1):
            self.ga[n] = self.ga[n - 1]
        self.ga[1] = self.pbs[-1]
        self.pbs = [self.oven] + self.pbs[:-1]
        self.oven = self.booth
        self.booth = self.biw[-1]
        if self.booth:
            self.booth.paint_humidity = self.booth_rh
        self.biw = [Vehicle()] + self.biw[:-1]
        # per-station cycle results
        for n, st in self.stations.items():
            v = self.ga[n]
            st.vin = v.vin if v else ""
            if not v:
                continue
            base = GA_STATION_CYCLE[n] * CFG["takt_s"]
            if n == 4:
                base *= 1 + 0.38 * sc.level("ga_bottleneck", now)
            st.cycle_time = round(jitter(base, 0.04), 1)
            tgt = GA_TORQUE_TARGET[n]
            st.torque_nm = round(random.gauss(tgt, tgt * 0.015), 2)
            st.torque_angle = round(random.gauss(35 + n * 5, 3), 1)
            nok = abs(st.torque_nm - tgt) > tgt * 0.045 or random.random() < 0.003
            st.torque_result = "NOK" if nok else "OK"
            if nok:
                v.torque_nok = True
                if n != 6:
                    st.reject += 1
            else:
                st.good += 1

    def step_press(self, now, dt):
        sc = self.sc
        if now - self.die_since > 2 * 3600 * 1000 and not self.on_break:
            self.die_idx = (self.die_idx + 1) % len(DIES)
            self.die_since = now
            self.die_change_until = now + 10 * 60 * 1000
        running = not self.on_break and now >= self.die_change_until
        die, nominal = DIES[self.die_idx]
        imb = sc.level("die_imbalance", now)
        for p in self.presses:
            p.rate = round(jitter(12.0, 0.01), 2) if running else 0.0
            p.stroke_acc += p.rate * dt / 60
            strokes = int(p.stroke_acc)
            p.stroke_acc -= strokes
            p.stroke_count += strokes
            if running:
                share = 0.5 + (0.045 * imb if p.idx == 2 else 0) + random.gauss(0, 0.004)
                total = jitter(nominal * (0.9 + 0.05 * p.idx), 0.012)
                p.tonnage = round(total, 1)
                p.t_left = round(total * (1 - share), 1)
                p.t_right = round(total * share, 1)
                p.motor_temp += (66 - p.motor_temp) * 0.002 + random.gauss(0, 0.05)
            else:
                p.tonnage = p.t_left = p.t_right = 0.0
                p.motor_temp += (40 - p.motor_temp) * 0.001
            p.lube = round(jitter(48.0, 0.01), 1)
            p.clutch_air = round(self.header_psi * 0.92 + random.gauss(0, 0.3), 1)
            p.die = die

    def step_robots(self, now, dt, air_low, advanced):
        sc = self.sc
        wear = sc.level("tip_wear", now)
        gb = sc.level("gearbox_degradation", now)
        for r in self.robots:
            active = self.line_running and self.takt_elapsed < 0.8 * CFG["takt_s"] and now >= r.fault_until
            if now >= r.fault_until and r.fault_code:
                r.fault_code = 0
            # air-pressure related faults
            if self.line_running and air_low and r.fault_code == 0 and random.random() < 0.00004 * (92 - self.header_psi):
                r.fault_code = 3101  # Low air pressure at weld gun
                dur = random.randint(60, 240)
                r.fault_until = now + dur * 1000
                self.line_stop_until = max(self.line_stop_until, r.fault_until)
            if active:
                welds = random.choice([0, 1, 1, 1, 2])
                r.welds_since_dress += welds
                dress_limit = 220
                if r.cell == "WeldCell03" and wear > 0:
                    dress_limit = 220 + 2000 * wear  # dresser skipping
                if r.welds_since_dress >= dress_limit:
                    r.welds_since_dress = 0
                    r.tip_dress_count += 1
                # adaptive weld control raises current/time as electrode tips mushroom
                w = 1 - math.exp(-r.welds_since_dress / 800)
                r.weld_current = round(jitter(10.3 + 2.6 * w, 0.008), 3)
                r.weld_voltage = round(jitter(1.28 - 0.09 * w, 0.01), 3)
                r.weld_time = int(jitter(250 + 35 * w, 0.01))
                for a in range(6):
                    base = [35, 55, 48, 22, 18, 12][a]
                    noise = 4 * (1 + (2.5 * gb if (a == 1 and r.name == "WeldCell02-R1") else 0))
                    extra = 14 * gb if (a == 1 and r.name == "WeldCell02-R1") else 0
                    r.axis_torque[a] = round(clamp(base + extra + 10 * math.sin(now / 900 + a) + random.gauss(0, noise), 0, 100), 1)
                tgt2 = 48 + (22 * gb if r.name == "WeldCell02-R1" else 0)
                r.gear_temp[0] += (tgt2 - r.gear_temp[0]) * 0.003 + random.gauss(0, 0.03)
                r.gear_temp[1] += (46 - r.gear_temp[1]) * 0.003 + random.gauss(0, 0.03)
            else:
                r.axis_torque = [round(abs(random.gauss(4, 1)), 1) for _ in range(6)]
                for i in range(2):
                    r.gear_temp[i] += (34 - r.gear_temp[i]) * 0.001
            if advanced:
                r.cycle_time = round(jitter(0.78 * CFG["takt_s"], 0.03), 1)
                if r.cell == "WeldCell03" and r.welds_since_dress > 600:
                    v = self.biw[2]
                    if v:
                        v.weld_issue = True
                veh = self.biw[int(r.cell[-1]) - 1]
                r.program = {"Sedan": "P100", "SUV": "P200", "Pickup": "P300"}[veh.model] if veh else r.program

    def step_paint(self, now, dt):
        sc = self.sc
        h = sc.level("humidity_excursion", now)
        self.booth_temp += (23.0 - self.booth_temp) * 0.01 + random.gauss(0, 0.03)
        target_rh = 60.0 + 18.0 * h
        self.booth_rh += (target_rh - self.booth_rh) * 0.01 + random.gauss(0, 0.08)
        self.airflow = jitter(0.42, 0.02)
        self.downdraft = jitter(15.0, 0.04)
        painting = self.line_running and self.booth is not None and self.takt_elapsed < 0.7 * CFG["takt_s"]
        self.paint_flow = jitter(350, 0.03) if painting else 0.0
        if self.booth and painting:
            self.booth.paint_humidity = max(self.booth.paint_humidity or 0, self.booth_rh)
        setback = self.on_break and not sc.on("idle_energy_waste", now)
        targets = [120, 140, 150, 145] if setback else [150, 170, 180, 175]
        for i in range(4):
            self.zone[i] += (targets[i] - self.zone[i]) * 0.004 + random.gauss(0, 0.08)
        self.gas_flow = jitter(60 if setback else 120, 0.02)
        self.oven_speed = jitter(4.5, 0.005) if self.line_running else 0.0

    def step_ga(self, now, dt, eff_takt, bottleneck):
        sc = self.sc
        # random andon pulls
        for st in self.stations.values():
            if st.andon and now >= st.andon_until:
                st.andon = False
            if self.line_running and not st.andon and random.random() < 1 / 5400:
                st.andon = True
                st.andon_until = now + random.randint(45, 180) * 1000
                self.line_stop_until = max(self.line_stop_until, st.andon_until)
            # Sparkplug connectivity
            forced = st.n == 5 and sc.on("station_offline", now)
            if st.online:
                if forced or (self.line_running and random.random() < 1 / 36000):
                    st.online = False
                    st.offline_until = now + random.randint(20, 60) * 1000
            elif not forced and now >= st.offline_until:
                st.online = True
        for n, st in self.stations.items():
            cyc = GA_STATION_CYCLE[n] * CFG["takt_s"] * (1 + 0.38 * bottleneck if n == 4 else 1)
            if st.andon:
                st.state = "Fault"
            elif self.on_break:
                st.state = "Idle"
            elif not self.line_running:
                st.state = "Blocked" if n < 6 else "Starved"
            elif self.ga[n] is None:
                st.state = "Starved"
            elif self.takt_elapsed < cyc:
                st.state = "Running"
            elif bottleneck > 0 and n < 4:
                st.state = "Blocked"
            elif bottleneck > 0 and n > 4:
                st.state = "Starved"
            else:
                st.state = "Starved"

    def step_utilities(self, now, dt):
        sc = self.sc
        leak = sc.level("air_leak", now)
        demand = (0.55 if self.line_running else 0.20) + 0.35 * leak     # 0..1 of 2 compressors
        comp3_on = demand > 0.75
        target_psi = 100 - 13 * leak + (1.5 if comp3_on else 0)
        self.header_psi += (target_psi - self.header_psi) * 0.02 + random.gauss(0, 0.08)
        loads = [min(demand, 1.0), min(demand + 0.1 * leak, 1.0), max(0, demand - 0.75) * 2]
        for i, c in enumerate(self.comp):
            c["load"] = int(clamp(loads[i] * 100 + random.gauss(0, 1.5), 0, 100))
            c["amps"] = 40 + 3.1 * c["load"] if c["load"] > 0 else 0.0
            c["psi"] = self.header_psi + random.gauss(0.6, 0.2)
            c["temp"] += ((78 + 0.15 * c["load"] + (12 * leak if i == 1 else 0)) - c["temp"]) * 0.01
            if c["load"] > 0:
                c["hours"] += dt
            fault = 0
            if c["temp"] > 95:
                fault |= 0b0001   # high discharge temp
            if c["load"] >= 98:
                fault |= 0b0100   # overload
            c["fault"] = fault
        cool_load = 0.6 if self.line_running else 0.3
        self.chiller["ret"] += ((7 + 7 * cool_load) - self.chiller["ret"]) * 0.01 + random.gauss(0, 0.02)
        self.chiller["supply"] = jitter(7.0, 0.01)
        self.chiller["status"] = 1 | (2 if self.chiller["ret"] > 16 else 0)
        run = self.line_running
        press_run = not self.on_break and now >= self.die_change_until
        oven_full = not self.on_break or sc.on("idle_energy_waste", now)
        kw = {
            "Press": jitter(310 if press_run else 65, 0.03),
            "BIW": jitter(460 if run else 120, 0.03) + (40 * sc.level("tip_wear", now)),
            "Paint": jitter(380 if run else 150, 0.03) + (520 if oven_full else 260),
            "GA": jitter(250 if run else 60, 0.03),
            "Utilities": sum(c["amps"] for c in self.comp) * 0.46 * 1.732 * 0.9 + 85,  # 460 V, PF 0.9 + chiller
        }
        for k, v in kw.items():
            self.meters[k]["kw"] = v
            self.meters[k]["kwh"] += v * dt / 3600


# --------------------------------------------------------------------------------------
# Transport
# --------------------------------------------------------------------------------------
class Transport:
    def __init__(self, scen, clock):
        self.count = 0
        self.bytes = 0
        self.by_prefix = {}
        self.client = None
        self.scen = scen
        self.clock = clock
        if CFG["dry_run"]:
            return
        import paho.mqtt.client as mqtt  # lazy import so DRY_RUN works without paho
        self.mqtt = mqtt
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=CFG["client_id"])
        if CFG["user"]:
            self.client.username_pw_set(CFG["user"], CFG["password"])
        if CFG["tls"]:
            self.client.tls_set()
        self.client.on_connect = self._on_connect
        self.client.on_message = lambda c, u, m: self.scen.handle_command(m.payload.decode(), self.clock())

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        print(f"[mqtt] connected rc={reason_code}", flush=True)
        client.subscribe(CFG["control_topic"], qos=1)

    def will(self, topic, payload):
        if self.client:
            self.client.will_set(topic, json.dumps(payload), qos=1, retain=False)

    def connect(self):
        if not self.client:
            return
        self.client.reconnect_delay_set(1, 30)
        while True:
            try:
                self.client.connect(CFG["host"], CFG["port"], keepalive=30)
                break
            except Exception as e:  # noqa: BLE001
                print(f"[mqtt] connect failed: {e}; retrying in 5s", flush=True)
                time.sleep(5)
        self.client.loop_start()

    def pub(self, topic, payload, qos=0):
        data = json.dumps(payload, separators=(",", ":"))
        self.count += 1
        self.bytes += len(data)
        pfx = topic.split("/")[0]
        self.by_prefix[pfx] = self.by_prefix.get(pfx, 0) + 1
        if self.client:
            info = self.client.publish(topic, data, qos=qos)
            if qos == 0 and info.rc != 0:
                time.sleep(0.05)
        elif not CFG["dry_run_quiet"]:
            print(topic, data)


# --------------------------------------------------------------------------------------
# Publisher 1: OPC UA PubSub JSON (Part 14, non-reversible encoding, simplified)
# --------------------------------------------------------------------------------------
class OpcUaPublisher:
    def __init__(self, plant, tx):
        self.p, self.tx = plant, tx
        self.seq = {}
        self.writers = {}

    def _seq(self, key):
        self.seq[key] = (self.seq.get(key, 0) + 1) % 65536
        return self.seq[key]

    def _writer_id(self, name):
        return self.writers.setdefault(name, 100 + len(self.writers) + 1)

    @staticmethod
    def dv(value, ts, status=GOOD):
        if status == GOOD and random.random() < 0.0004:
            status = random.choice([UNCERTAIN, BAD])
        return {"Value": None if status == BAD else value, "SourceTimestamp": ts,
                "StatusCode": {"Code": status, "Symbol": STATUS_SYMBOL[status]}}

    def _net(self, publisher_id, messages, now):
        return {"MessageId": str(uuid.uuid4()), "MessageType": "ua-data", "PublisherId": publisher_id,
                "Messages": messages}

    def _ds(self, writer_name, payload, now):
        return {"DataSetWriterId": self._writer_id(writer_name), "DataSetWriterName": writer_name,
                "SequenceNumber": self._seq(writer_name), "MetaDataVersion": {"MajorVersion": 1, "MinorVersion": 0},
                "Timestamp": iso(now), "Payload": payload}

    def publish(self, now):
        src = iso(now - random.randint(5, 40))
        dv = self.dv
        # Press shop
        msgs = []
        for pr in self.p.presses:
            payload = {
                "Tonnage": dv(pr.tonnage, src), "TonnageLeft": dv(pr.t_left, src), "TonnageRight": dv(pr.t_right, src),
                "StrokeRate": dv(pr.rate, src), "StrokeCount": dv(pr.stroke_count, src), "DieId": dv(pr.die, src),
                "MainMotorTemp": dv(round(pr.motor_temp, 2), src), "LubePressure": dv(pr.lube, src),
                "ClutchAirPressure": dv(pr.clutch_air, src),
            }
            msgs.append(self._ds(f"PressLine1/{pr.name}", payload, now))
        self.tx.pub("opcua/json/data/Plant1-PressShop", self._net("urn:contoso:plant1:pressshop", msgs, now))
        # Body-in-white
        msgs = []
        for r in self.p.robots:
            vin_idx = int(r.cell[-1]) - 1
            veh = self.p.biw[vin_idx]
            payload = {
                "WeldCurrent": dv(r.weld_current, src), "WeldVoltage": dv(r.weld_voltage, src),
                "WeldTime": dv(r.weld_time, src), "WeldsSinceDress": dv(r.welds_since_dress, src),
                "TipDressCount": dv(r.tip_dress_count, src),
                **{f"Axis{a + 1}MotorTorque": dv(r.axis_torque[a], src) for a in range(6)},
                "Axis2GearboxTemp": dv(round(r.gear_temp[0], 2), src),
                "Axis3GearboxTemp": dv(round(r.gear_temp[1], 2), src),
                "ProgramId": dv(r.program, src), "CycleTime": dv(r.cycle_time, src),
                "FaultCode": dv(r.fault_code, src), "VIN": dv(veh.vin if veh else "", src),
            }
            msgs.append(self._ds(f"BodyShop/{r.cell}/{r.name.split('-')[1]}", payload, now))
        self.tx.pub("opcua/json/data/Plant1-BodyShop", self._net("urn:contoso:plant1:bodyshop", msgs, now))


# --------------------------------------------------------------------------------------
# Publisher 2: Sparkplug B as decoded JSON (Ignition / Cirrus Link style)
# --------------------------------------------------------------------------------------
class SparkplugPublisher:
    # metric: (dataType, unit, deadband)
    BOOTH = {"BoothTemp": ("Float", "degC", 0.1), "BoothHumidity": ("Float", "%RH", 0.3),
             "AirflowVelocity": ("Float", "m/s", 0.01), "DownDraftPressure": ("Float", "Pa", 0.4),
             "PaintFlowRate": ("Float", "cc/min", 5), "CurrentVIN": ("String", None, None)}
    OVEN = {**{f"ZoneTemp{i}": ("Float", "degC", 0.3) for i in range(1, 5)},
            "ConveyorSpeed": ("Float", "m/min", 0.05), "GasFlow": ("Float", "m3/h", 1.5),
            "CurrentVIN": ("String", None, None)}
    STATION = {"State": ("String", None, None), "CycleTime": ("Float", "s", "EVENT"),
               "CurrentVIN": ("String", None, None), "AndonActive": ("Boolean", None, None),
               "GoodCount": ("Int64", None, None), "RejectCount": ("Int64", None, None),
               "Torque/TorqueNm": ("Float", "Nm", "EVENT"), "Torque/TorqueAngle": ("Float", "deg", "EVENT"),
               "Torque/TorqueResult": ("String", None, "EVENT")}
    ST6_EXTRA = {"Inspection/Result": ("String", None, "EVENT"), "Inspection/DefectCode": ("String", None, "EVENT")}

    def __init__(self, plant, tx):
        self.p, self.tx = plant, tx
        self.g = CFG["group"]
        self.edges = {"Paint-Edge": ["Booth1", "Oven1"], "GA-Edge": [f"GA-ST{n}" for n in range(1, 7)]}
        self.seq = {e: 0 for e in self.edges}
        self.bdseq = {e: 0 for e in self.edges}
        self.last = {}        # (device, metric) -> last published value
        self.alive = {}       # device -> bool
        self.last_rebirth = 0
        self.last_cycle = {}  # device -> plant cycle number last published

    def _next(self, edge):
        s = self.seq[edge]
        self.seq[edge] = (s + 1) % 256
        return s

    def _shop(self, edge):
        return "Paint" if edge == "Paint-Edge" else "GA"

    def _schema(self, dev):
        if dev == "Booth1":
            return self.BOOTH
        if dev == "Oven1":
            return self.OVEN
        return {**self.STATION, **(self.ST6_EXTRA if dev == "GA-ST6" else {})}

    def _values(self, dev):
        p = self.p
        if dev == "Booth1":
            return {"BoothTemp": round(p.booth_temp, 2), "BoothHumidity": round(p.booth_rh, 2),
                    "AirflowVelocity": round(p.airflow, 3), "DownDraftPressure": round(p.downdraft, 2),
                    "PaintFlowRate": round(p.paint_flow, 1), "CurrentVIN": p.booth.vin if p.booth else ""}
        if dev == "Oven1":
            return {**{f"ZoneTemp{i + 1}": round(p.zone[i], 2) for i in range(4)},
                    "ConveyorSpeed": round(p.oven_speed, 3), "GasFlow": round(p.gas_flow, 1),
                    "CurrentVIN": p.oven.vin if p.oven else ""}
        st = p.stations[int(dev[-1])]
        v = {"State": st.state, "CycleTime": st.cycle_time, "CurrentVIN": st.vin, "AndonActive": st.andon,
             "GoodCount": st.good, "RejectCount": st.reject, "Torque/TorqueNm": st.torque_nm,
             "Torque/TorqueAngle": st.torque_angle, "Torque/TorqueResult": st.torque_result}
        if dev == "GA-ST6":
            v.update({"Inspection/Result": st.insp_result, "Inspection/DefectCode": st.defect})
        return v

    def _topic_obj(self, edge, mtype, dev=None):
        t = {"namespace": "spBv1.0", "edgeNodeDescriptor": f"{self.g}/{edge}", "groupId": self.g,
             "edgeNodeId": edge, "type": mtype}
        if dev:
            t["deviceId"] = dev
        return t

    def _topic(self, edge, mtype, dev=None):
        return f"spBv1.0/{self.g}/{mtype}/{edge}" + (f"/{dev}" if dev else "")

    def _metric(self, edge, dev, name, value, ts, birth=False):
        dtype, unit, _ = self._schema(dev)[name]
        m = {"name": f"{self._shop(edge)}/{dev}/{name}", "timestamp": ts, "dataType": dtype, "value": value}
        if birth and unit:
            m["properties"] = {"engUnit": {"type": "String", "value": unit}}
        if dtype == "Float" and random.random() < 0.0005:
            m.setdefault("properties", {})["Quality"] = {"type": "Int32", "value": 500}  # Bad (Ignition quality)
        return m

    def _send(self, edge, mtype, dev, metrics, now, extra=None, qos=0):
        payload = {"timestamp": now, "metrics": metrics, "seq": self._next(edge)}
        if extra:
            payload.update(extra)
        self.tx.pub(self._topic(edge, mtype, dev), {"topic": self._topic_obj(edge, mtype, dev), "payload": payload}, qos)

    def ndeath_will(self):
        edge = "GA-Edge"
        return self._topic(edge, "NDEATH"), {"topic": self._topic_obj(edge, "NDEATH"),
                                             "payload": {"timestamp": 0, "metrics": [
                                                 {"name": "bdSeq", "dataType": "Int64", "value": self.bdseq[edge]}]}}

    def birth_all(self, now):
        for edge, devs in self.edges.items():
            self.seq[edge] = 0
            self._send(edge, "NBIRTH", None, [
                {"name": "bdSeq", "timestamp": now, "dataType": "Int64", "value": self.bdseq[edge]},
                {"name": "Node Control/Rebirth", "timestamp": now, "dataType": "Boolean", "value": False},
                {"name": "Properties/Hardware", "timestamp": now, "dataType": "String", "value": "Ignition Edge"},
            ], now, qos=1)
            for d in devs:
                self.dbirth(edge, d, now)
        self.last_rebirth = now

    def dbirth(self, edge, dev, now):
        ts = now - random.randint(5, 30)
        vals = self._values(dev)
        self._send(edge, "DBIRTH", dev, [self._metric(edge, dev, k, v, ts, birth=True) for k, v in vals.items()],
                   now, qos=1)
        for k, v in vals.items():
            self.last[(dev, k)] = v
        self.alive[dev] = True

    def publish(self, now):
        if CFG["rebirth_every_s"] and now - self.last_rebirth >= CFG["rebirth_every_s"] * 1000:
            for edge, devs in self.edges.items():
                for d in devs:
                    if self.alive.get(d):
                        self.dbirth(edge, d, now)
            self.last_rebirth = now
        for edge, devs in self.edges.items():
            for dev in devs:
                online = True
                if dev.startswith("GA-ST"):
                    online = self.p.stations[int(dev[-1])].online
                if not online:
                    if self.alive.get(dev):
                        self._send(edge, "DDEATH", dev, [], now, qos=1)
                        self.alive[dev] = False
                    continue
                if not self.alive.get(dev):
                    self.dbirth(edge, dev, now)
                    continue
                ts = now - random.randint(5, 30)
                changed = []
                schema = self._schema(dev)
                new_cycle = dev.startswith("GA-ST") and self.last_cycle.get(dev) != self.p.cycle_no
                self.last_cycle[dev] = self.p.cycle_no
                for k, v in self._values(dev).items():
                    old = self.last.get((dev, k))
                    db = schema[k][2]
                    if db == "EVENT":  # per-vehicle result tags: publish on every completed cycle
                        send = new_cycle or old is None
                    elif db is None:
                        send = old is None or v != old
                    else:
                        send = old is None or abs(v - old) > db
                    if send:
                        changed.append(self._metric(edge, dev, k, v, ts))
                        self.last[(dev, k)] = v
                if changed:
                    self._send(edge, "DDATA", dev, changed, now)


# --------------------------------------------------------------------------------------
# Publisher 3: Modbus TCP gateway (raw registers)
# --------------------------------------------------------------------------------------
MODBUS_UNITS = {
    1: ("Comp01", "compressor"), 2: ("Comp02", "compressor"), 3: ("Comp03", "compressor"),
    10: ("Chiller1", "chiller"),
    21: ("PM-Press", "meter"), 22: ("PM-BIW", "meter"), 23: ("PM-Paint", "meter"),
    24: ("PM-GA", "meter"), 25: ("PM-Utilities", "meter"),
}
METER_KEY = {21: "Press", 22: "BIW", 23: "Paint", 24: "GA", 25: "Utilities"}

# Published separately as reference data (load into the Eventhouse as a lookup table)
REGISTER_MAP = [
    # deviceType, register, words, tagName, dataType, scale, unit, description
    ("compressor", 40001, 1, "DischargePressure", "UINT16", 0.1, "psi", "Discharge / header pressure"),
    ("compressor", 40002, 1, "MotorCurrent", "UINT16", 0.1, "A", "Main motor current"),
    ("compressor", 40003, 1, "LoadPct", "UINT16", 1, "%", "Compressor load"),
    ("compressor", 40004, 2, "RunHours", "UINT32_BE", 1, "h", "Run hours (hi word 40004, lo word 40005)"),
    ("compressor", 40006, 1, "FaultWord", "BITS16", 1, "", "bit0 HighDischargeTemp, bit2 Overload"),
    ("compressor", 40007, 1, "DischargeTemp", "UINT16", 0.1, "degC", "Discharge air temperature"),
    ("chiller", 40001, 1, "SupplyTemp", "UINT16", 0.1, "degC", "Chilled water supply temperature"),
    ("chiller", 40002, 1, "ReturnTemp", "UINT16", 0.1, "degC", "Chilled water return temperature"),
    ("chiller", 40003, 1, "StatusWord", "BITS16", 1, "", "bit0 Running, bit1 HighReturnTempAlarm"),
    ("meter", 40001, 2, "ActivePower", "UINT32_BE", 0.1, "kW", "Active power (hi 40001, lo 40002)"),
    ("meter", 40003, 2, "Energy", "UINT32_BE", 1, "kWh", "Cumulative energy (hi 40003, lo 40004)"),
]


def u32(v):
    v = int(v) & 0xFFFFFFFF
    return v >> 16, v & 0xFFFF


class ModbusGatewayPublisher:
    def __init__(self, plant, tx, gateway_id="GW-UTIL-01"):
        self.p, self.tx, self.gw = plant, tx, gateway_id

    def registers(self, unit):
        name, kind = MODBUS_UNITS[unit]
        p = self.p
        if kind == "compressor":
            c = p.comp[unit - 1]
            hi, lo = u32(c["hours"] / 3600)
            return {"40001": int(c["psi"] * 10), "40002": int(c["amps"] * 10), "40003": c["load"],
                    "40004": hi, "40005": lo, "40006": c["fault"], "40007": int(c["temp"] * 10)}
        if kind == "chiller":
            return {"40001": int(p.chiller["supply"] * 10), "40002": int(p.chiller["ret"] * 10),
                    "40003": p.chiller["status"]}
        m = p.meters[METER_KEY[unit]]
        k_hi, k_lo = u32(m["kw"] * 10)
        e_hi, e_lo = u32(m["kwh"])
        return {"40001": k_hi, "40002": k_lo, "40003": e_hi, "40004": e_lo}

    def publish(self, now):
        for unit in MODBUS_UNITS:
            poll_ts = now + random.randint(0, 120)
            if random.random() < 0.002:
                payload = {"gatewayId": self.gw, "unitId": unit, "pollTimestamp": iso(poll_ts),
                           "pollStatus": "TIMEOUT", "functionCode": 3, "registers": {}}
            else:
                payload = {"gatewayId": self.gw, "unitId": unit, "pollTimestamp": iso(poll_ts),
                           "pollStatus": "OK", "functionCode": 3, "registers": self.registers(unit)}
            self.tx.pub(f"modbus/{self.gw}/{unit}", payload)


# --------------------------------------------------------------------------------------
# Main loop
# --------------------------------------------------------------------------------------
def main():
    real_start = time.time()
    sim_start_ms = int((real_start - CFG["backfill_h"] * 3600) * 1000)
    sim = {"now": sim_start_ms}
    scen = Scenarios()
    tx = Transport(scen, lambda: sim["now"])
    plant = Plant(scen)
    opc = OpcUaPublisher(plant, tx)
    spb = SparkplugPublisher(plant, tx)
    mb = ModbusGatewayPublisher(plant, tx)

    try:
        for name, args in json.loads(CFG["scenarios"]).items():
            args = args or {}
            scen.start(name, sim_start_ms, args.get("start_in_s", 0), args.get("duration_s"),
                       args.get("severity", 1.0), args.get("ramp_s"))
    except json.JSONDecodeError as e:
        print(f"[config] SCENARIOS is not valid JSON: {e}", flush=True)

    tx.will(*spb.ndeath_will())
    tx.connect()

    # warm up: fill the line with vehicles so every station has a VIN from the start
    plant.die_since = sim_start_ms
    n_positions = 4 + 2 + CFG["pbs_slots"] + 6
    for _ in range(n_positions):
        plant.advance_line(sim_start_ms, CFG["takt_s"])
    plant.step(sim_start_ms)

    spb.birth_all(sim["now"])
    print(f"[sim] start={iso(sim_start_ms)} backfill={CFG['backfill_h']}h takt={CFG['takt_s']}s "
          f"broker={'DRY_RUN' if CFG['dry_run'] else CFG['host']}:{CFG['port']}", flush=True)

    tick = 0
    wall_anchor = None
    while True:
        now = sim["now"]
        plant.step(now)
        if tick % CFG["opc_interval_s"] == 0:
            opc.publish(now)
        if tick % CFG["spb_scan_s"] == 0:
            spb.publish(now)
        if tick % CFG["modbus_poll_s"] == 0:
            mb.publish(now)
        if CFG["log_every_s"] and tick % CFG["log_every_s"] == 0:
            active = [k for k in SCENARIO_DEFS if scen.on(k, now)]
            print(f"[sim] {iso(now)} shift={plant.shift} break={plant.on_break} running={plant.line_running} "
                  f"vehicles={plant.finished} header={plant.header_psi:.1f}psi rh={plant.booth_rh:.1f} "
                  f"msgs={tx.count} scenarios={active}", flush=True)

        tick += 1
        sim["now"] = now + 1000
        if CFG["run_for_s"] and tick >= CFG["run_for_s"]:
            break
        if CFG["dry_run"] and CFG["dry_run_quiet"]:
            continue
        # pacing: catch up as fast as possible during backfill, then run at ACCEL x real time
        if CFG["backfill_h"] > 0 and wall_anchor is None and sim["now"] / 1000 < time.time():
            continue
        if wall_anchor is None:
            wall_anchor = (time.time(), sim["now"])
            if CFG["backfill_h"] > 0:
                print(f"[sim] caught up to real time at {iso(sim['now'])}; running at {CFG['accel']}x", flush=True)
        target = wall_anchor[0] + (sim["now"] - wall_anchor[1]) / 1000 / CFG["accel"]
        time.sleep(max(0, target - time.time()))

    print(f"[sim] done. messages={tx.count} bytes={tx.bytes} by_source={tx.by_prefix}", flush=True)
    if tx.client:
        tx.client.loop_stop()
        tx.client.disconnect()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--register-map":
        import csv
        w = csv.writer(sys.stdout)
        w.writerow(["deviceType", "unitIds", "register", "words", "tagName", "dataType", "scale", "unit", "description"])
        for row in REGISTER_MAP:
            units = ";".join(str(u) for u, (_, k) in MODBUS_UNITS.items() if k == row[0])
            w.writerow([row[0], units, *row[1:]])
        sys.exit(0)
    main()
