#!/usr/bin/env python3
"""
Builds the four architecture diagrams for the Contoso Motors Plant 1 demo.

    python build_diagrams.py

Output: one .svg per diagram in this folder, plus a .png when the optional
package `cairosvg` is installed (pip install cairosvg).

Fabric item icons: the item-level diagram (03) has an icon slot on every Fabric
item tile. Put the official Microsoft Fabric icon files in ./icons using the
file names listed in ICON_FILES below (see icons/README.md) and run the script
again. A slot whose file is missing shows a neutral two-letter placeholder.
"""
import base64
import math
import os
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
ICON_DIR = os.path.join(HERE, "icons")
FONT = "Arial, Helvetica, sans-serif"
MONO = "Consolas, 'Courier New', monospace"

# Text shown under each item type on diagram 03. The defaults describe each item's role.
# Replace them with your own item names if you prefer.
NAMES = {
    "eventstream": "FactorySAES",
    "eventhouse": "PlantEH",
    "twin_pipeline": "Twin load, every 5 min",
    "dashboard": "Live plant status",
    "ops_agent": "Alerts on major issues",
    "dispatch_pipeline": "DispatchTechnician",
    "semantic_model": "Latest status per machine",
    "app": "Built with Rayfin",
    "data_agent": "Questions in plain language",
    "source_lakehouse": "Shortcuts to PlantEH",
    "twin": "Plant ontology",
    "twin_lakehouse": "Twin store (...dtdm)",
}

# Icon slot key -> (file name expected in ./icons, placeholder letters)
ICON_FILES = {
    "eventstream": ("eventstream.svg", "ES"),
    "eventhouse": ("eventhouse.svg", "EH"),
    "pipeline": ("pipeline.svg", "PL"),
    "dashboard": ("real_time_dashboard.svg", "RD"),
    "ops_agent": ("operations_agent.svg", "OA"),
    "semantic_model": ("semantic_model.svg", "SM"),
    "app": ("fabric_app.svg", "AP"),
    "data_agent": ("data_agent.svg", "DA"),
    "lakehouse": ("lakehouse.svg", "LH"),
    "twin": ("digital_twin_builder.svg", "DT"),
}

INK = "#201F1E"
GREY = "#605E5C"
LIGHT = "#C8C6C4"
OPC, SPB, MOD = "#0078D4", "#107C10", "#CA5010"
OPC_T, SPB_T, MOD_T = "#EAF3FB", "#EAF5EA", "#FBEEE6"


def tw(s, size, bold=False, mono=False):
    """Approximate text width in px."""
    return len(s) * size * (0.6 if mono else (0.585 if bold else 0.53))


class Svg:
    def __init__(self, w, h, title, subtitle=""):
        self.w, self.h = w, h
        self.el = []
        self.rect(0, 0, w, h, "#FFFFFF", "none", rx=0)
        self.text(40, 52, title, 26, bold=True)
        if subtitle:
            self.text(40, 78, subtitle, 14, fill=GREY)

    def add(self, s):
        self.el.append(s)

    def rect(self, x, y, w, h, fill="#FFFFFF", stroke=LIGHT, rx=8, sw=1.2, dash=None, opacity=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        o = f' fill-opacity="{opacity}"' if opacity is not None else ""
        self.add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" ry="{rx}" '
                 f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}{o}/>')

    def text(self, x, y, s, size=13, bold=False, fill=INK, anchor="start", mono=False, italic=False):
        fam = MONO if mono else FONT
        wt = ' font-weight="bold"' if bold else ""
        it = ' font-style="italic"' if italic else ""
        self.add(f'<text x="{x:.1f}" y="{y:.1f}" font-family="{fam}" font-size="{size}"{wt}{it} '
                 f'fill="{fill}" text-anchor="{anchor}">{escape(s)}</text>')

    def lines(self, x, y, rows, size=12, lh=None, **kw):
        lh = lh or size * 1.35
        for i, r in enumerate(rows):
            self.text(x, y + i * lh, r, size, **kw)

    def chip(self, x, y, w, h, s, fill, color="#FFFFFF", size=12, bold=True, rx=6, stroke="none", mono=False):
        self.rect(x, y, w, h, fill, stroke, rx=rx, sw=1)
        self.text(x + w / 2, y + h / 2 + size * 0.36, s, size, bold=bold, fill=color, anchor="middle", mono=mono)

    def arrow(self, pts, color=GREY, width=1.8, dash=None, head=True, both=False):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        p = "M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y in pts)
        self.add(f'<path d="{p}" fill="none" stroke="{color}" stroke-width="{width}" '
                 f'stroke-linejoin="round" stroke-linecap="round"{d}/>')
        if head:
            self._head(pts[-2], pts[-1], color, width)
        if both:
            self._head(pts[1], pts[0], color, width)

    def _head(self, a, b, color, width):
        ang = math.atan2(b[1] - a[1], b[0] - a[0])
        L, W = 9 + width * 1.5, 4.2 + width * 0.8
        x, y = b
        p1 = (x - L * math.cos(ang) + W * math.sin(ang), y - L * math.sin(ang) - W * math.cos(ang))
        p2 = (x - L * math.cos(ang) - W * math.sin(ang), y - L * math.sin(ang) + W * math.cos(ang))
        self.add(f'<polygon points="{x:.1f},{y:.1f} {p1[0]:.1f},{p1[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}" fill="{color}"/>')

    def label(self, cx, cy, s, size=11, fill=GREY, bg="#FFFFFF", mono=False, bold=False):
        w = tw(s, size, bold, mono) + 12
        self.rect(cx - w / 2, cy - size * 0.85, w, size * 1.7, bg, "none", rx=4)
        self.text(cx, cy + size * 0.36, s, size, fill=fill, anchor="middle", mono=mono, bold=bold)

    def icon(self, key, x, y, size=44):
        fname, letters = ICON_FILES[key]
        path = os.path.join(ICON_DIR, fname)
        if os.path.isfile(path):
            with open(path, "rb") as f:
                b64 = base64.b64encode(f.read()).decode("ascii")
            mime = "image/png" if fname.lower().endswith(".png") else "image/svg+xml"
            self.add(f'<image x="{x}" y="{y}" width="{size}" height="{size}" href="data:{mime};base64,{b64}"/>')
        else:
            self.rect(x, y, size, size, "#EDEBE9", LIGHT, rx=8, sw=1)
            self.text(x + size / 2, y + size / 2 + 5, letters, 14, bold=True, fill=GREY, anchor="middle")

    def save(self, name):
        body = "\n".join(self.el)
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
               f'viewBox="0 0 {self.w} {self.h}">\n{body}\n</svg>\n')
        out = os.path.join(HERE, name + ".svg")
        with open(out, "w", encoding="utf-8") as f:
            f.write(svg)
        try:
            import cairosvg
            cairosvg.svg2png(bytestring=svg.encode("utf-8"), write_to=os.path.join(HERE, name + ".png"), scale=1.5)
        except ImportError:
            pass
        print("wrote", name)


