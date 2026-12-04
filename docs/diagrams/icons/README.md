# Fabric item icons

Diagram 03 (Fabric item-level architecture) has an icon slot on every Fabric item tile. The official icons are not stored in this repo. To add them:

1. Download the Microsoft Fabric icon set from https://learn.microsoft.com/fabric/fundamentals/icons.
2. Copy the icons listed below into this folder, renamed as shown. SVG is preferred. PNG also works if you change the file names in `ICON_FILES` at the top of `build_diagrams.py`.
3. Run `python build_diagrams.py` from the `docs/diagrams` folder.

| File name in this folder | Fabric item |
|---|---|
| `eventstream.svg` | Eventstream |
| `eventhouse.svg` | Eventhouse |
| `pipeline.svg` | Pipeline |
| `real_time_dashboard.svg` | Real-Time Dashboard |
| `operations_agent.svg` | Operations agent |
| `semantic_model.svg` | Semantic model |
| `fabric_app.svg` | Fabric app |
| `data_agent.svg` | Data agent |
| `lakehouse.svg` | Lakehouse |
| `digital_twin_builder.svg` | Digital twin builder |

A slot whose file is missing shows a grey two-letter placeholder, so the diagram still builds with some or none of the icons.

The script always writes the `.svg` files. It also writes `.png` files when the `cairosvg` package is installed (`pip install cairosvg`).