# ------------------------------------------------------------------------------------------
# 01  Factory assets and protocols
# ------------------------------------------------------------------------------------------
def diagram_assets():
    s = Svg(1700, 890, "Contoso Motors Plant 1: assets and protocols",
            "29 simulated assets in five areas. Colour shows the protocol each asset reports on.")
    top, ph = 120, 300
    areas = [  # key, x, w, title, sub, colour, tint, badge
        ("press", 50, 290, "Press shop", "Area PressShop, line PressLine1", OPC, OPC_T, "OPC UA"),
        ("body", 380, 430, "Body shop", "Area BodyShop, lines WeldCell01 to WeldCell04", OPC, OPC_T, "OPC UA"),
        ("paint", 850, 300, "Paint shop", "Area PaintShop, line PaintLine1", SPB, SPB_T, "Sparkplug B"),
        ("ga", 1330, 320, "General assembly", "Area GeneralAssembly, line GA-Line", SPB, SPB_T, "Sparkplug B"),
    ]
    cx = {}
    for key, x, w, title, sub, col, tint, badge in areas:
        s.rect(x, top, w, ph, tint, col, rx=10, sw=1.8)
        s.text(x + 16, top + 30, title, 17, bold=True)
        s.text(x + 16, top + 50, sub, 11.5, fill=GREY)
        bw = tw(badge, 11.5, True) + 18
        s.chip(x + w - bw - 12, top + 12, bw, 24, badge, col, size=11.5)
        cx[key] = x + w / 2
    # painted body buffer
    s.rect(1190, top + 95, 100, 110, "#FAF9F8", GREY, rx=10, sw=1.2, dash="5 4")
    s.lines(1240, top + 135, ["Painted", "body buffer", "10 slots"], 11.5, anchor="middle", fill=GREY)
    s.text(1240, top + 190, "no sensors", 10.5, anchor="middle", fill=GREY, italic=True)

    # press shop
    for i in range(4):
        x = 66 + i * 67
        s.chip(x, top + 95, 58, 34, f"Press{i + 1}", OPC)
        if i < 3:
            s.arrow([(x + 58, top + 112), (x + 67, top + 112)], OPC, 1.4, head=False)
    s.lines(66, top + 160, ["Tandem stamping presses.", "Tonnage, stroke rate, die,", "motor temperature, pressures."], 11.5, fill=GREY)
    # body shop
    for i in range(4):
        x = 396 + i * 104
        s.rect(x, top + 75, 94, 96, "#FFFFFF", OPC, rx=8, sw=1)
        s.text(x + 47, top + 94, f"WeldCell0{i + 1}", 11.5, bold=True, anchor="middle")
        s.chip(x + 8, top + 104, 36, 28, "R1", OPC, size=11.5)
        s.chip(x + 50, top + 104, 36, 28, "R2", OPC, size=11.5)
        s.text(x + 47, top + 156, "2 robots", 10.5, anchor="middle", fill=GREY)
        if i < 3:
            s.arrow([(x + 94, top + 123), (x + 104, top + 123)], OPC, 1.4, head=False)
    s.lines(396, top + 196, ["Spot-welding robots. AssetId is cell and robot, for example", "WeldCell03-R1. The VIN is assigned here."], 11.5, fill=GREY)
    # paint shop
    s.chip(880, top + 95, 100, 34, "Booth1", SPB)
    s.chip(1020, top + 95, 100, 34, "Oven1", SPB)
    s.arrow([(980, top + 112), (1018, top + 112)], SPB, 1.6)
    s.lines(866, top + 160, ["Paint booth and curing oven.", "Edge node Paint-Edge.", "Reports a value only when it changes."], 11.5, fill=GREY)
    # general assembly
    for i in range(6):
        x = 1346 + (i % 3) * 99
        y = top + 75 + (i // 3) * 44
        s.chip(x, y, 90, 34, f"GA-ST{i + 1}", SPB)
    s.lines(1346, top + 184, ["Six stations in sequence. Edge node GA-Edge.", "GA-ST6 does final inspection (PASS / FAIL)."], 11.5, fill=GREY)

    # topics
    for x, w, topic in ((50, 290, "opcua/json/data/Plant1-PressShop"), (380, 430, "opcua/json/data/Plant1-BodyShop"),
                        (850, 300, "spBv1.0/Plant1/{type}/Paint-Edge/{device}"), (1330, 320, "spBv1.0/Plant1/{type}/GA-Edge/{device}")):
        s.rect(x + 12, top + ph - 52, w - 24, 38, "#FFFFFF", LIGHT, rx=6, sw=1)
        s.text(x + 22, top + ph - 37, "MQTT topic", 9.5, fill=GREY)
        s.text(x + 22, top + ph - 22, topic, 10.5, mono=True)

    # production flow arrows
    fy = top + 150
    s.arrow([(340, fy), (378, fy)], INK, 2.4)
    s.arrow([(810, fy), (848, fy)], INK, 2.4)
    s.arrow([(1150, fy), (1188, fy)], INK, 2.4)
    s.arrow([(1290, fy), (1328, fy)], INK, 2.4)
    s.text(40, top - 12, "Production flow", 12, bold=True, fill=GREY)
    s.arrow([(142, top - 16), (200, top - 16)], INK, 2.4)

    # utilities band
    uy, uh = 610, 190
    s.rect(50, uy, 1600, uh, MOD_T, MOD, rx=10, sw=1.8)
    s.text(66, uy + 30, "Utilities", 17, bold=True)
    s.text(66, uy + 50, "Area Utilities. Polled by gateway GW-UTIL-01 every 5 s.", 11.5, fill=GREY)
    bw = tw("Modbus TCP", 11.5, True) + 18
    s.chip(1650 - bw - 12, uy + 12, bw, 24, "Modbus TCP", MOD, size=11.5)
    groups = [("Compressed air", 470, ["Comp01", "Comp02", "Comp03"]), ("Cooling", 850, ["Chiller1"]),
              ("Energy metering", 1010, ["PM-Press", "PM-BIW", "PM-Paint", "PM-GA", "PM-Utilities"])]
    gcx = {}
    for title, gx, ids in groups:
        gw = len(ids) * 108 + 16
        s.rect(gx, uy + 68, gw, 62, "#FFFFFF", MOD, rx=8, sw=1)
        s.text(gx + 10, uy + 84, title, 11, bold=True, fill=GREY)
        for i, a in enumerate(ids):
            s.chip(gx + 10 + i * 108, uy + 92, 100, 30, a, MOD, size=11.5)
        gcx[title] = gx + gw / 2
    s.rect(62, uy + uh - 50, 420, 38, "#FFFFFF", LIGHT, rx=6, sw=1)
    s.text(72, uy + uh - 35, "MQTT topic", 9.5, fill=GREY)
    s.text(72, uy + uh - 20, "modbus/GW-UTIL-01/{unitId}", 10.5, mono=True)
    s.text(500, uy + uh - 26, "Raw register values. Names, units and scaling are applied in the Eventhouse.", 11.5, fill=GREY)
    s.lines(66, uy + 84, ["3 air compressors on one shared header,", "1 process chiller, 5 power meters."], 11.5, fill=GREY)

    # supply buses
    AIR, COOL, PWR = "#8764B8", "#038387", "#986F0B"
    bottom = top + ph
    ya, yc, yp = 468, 508, 548
    # compressed air: press, body, paint
    xs = [cx["press"] - 40, cx["body"] - 40, cx["paint"] - 40]
    s.arrow([(gcx["Compressed air"], uy + 68), (gcx["Compressed air"], ya)], AIR, 2, head=False)
    s.arrow([(xs[0], ya), (xs[-1], ya)], AIR, 2, head=False)
    for x in xs:
        s.arrow([(x, ya), (x, bottom + 2)], AIR, 2)
    s.label(355, ya, "compressed air", 11.5, fill=AIR, bold=True)
    # cooling: body, paint
    xs = [cx["body"], cx["paint"]]
    s.arrow([(gcx["Cooling"], uy + 68), (gcx["Cooling"], yc)], COOL, 2, head=False)
    s.arrow([(xs[0], yc), (xs[-1], yc)], COOL, 2, head=False)
    for x in xs:
        s.arrow([(x, yc), (x, bottom + 2)], COOL, 2)
    s.label(790, yc, "cooling water", 11.5, fill=COOL, bold=True)
    # energy metering: all four areas
    xs = [cx["press"] + 40, cx["body"] + 40, cx["paint"] + 40, cx["ga"] + 40]
    s.arrow([(gcx["Energy metering"], uy + 68), (gcx["Energy metering"], yp)], PWR, 2, dash="6 4", head=False)
    s.arrow([(xs[0], yp), (xs[-1], yp)], PWR, 2, dash="6 4", head=False)
    for x in xs:
        s.arrow([(x, yp), (x, bottom + 2)], PWR, 2, dash="6 4")
    s.label(1160, yp, "energy metering, one meter per area", 11.5, fill=PWR, bold=True)

    # legend
    ly = 842
    s.text(50, ly + 4, "Protocols", 12, bold=True, fill=GREY)
    lx = 130
    for col, name in ((OPC, "OPC UA PubSub JSON, every 1 s"), (SPB, "Sparkplug B as Ignition JSON, on change"), (MOD, "Modbus TCP raw registers, every 5 s")):
        s.rect(lx, ly - 8, 16, 16, col, "none", rx=3)
        s.text(lx + 24, ly + 4, name, 12)
        lx += tw(name, 12) + 60
    s.text(50, ly + 34, "In the Sparkplug topics, {type} is NBIRTH, DBIRTH, DDATA or DDEATH. PM-Utilities measures the utilities area itself.", 11.5, fill=GREY)
    s.save("01_factory_assets_protocols")


# ------------------------------------------------------------------------------------------
# 02  Simulator architecture
# ------------------------------------------------------------------------------------------
def diagram_simulator():
    s = Svg(1780, 850, "Simulator architecture",
            "One Azure Container Instances group runs the plant simulator and an MQTT broker side by side.")
    AZ, GOLD, GOLD_D = "#0063B1", "#C19C00", "#986F0B"
    # ACR
    s.rect(40, 130, 270, 300, "#F3F9FD", AZ, rx=10, sw=1.6)
    s.text(56, 160, "Azure Container Registry", 15, bold=True)
    s.text(56, 180, "Private image store", 11.5, fill=GREY)
    s.rect(56, 200, 238, 86, "#FFFFFF", LIGHT, rx=8, sw=1)
    s.text(68, 222, "factory-sim:v1", 12.5, bold=True, mono=True)
    s.lines(68, 242, ["Built in the cloud from", "simulator/ with az acr build"], 11, fill=GREY)
    s.rect(56, 298, 238, 86, "#FFFFFF", LIGHT, rx=8, sw=1)
    s.text(68, 320, "eclipse-mosquitto:2", 12.5, bold=True, mono=True)
    s.lines(68, 340, ["Imported once from Docker Hub", "with az acr import"], 11, fill=GREY)
    s.text(56, 412, "Admin user enabled for image pull", 11, fill=GREY, italic=True)

    # deploy steps
    s.rect(40, 470, 270, 290, "#FAF9F8", LIGHT, rx=10, sw=1.2)
    s.text(56, 500, "Build and deploy (Azure CLI)", 14, bold=True)
    steps = [("1", "az acr build", ["builds the simulator image"]),
             ("2", "az acr import", ["copies Mosquitto into the registry"]),
             ("3", "az container create", ["deploys both containers from", "deploy/plant1.yaml"]),
             ("4", "az container stop / start", ["pauses and resumes the group"])]
    y = 534
    for n, cmd, desc in steps:
        s.chip(56, y - 14, 20, 20, n, AZ, size=11)
        s.text(84, y, cmd, 11.5, bold=True, mono=True)
        for d in desc:
            y += 17
            s.text(84, y, d, 11, fill=GREY)
        y += 32

    # ACI group
    gx, gy, gw, gh = 360, 130, 960, 630
    s.rect(gx, gy, gw, gh, "#F3F9FD", AZ, rx=12, sw=1.8)
    s.text(gx + 18, gy + 30, "Azure Container Instances: container group factory-sim", 15, bold=True)
    s.text(gx + 18, gy + 50, "Linux, restart policy Always, public IP with DNS label, TCP port 1883 open", 11.5, fill=GREY)

    # simulator container
    sx, sy, sw_, sh = gx + 20, gy + 70, 540, 540
    s.rect(sx, sy, sw_, sh, "#FFFFFF", GREY, rx=10, sw=1.4)
    s.text(sx + 16, sy + 28, "Container: simulator", 14, bold=True)
    s.text(sx + 16, sy + 46, "factory_sim.py on python:3.12-slim, one process, advances once per second", 11, fill=GREY)
    s.rect(sx + 16, sy + 62, 508, 92, "#FFF8E5", GOLD, rx=8, sw=1.2)
    s.text(sx + 28, sy + 84, "Scenario engine", 13, bold=True)
    s.lines(sx + 28, sy + 104, ["8 failure scenarios. Each has a start time, duration, severity and ramp.",
                                "Started from the SCENARIOS setting at launch or from the sim/control topic.",
                                "Several can run at once."], 11, fill=GREY)
    s.rect(sx + 16, sy + 184, 508, 142, "#F5F5F5", GREY, rx=8, sw=1.2)
    s.text(sx + 28, sy + 206, "Plant model (shared by all three publishers)", 13, bold=True)
    s.lines(sx + 28, sy + 228, ["Vehicle flow: one VIN per 60 s takt through weld, paint, buffer and assembly",
                                "Shift calendar: three shifts with planned breaks that stop the line",
                                "Die changes, andon pulls and robot faults as unplanned events",
                                "Utilities follow line load: air pressure, cooling, power per area",
                                "Final inspection result depends on what happened to each vehicle"], 11, fill=GREY, lh=17)
    s.arrow([(sx + 270, sy + 154), (sx + 270, sy + 182)], GOLD, 2)
    s.label(sx + 372, sy + 169, "changes plant behaviour", 10.5)
    pubs = [(OPC, "OPC UA publisher", ["Presses, weld robots", "PubSub JSON, every 1 s", "value + status + time"]),
            (SPB, "Sparkplug publisher", ["Booth, oven, stations", "Ignition JSON, on change", "births and deaths"]),
            (MOD, "Modbus gateway", ["Compressors, chiller,", "power meters", "raw registers, every 5 s"])]
    for i, (col, title, rows) in enumerate(pubs):
        x = sx + 16 + i * 172
        s.rect(x, sy + 372, 164, 120, "#FFFFFF", col, rx=8, sw=1.8)
        s.rect(x, sy + 372, 164, 30, col, col, rx=8, sw=1)
        s.rect(x, sy + 388, 164, 14, col, "none", rx=0)
        s.text(x + 82, sy + 392, title, 12, bold=True, fill="#FFFFFF", anchor="middle")
        s.lines(x + 12, sy + 426, rows, 11, fill=GREY, lh=17)
        s.arrow([(x + 82, sy + 326), (x + 82, sy + 370)], GREY, 1.8)
    s.label(sx + 184, sy + 349, "plant state", 10.5)
    # collector line under the publishers
    cyp = sy + 514
    for i in range(3):
        x = sx + 16 + i * 172 + 82
        s.arrow([(x, sy + 492), (x, cyp)], INK, 2, head=False)
    s.arrow([(sx + 98, cyp), (sx + sw_ + 70, cyp)], INK, 2, head=False)

    # broker container
    bx, by, bw_, bh = gx + 660, gy + 70, 280, 540
    s.rect(bx, by, bw_, bh, "#FFFFFF", GREY, rx=10, sw=1.4)
    s.text(bx + 16, by + 28, "Container: broker", 14, bold=True)
    s.lines(bx + 16, by + 46, ["Eclipse Mosquitto 2", "Listener 1883, username and password,", "no TLS, no persistence"], 11, fill=GREY)
    # telemetry topics
    s.rect(bx + 12, by + 100, 256, 196, "#FAF9F8", LIGHT, rx=8, sw=1)
    s.text(bx + 24, by + 122, "Telemetry topics (plant data out)", 11.5, bold=True)
    for i, (col, t) in enumerate(((OPC, "opcua/json/data/#"), (SPB, "spBv1.0/Plant1/#"), (MOD, "modbus/GW-UTIL-01/#"))):
        y = by + 134 + i * 50
        s.rect(bx + 24, y, 232, 36, "#FFFFFF", col, rx=6, sw=1.6)
        s.rect(bx + 24, y, 8, 36, col, "none", rx=0)
        s.text(bx + 42, y + 23, t, 11.5, mono=True)
    ty_tel = by + 198
    # control topic
    s.rect(bx + 12, by + 330, 256, 96, "#FFFBEF", GOLD, rx=8, sw=1)
    s.text(bx + 24, by + 352, "Control topic (commands in)", 11.5, bold=True)
    s.rect(bx + 24, by + 364, 232, 36, "#FFFFFF", GOLD, rx=6, sw=1.6)
    s.rect(bx + 24, by + 364, 8, 36, GOLD, "none", rx=0)
    s.text(bx + 42, by + 387, "sim/control", 11.5, mono=True)
    ty_ctl = by + 382
    s.lines(bx + 16, by + 462, ["Both containers share localhost,", "so the simulator connects to", "localhost:1883."], 11, fill=GREY)

    # simulator -> broker (publish)
    xp = sx + sw_ + 70
    s.arrow([(xp, cyp), (xp, ty_tel), (bx + 10, ty_tel)], INK, 2.2)
    s.label(xp, sy + 300, "publish", 10.5, bold=True, fill=INK)
    # broker -> scenario engine (subscribe)
    xc = sx + sw_ + 30
    s.arrow([(bx + 10, ty_ctl), (xc, ty_ctl), (xc, sy + 108), (sx + 526, sy + 108)], GOLD, 2.2)
    s.label(xc, sy + 230, "subscribe", 10.5, bold=True, fill=GOLD_D)

    # clients
    cx0 = 1390
    s.rect(cx0, 150, 350, 250, "#F1FAF1", "#0B6A0B", rx=10, sw=1.6)
    s.text(cx0 + 16, 180, "Microsoft Fabric Eventstream", 15, bold=True)
    s.text(cx0 + 16, 200, "MQTT source", 11.5, fill=GREY)
    s.text(cx0 + 16, 232, "Connects to", 11.5, fill=GREY)
    s.rect(cx0 + 16, 242, 318, 30, "#FFFFFF", LIGHT, rx=6, sw=1)
    s.text(cx0 + 26, 262, "tcp://<dns-label>.<region>.azurecontainer.io:1883", 10, mono=True)
    s.lines(cx0 + 16, 294, ["with the broker username and password.", "Subscribes to the three telemetry topic trees."], 11.5, fill=GREY, lh=18)
    s.lines(cx0 + 16, 360, ["Use one client ID per source. Two sources", "sharing an ID disconnect each other."], 10.5, fill=GREY, italic=True, lh=15)

    s.rect(cx0, 470, 350, 290, "#FAF9F8", GREY, rx=10, sw=1.4)
    s.text(cx0 + 16, 500, "MQTT Explorer", 15, bold=True)
    s.text(cx0 + 16, 520, "Desktop app on the presenter's laptop", 11.5, fill=GREY)
    s.lines(cx0 + 16, 550, ["Watches the live topics and publishes", "scenario commands to sim/control, for example:"], 11.5, fill=GREY, lh=18)
    s.rect(cx0 + 16, 590, 318, 98, "#FFFFFF", LIGHT, rx=6, sw=1)
    s.lines(cx0 + 26, 610, ['{', '  "scenario": "humidity_excursion",', '  "action": "start",', '  "duration_s": 900, "ramp_s": 0', '}'], 10.5, mono=True, lh=16)
    s.text(cx0 + 16, 714, "Stop a scenario with", 11.5, fill=GREY)
    s.text(cx0 + 128, 714, '"action": "stop"', 10.5, mono=True)

    # broker -> clients
    xr = 1355
    s.arrow([(bx + 270, ty_tel), (xr, ty_tel), (xr, 275), (cx0 - 2, 275)], INK, 2.2)
    s.label(xr, 325, "subscribe", 10.5, bold=True, fill=INK)
    s.arrow([(cx0, 640), (xr, 640), (xr, ty_ctl), (bx + 270, ty_ctl)], GOLD, 2.2)
    s.label(xr, 612, "publish", 10.5, bold=True, fill=GOLD_D)
    # image pull
    s.arrow([(310, 280), (358, 280)], AZ, 2.2)
    s.label(334, 262, "pull", 10.5, bold=True, fill=AZ)

    s.text(40, 796, "The simulator only makes outbound connections to the broker. The broker is the single public endpoint (port 1883).", 12, fill=GREY)
    s.text(40, 816, "Traffic is unencrypted, which is acceptable only because every value is synthetic.", 12, fill=GREY)
    s.save("02_simulator_architecture")


# ------------------------------------------------------------------------------------------
# 03  Fabric item-level architecture
# ------------------------------------------------------------------------------------------
FAB = "#117865"


def item(s, x, y, icon, kind, name, w=236, h=84):
    """Fabric item tile: icon slot, item type, item name or role."""
    s.rect(x, y, w, h, "#FFFFFF", FAB, rx=10, sw=1.6)
    s.icon(icon, x + 14, y + (h - 44) / 2)
    s.text(x + 70, y + h / 2 - 4, kind, 13.5, bold=True)
    s.text(x + 70, y + h / 2 + 15, name, 11.5, fill=GREY)


def external(s, x, y, title, sub, w=210, h=84):
    s.rect(x, y, w, h, "#FAF9F8", GREY, rx=10, sw=1.3, dash="6 4")
    s.text(x + 16, y + h / 2 - 4, title, 13.5, bold=True)
    s.text(x + 16, y + h / 2 + 15, sub, 11.5, fill=GREY)


def diagram_fabric():
    s = Svg(2000, 900, "Microsoft Fabric architecture: item level",
            "How the Fabric items connect. Arrows show the direction data moves.")
    W, H = 236, 84
    c0, c1, c2, c3, c4, c5, c6 = 40, 330, 620, 940, 1210, 1480, 1760
    rows = {"A": 150, "B": 280, "C": 410, "D": 540, "E": 700}
    # workspace frame
    s.rect(c1 - 30, 110, c5 + W + 30 - (c1 - 30), 740, "#F5FBF9", FAB, rx=14, sw=1.4, dash="2 5")
    s.text(c1 - 10, 136, "Microsoft Fabric workspace", 13, bold=True, fill=FAB)

    # lane labels
    for key, label in (("A", "Monitor"), ("B", "Act"), ("C", "Build apps"), ("D", "Ask"), ("E", "Model the plant")):
        s.text(c3 - 14, rows[key] - 10 if key != "E" else rows[key] - 10, label, 11, bold=True, fill=FAB)

    # ingestion
    ymid = rows["C"]
    external(s, c0, ymid, "MQTT broker", "Azure Container Instances")
    item(s, c1, ymid, "eventstream", "Eventstream", NAMES["eventstream"])
    # eventhouse (tall)
    ehx, ehy, ehw, ehh = c2, rows["A"], 250, rows["E"] + H - rows["A"]
    s.rect(ehx, ehy, ehw, ehh, "#FFFFFF", FAB, rx=10, sw=2)
    s.icon("eventhouse", ehx + 14, ehy + 16)
    s.text(ehx + 70, ehy + 36, "Eventhouse", 15, bold=True)
    s.text(ehx + 70, ehy + 55, NAMES["eventhouse"], 12, fill=GREY)
    layers = [("#F4E3D3", "#A0522D", "Bronze", "raw messages per protocol"),
              ("#ECECEC", "#7A7A7A", "Silver", "one row per asset, tag, reading"),
              ("#FFF4CE", "#C19C00", "Gold", "latest values, rollups, status"),
              ("#DFF6DD", "#107C10", "Twin tables", "1-minute and vehicle tables")]
    for i, (fill, col, t, d) in enumerate(layers):
        y = ehy + 96 + i * 76
        s.rect(ehx + 16, y, ehw - 32, 62, fill, col, rx=8, sw=1.2)
        s.text(ehx + 28, y + 25, t, 12.5, bold=True)
        s.text(ehx + 28, y + 44, d, 10.5, fill=GREY)
    s.text(ehx + 16, ehy + ehh - 198, "Update policies move bronze to silver.", 10.5, fill=GREY, italic=True)
    s.text(ehx + 16, ehy + ehh - 182, "Materialized views and functions serve gold.", 10.5, fill=GREY, italic=True)
    # twin load pipeline inside the lower part of the eventhouse column
    px, py = ehx + 15, ehy + ehh - 160
    item(s, px, py + 60, "pipeline", "Pipeline", NAMES["twin_pipeline"], w=ehw - 30, h=78)
    s.arrow([(px + 60, py + 60), (px + 60, py + 14)], FAB, 2)
    s.text(px + 72, py + 40, "appends twin tables", 10.5, fill=GREY)

    s.arrow([(c0 + W, ymid + H / 2), (c1 - 2, ymid + H / 2)], INK, 2.2)
    s.label((c0 + W + c1) / 2, ymid + H / 2 - 16, "MQTT", 10.5)
    s.arrow([(c1 + W, ymid + H / 2), (ehx - 2, ymid + H / 2)], INK, 2.2)
    s.label((c1 + W + ehx) / 2, ymid + H / 2 - 16, "3 tables", 10.5)
    s.lines(c1, ymid + H + 20, ["MQTT source, then a SQL operator", "routes each protocol to its own table"], 10.5, fill=GREY)

    ehr = ehx + ehw
    def mid(k):
        return rows[k] + H / 2

    # A: dashboard
    item(s, c3, rows["A"], "dashboard", "Real-Time Dashboard", NAMES["dashboard"])
    s.arrow([(ehr, mid("A")), (c3 - 2, mid("A"))], INK, 2.2)
    s.label((ehr + c3) / 2, mid("A") - 14, "KQL", 10.5)
    s.text(c3 + W + 18, mid("A") - 4, "Live status per area, open issues, data health,", 11.5, fill=GREY)
    s.text(c3 + W + 18, mid("A") + 14, "shift and break status, vehicles passed and failed", 11.5, fill=GREY)

    # B: operations agent -> dispatch pipeline -> email
    item(s, c3, rows["B"], "ops_agent", "Operations agent", NAMES["ops_agent"])
    item(s, c4 + 130, rows["B"], "pipeline", "Pipeline", NAMES["dispatch_pipeline"])
    external(s, c6, rows["B"], "Outlook email", "to the area technician")
    s.arrow([(ehr, mid("B")), (c3 - 2, mid("B"))], INK, 2.2)
    s.label((ehr + c3) / 2, mid("B") - 14, "rule queries", 10.5)
    s.arrow([(c3 + W, mid("B")), (c4 + 128, mid("B"))], INK, 2.2)
    s.label((c3 + W + c4 + 130) / 2, mid("B") - 14, "Teams alert, user approves", 10.5)
    s.arrow([(c4 + 130 + W, mid("B")), (c6 - 2, mid("B"))], INK, 2.2)

    # C: semantic model -> app
    item(s, c3, rows["C"], "semantic_model", "Semantic model", NAMES["semantic_model"])
    item(s, c4 + 130, rows["C"], "app", "Fabric app", NAMES["app"])
    s.arrow([(ehr, mid("C")), (c3 - 2, mid("C"))], INK, 2.2)
    s.label((ehr + c3) / 2, mid("C") - 14, "DirectQuery", 10.5)
    s.arrow([(c3 + W, mid("C")), (c4 + 128, mid("C"))], INK, 2.2)
    s.label((c3 + W + c4 + 130) / 2, mid("C") - 14, "DAX", 10.5)

    # D: data agent
    item(s, c5, rows["D"], "data_agent", "Data agent", NAMES["data_agent"])
    s.arrow([(ehr, mid("D")), (c5 - 2, mid("D"))], INK, 2.2)
    s.label((ehr + c5) / 2, mid("D") - 14, "live questions (KQL)", 10.5)

    # E: source lakehouse -> twin -> twin lakehouse -> data agent
    item(s, c3, rows["E"], "lakehouse", "Lakehouse", NAMES["source_lakehouse"])
    item(s, c4, rows["E"], "twin", "Digital twin builder", NAMES["twin"])
    item(s, c5, rows["E"], "lakehouse", "Lakehouse", NAMES["twin_lakehouse"])
    s.arrow([(ehr, mid("E")), (c3 - 2, mid("E"))], INK, 2.2)
    s.label((ehr + c3) / 2, mid("E") - 14, "OneLake", 10.5)
    s.arrow([(c3 + W, mid("E")), (c4 - 2, mid("E"))], INK, 2.2)
    s.label((c3 + W + c4) / 2, mid("E") - 14, "map", 10.5)
    s.arrow([(c4 + W, mid("E")), (c5 - 2, mid("E"))], INK, 2.2)
    s.label((c4 + W + c5) / 2, mid("E") - 14, "store", 10.5)
    s.arrow([(c5 + W / 2, rows["E"]), (c5 + W / 2, rows["D"] + H + 2)], INK, 2.2)
    s.label(c5 + W / 2, (rows["E"] + rows["D"] + H) / 2, "history and structure (SQL)", 10.5)
    s.lines(c3, rows["E"] + H + 20, ["Shortcuts to the Eventhouse tables that have", "OneLake availability turned on"], 10.5, fill=GREY)
    s.lines(c4, rows["E"] + H + 20, ["Entities for areas, lines, assets and", "vehicles, with their relationships"], 10.5, fill=GREY)
    s.lines(c5, rows["E"] + H + 20, ["Created by the twin. Its dom views", "expose entities and time series"], 10.5, fill=GREY)

    # legend
    ly = 866
    s.rect(40, ly - 12, 22, 16, "#FFFFFF", FAB, rx=4, sw=1.6)
    s.text(70, ly + 1, "Fabric item", 11.5)
    s.rect(160, ly - 12, 22, 16, "#FAF9F8", GREY, rx=4, sw=1.3, dash="4 3")
    s.text(190, ly + 1, "Outside Fabric", 11.5)
    s.save("03_fabric_item_architecture")


# ------------------------------------------------------------------------------------------
# 04  Eventhouse table architecture
# ------------------------------------------------------------------------------------------
BRZ, BRZ_T = "#A0522D", "#F4E3D3"
SLV, SLV_T = "#7A7A7A", "#ECECEC"
GLD, GLD_T = "#C19C00", "#FFF4CE"
FUN, FUN_T = "#0078D4", "#E5F1FB"
DIM, DIM_T = "#8764B8", "#F1E9F7"
TWN, TWN_T = "#107C10", "#DFF6DD"
ONE = "#038387"


def obj(s, x, y, w, h, name, kind, col, tint, note=None, onelake=False, size=12.5):
    """Table, materialized view or function tile. kind: table | mv | fn"""
    s.rect(x, y, w, h, tint, col, rx=(16 if kind == "fn" else 6), sw=1.6)
    if kind == "mv":
        s.rect(x + 4, y + 4, w - 8, h - 8, "none", col, rx=4, sw=0.9)
    s.text(x + 14, y + (25 if note else h / 2 + 4), name, size, bold=True, mono=True)
    if note:
        s.text(x + 14, y + 44, note, 10.5, fill=GREY)
    if onelake:
        s.rect(x + w - 62, y - 9, 56, 18, ONE, "none", rx=9)
        s.text(x + w - 34, y + 4, "OneLake", 9.5, bold=True, fill="#FFFFFF", anchor="middle")


def diagram_eventhouse():
    s = Svg(1740, 1010, "Eventhouse PlantEH: tables, views and functions",
            "Medallion layers inside the KQL database, plus the dimension and twin tables that sit beside them.")
    hy = 130  # column header y
    cols = [(60, 270, "BRONZE", "Raw messages, as received", BRZ), (480, 280, "SILVER", "Typed, one row per reading", SLV),
            (910, 290, "GOLD: materialized views", "Kept up to date as data arrives", GLD),
            (1330, 320, "GOLD: functions", "Computed when queried", FUN)]
    for x, w, t, d, col in cols:
        s.rect(x, hy - 16, 6, 34, col, "none", rx=2)
        s.text(x + 16, hy, t, 13, bold=True)
        s.text(x + 16, hy + 16, d, 11, fill=GREY)

    # bronze
    by = [200, 300, 400]
    obj(s, 60, by[0], 270, 64, "SparkplugEvents", "table", BRZ, BRZ_T, "topic, payload (nested JSON)")
    obj(s, 60, by[1], 270, 64, "OpcUaEvents", "table", BRZ, BRZ_T, "one row per publisher message")
    obj(s, 60, by[2], 270, 64, "ModbusEvents", "table", BRZ, BRZ_T, "one row per gateway poll")
    for y in by:
        s.arrow([(20, y + 32), (58, y + 32)], INK, 2)
    s.text(20, 484, "from the Eventstream, one destination per protocol", 10.5, fill=GREY, italic=True)

    # silver
    sx, sy, sw_, sh = 480, 200, 280, 264
    s.rect(sx, sy, sw_, sh, SLV_T, SLV, rx=6, sw=1.8)
    s.text(sx + 14, sy + 28, "PlantTelemetry", 14, bold=True, mono=True)
    s.lines(sx + 14, sy + 52, ["One row per asset, tag and reading,", "the same shape for all three protocols."], 11, fill=GREY)
    s.lines(sx + 14, sy + 96, ["SourceTs, MsgTs", "Site, Area, Line", "AssetId, AssetType", "Tag, ValueNum, ValueStr", "StatusCode, StatusSymbol", "SourceProtocol"], 11, mono=True, lh=16)
    s.text(sx + 14, sy + 208, "About 15 million rows a day.", 11, fill=GREY)
    s.lines(sx + 14, sy + 230, ["Read directly by the Operations agent."], 10.5, fill=GREY, italic=True)
    for y, fn in zip(by, ("ParseSparkplug()", "ParseOpcUa()", "ParseModbus()")):
        s.arrow([(330, y + 32), (sx - 2, y + 32)], SLV, 2)
        s.label(405, y + 32, fn, 10.5, mono=True, fill=INK)
    s.text(340, 484, "update policy", 10.5, fill=GREY, italic=True)

    # gold materialized views
    gx, gw = 910, 290
    gy = [200, 290, 380, 470]
    obj(s, gx, gy[0], gw, 64, "SparkplugDeviceState", "mv", GLD, GLD_T, "latest birth or death per device")
    obj(s, gx, gy[1], gw, 64, "LatestTagValue", "mv", GLD, GLD_T, "latest reading per asset and tag")
    obj(s, gx, gy[2], gw, 64, "TagStats1m", "mv", GLD, GLD_T, "avg, min, max per minute")
    obj(s, gx, gy[3], gw, 64, "TagStats1h", "mv", GLD, GLD_T, "avg, min, max per hour")
    for y in gy[1:]:
        s.arrow([(sx + sw_, min(y + 32, sy + sh - 20)), (835, min(y + 32, sy + sh - 20)), (835, y + 32), (gx - 2, y + 32)], GLD, 2)
    # sparkplug bronze -> device state, routed above the silver table
    s.arrow([(195, by[0]), (195, 176), (870, 176), (870, gy[0] + 32), (gx - 2, gy[0] + 32)], GLD, 2)
    s.label(560, 176, "birth and death messages only", 10.5)

    # gold functions
    fx, fw = 1330, 320
    fy = [200, 290, 380, 470, 560]
    obj(s, fx, fy[0], fw, 64, "SparkplugDeviceStatus()", "fn", FUN, FUN_T, "device online or offline, and why")
    obj(s, fx, fy[1], fw, 64, "CurrentValues()", "fn", FUN, FUN_T, "every tag with unit, limits, flags")
    obj(s, fx, fy[2], fw, 64, "<AssetType>Latest()  x 8", "fn", FUN, FUN_T, "one row per machine, e.g. PressLatest()")
    obj(s, fx, fy[3], fw, 64, "AssetDataHealth()", "fn", FUN, FUN_T, "is each asset reporting")
    obj(s, fx, fy[4], fw, 64, "PlantShiftStatus()", "fn", FUN, FUN_T, "current shift and planned breaks")
    s.arrow([(gx + gw, gy[0] + 32), (fx - 2, fy[0] + 32)], FUN, 2)
    for y in (fy[1], fy[2], fy[3]):
        s.arrow([(gx + gw, gy[1] + 32), (1265, gy[1] + 32), (1265, y + 32), (fx - 2, y + 32)], FUN, 2)
    s.lines(fx, 650, ["Read by the Real-Time Dashboard, the Data agent", "and the semantic model. The two TagStats views", "are queried directly for trends."], 10.5, fill=GREY, italic=True, lh=15)

    # lower band
    ly = 760
    # twin tables
    s.rect(60, ly - 46, 760, 190, "#F7FCF7", TWN, rx=10, sw=1.2, dash="5 4")
    s.text(76, ly - 22, "TWIN TABLES", 12.5, bold=True)
    s.text(176, ly - 22, "appended every 5 minutes by the twin load pipeline, 1-minute resolution", 11, fill=GREY)
    for d in (10, 5):
        s.rect(80 + d, ly + d, 250, 64, TWN_T, TWN, rx=6, sw=1.2)
    obj(s, 80, ly, 250, 64, "Twin<AssetType>1m  x 8", "table", TWN, TWN_T, "e.g. TwinPress1m", onelake=True)
    obj(s, 366, ly, 206, 64, "VehiclePassage", "table", TWN, TWN_T, "one vehicle at one asset", onelake=True)
    obj(s, 608, ly, 196, 64, "Vehicles", "table", TWN, TWN_T, "finished vehicles, result", onelake=True)
    s.arrow([(572, ly + 32), (606, ly + 32)], TWN, 2)
    s.text(76, ly + 104, "Each table has a <Table>_Next() function that returns the rows not loaded yet.", 10.5, fill=GREY, italic=True)
    s.arrow([(620, sy + sh), (620, ly - 48)], TWN, 2, dash="6 4")
    s.label(620, 640, "pipeline: .set-or-append", 10.5, mono=True, fill=INK)

    # relationship tables
    s.rect(850, ly - 46, 392, 190, "#FAF7FD", DIM, rx=10, sw=1.2, dash="5 4")
    s.text(866, ly - 22, "RELATIONSHIP TABLES", 12.5, bold=True)
    s.text(866, ly - 6, "derived from Assets, for the digital twin", 11, fill=GREY)
    for i, n in enumerate(("PlantHierarchy", "AssetLocation", "AssetSupplies")):
        obj(s, 866 + i * 124, ly + 20, 116, 48, n, "table", DIM, DIM_T, onelake=True, size=10.5)
    s.text(866, ly + 104, "Site, area and line nodes, and what each utility supplies.", 10.5, fill=GREY, italic=True)

    # dimensions
    s.rect(1272, ly - 46, 388, 190, "#FAF7FD", DIM, rx=10, sw=1.2, dash="5 4")
    s.text(1288, ly - 22, "DIMENSIONS", 12.5, bold=True)
    s.text(1288, ly - 6, "small reference tables, replaced as a whole", 11, fill=GREY)
    obj(s, 1288, ly + 20, 92, 48, "Assets", "table", DIM, DIM_T, onelake=True, size=10.5)
    obj(s, 1390, ly + 20, 122, 48, "TagMetadata", "table", DIM, DIM_T, onelake=True, size=10.5)
    obj(s, 1522, ly + 20, 126, 48, "ShiftSchedule", "table", DIM, DIM_T, size=10.5)
    s.text(1288, ly + 104, "Units, limits and names are joined at query time.", 10.5, fill=GREY, italic=True)
    s.arrow([(1288, ly + 44), (1244, ly + 44)], DIM, 2)
    # lookup trunk from the dimensions to every function
    tx = 1695
    s.arrow([(1600, ly - 46), (1600, 736), (tx, 736), (tx, fy[0] + 32)], DIM, 2, dash="6 4", head=False)
    for y in fy:
        s.arrow([(tx, y + 32), (fx + fw + 2, y + 32)], DIM, 2, dash="6 4")
    s.label(tx, 690, "lookup", 10.5)

    # legend
    gy0 = 958
    s.text(60, gy0 + 4, "Shapes", 12, bold=True, fill=GREY)
    s.rect(130, gy0 - 10, 30, 20, "#FFFFFF", GREY, rx=4, sw=1.4)
    s.text(168, gy0 + 4, "table", 11.5)
    s.rect(230, gy0 - 10, 30, 20, "#FFFFFF", GREY, rx=4, sw=1.4)
    s.rect(233, gy0 - 7, 24, 14, "none", GREY, rx=3, sw=0.9)
    s.text(268, gy0 + 4, "materialized view", 11.5)
    s.rect(400, gy0 - 10, 30, 20, "#FFFFFF", GREY, rx=10, sw=1.4)
    s.text(438, gy0 + 4, "function", 11.5)
    s.rect(520, gy0 - 9, 56, 18, ONE, "none", rx=9)
    s.text(548, gy0 + 4, "OneLake", 9.5, bold=True, fill="#FFFFFF", anchor="middle")
    s.text(586, gy0 + 4, "available in OneLake and shortcut into the twin's source Lakehouse", 11.5)
    s.save("04_eventhouse_tables")


if __name__ == "__main__":
    diagram_assets()
    diagram_simulator()
    diagram_fabric()
    diagram_eventhouse()
