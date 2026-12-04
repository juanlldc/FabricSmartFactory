# Contoso Motors Plant 1: real-time manufacturing on Microsoft Fabric

This project is an end-to-end demo of monitoring a factory in real time with Microsoft Fabric. A simulated automotive plant publishes sensor data in the three formats most common on real shop floors: OPC UA, Sparkplug B and Modbus TCP. Fabric ingests all three through one stream, turns them into a single clean model, and puts that model to work in a live dashboard, a digital twin, two AI agents and a custom app.

The plant, its data and the company name are fictional. Every value is synthetic.

> **Demo-only security warning:** MQTT traffic on port 1883 is not protected by TLS. Network observers can intercept broker usernames, passwords, telemetry, and control messages. Synthetic data does not protect credentials. Use unique, disposable demo credentials, restrict network access, and enable TLS before any non-demo use. Do not send real data or reuse production credentials.

**What the demo shows**

- **Mixed industrial protocols in one pipeline.** Three very different message formats land in one Eventhouse and end up in one table with one shape.
- **Live operations.** A Real-Time Dashboard shows the status of every area, open issues, data health, and vehicles passed and failed.
- **A model of the plant.** A digital twin holds areas, lines, assets and vehicles, and the relationships between them.
- **Questions in plain language.** A data agent answers from live data and from the twin's history.
- **Action on major issues.** An operations agent watches the data, alerts in Teams, and can dispatch a technician by email once a person approves.
- **Failure scenarios on demand.** Eight scripted problems can be started with one message, so each part of the solution can be shown reacting.

## Architecture

### Factory assets and protocols

29 assets in five areas. Production flows from the press shop to general assembly. Utilities supply the areas.

![Factory assets and protocols](docs/diagrams/01_factory_assets_protocols.png)

### Simulator

The simulator and an MQTT broker run side by side in Azure Container Instances. Fabric and MQTT Explorer connect to the broker.

![Simulator architecture](docs/diagrams/02_simulator_architecture.png)

### Fabric items

How the Fabric items connect, from ingestion to the dashboard, agents, app and twin.

![Fabric item-level architecture](docs/diagrams/03_fabric_item_architecture.png)

### Eventhouse

The tables, materialized views and functions inside the Eventhouse.

![Eventhouse tables](docs/diagrams/04_eventhouse_tables.png)

## Repository layout

```text
README.md                    this file
docs/
  Contoso_Plant1_IoT_Data_Reference.pdf   every message format, tag, register and scenario
  diagrams/                  the four diagrams (SVG and PNG) and the script that builds them
simulator/                   simulator image, Azure deployment file and deployment guide
<Fabric workspace folders>   Fabric items, synced by Fabric Git integration
```

## Components

### 1. Factory simulator (Azure)

A single Python process (`factory_sim.py`) simulates one plant and publishes to an MQTT broker. It runs in Azure Container Instances next to the broker (Eclipse Mosquitto). Deployment steps are in [simulator/README.md](simulator/README.md).

**The plant.** 29 assets of 8 types:

| Area | Assets | Protocol | How it reports |
|---|---|---|---|
| Press shop | 4 stamping presses | OPC UA PubSub JSON | Every tag, every second |
| Body shop | 8 spot-welding robots in 4 cells | OPC UA PubSub JSON | Every tag, every second |
| Paint shop | 1 paint booth, 1 curing oven | Sparkplug B, in the JSON form Ignition publishes | Only when a value changes |
| General assembly | 6 stations, the last one does final inspection | Sparkplug B, same form | Only when a value changes |
| Utilities | 3 air compressors, 1 chiller, 5 power meters | Modbus TCP through a gateway | Raw register values, every 5 seconds |

**One shared plant model.** The three publishers describe the same plant, so the data is consistent across protocols:

- **Vehicles.** A new body starts every 60 seconds and gets a VIN in the body shop. It then moves through paint, a 10-slot buffer and the six assembly stations, so a paint problem shows up at final inspection about 18 minutes later.
- **Shifts and stops.** Three shifts with planned breaks stop the line. Die changes, andon pulls and robot faults stop it at other times.
- **Utilities follow production.** Air pressure, cooling and power per area change with line activity.
- **Realistic imperfections.** Occasional bad-quality readings, Modbus poll timeouts and devices dropping offline.

**Volume.** About 20,000 MQTT messages an hour.

**Scenarios.** Eight failure scenarios can be started while the simulator runs. See [Running the demo](#running-the-demo).

### 2. Eventstream

One schema-aware Eventstream (`FactorySAES`) brings the broker's data into Fabric.

- **Source.** An MQTT source connects to the broker and subscribes to the three topic trees: `opcua/#`, `spBv1.0/#` and `modbus/#`.
- **Routing.** A SQL operator sends each protocol to its own output. It tells the formats apart by a field that only one of them has. For example, OPC UA messages have `MessageType = 'ua-data'`.
- **Destinations.** Three Eventhouse destinations, one bronze table per protocol.

Notes:

- **Why SQL.** The MQTT topic is not available as a field inside the Eventstream, and the three formats share no common field, so routing uses the payload.
- **Table columns.** A destination that follows an operator writes the event's top-level fields as columns. The bronze tables are shaped to match, with nested parts kept as `dynamic`.
- **Client IDs.** Each MQTT source needs its own client ID. Two connections sharing one disconnect each other, and the data then arrives late or not at all.

### 3. Eventhouse

The Eventhouse `PlantEH` holds one KQL database organized in medallion layers. The diagram above shows every object.

| Layer | What it holds | Built with | Example |
|---|---|---|---|
| Bronze | Raw messages, one table per protocol | Eventstream destinations | `OpcUaEvents` |
| Silver | One row per asset, tag and reading, the same shape for all protocols | One update policy with a parsing function per protocol | `PlantTelemetry` |
| Gold, stored | Latest value per tag, device connection state, 1-minute and 1-hour rollups | Materialized views | `LatestTagValue` |
| Gold, computed | Current status with units, limits and flags | Functions | `PressLatest()` |
| Dimensions | Assets, tag metadata, shift calendar | Small tables, replaced as a whole | `TagMetadata` |
| Twin tables | 1-minute tables per asset type, vehicle passages, finished vehicles | Scheduled pipeline | `TwinPress1m` |

How the layers work:

- **Silver is a narrow, historian-style table.** The tag name is a value, not a column, so presses and compressors share one table. Silver takes in about 15 million rows a day.
- **Parsing differs per protocol.** OPC UA messages are flattened from nested arrays. Sparkplug metrics are unpacked per device. Modbus registers are decoded with a register map into named, scaled values.
- **Limits live in one place.** `TagMetadata` holds the unit and the low and high limit of every tag. Functions join it at query time, so a changed limit applies everywhere at once.
- **Status functions come in two kinds.** `CurrentValues()` returns one row per tag. The eight `<AssetType>Latest()` functions return one row per machine with typed columns and a list of out-of-range tags.
- **Data health is separate from process health.** `AssetDataHealth()` reports assets that have stopped sending data. Sparkplug devices are judged by their birth and death messages, because a value that has not changed is not a fault.

Notes:

- **Modbus register map.** It is written inside the Modbus parsing function. An update policy cannot read other tables while its source table uses streaming ingestion.
- **Text timestamps.** `Vehicles` and `VehiclePassage` carry their timestamps a second time as text columns. Date-time properties arrived empty in the digital twin, and text properties did not.

### 4. Twin load pipeline

A pipeline runs every 5 minutes and appends new rows to the ten twin tables. A ForEach activity walks the table names in order, and one KQL activity runs `.set-or-append <Table> <| <Table>_Next()` for each. Every `_Next()` function returns only the rows not loaded yet, so a repeated run adds nothing.

- **1-minute tables.** One wide row per asset per minute: average, minimum and maximum for measurements, the last value for states, and the maximum for counters and alarms.
- **Vehicle tables.** `VehiclePassage` has one row per vehicle per asset, with the conditions while the vehicle was there. `Vehicles` has one row per finished vehicle with its inspection result.

The ForEach must stay sequential, with `VehiclePassage` before `Vehicles`, and the pipeline needs a single schedule. Overlapping runs can load the same rows twice.

### 5. Real-Time Dashboard

The dashboard queries the Eventhouse directly, mostly through the gold functions, and refreshes automatically. It has four groups of tiles:

- **Area status.** One tile per production step and utility. Each shows OK, a process issue (a value outside its limits) or a data issue (an asset not reporting).
- **Issues.** A list of every tag outside its limits, and a count.
- **Shift and production.** Whether the plant is producing or on a planned break, time to the next break, and vehicles passed and failed today with failure reasons.
- **Data health.** Time since the last message per protocol, and a list of assets with data problems.

### 6. Digital twin

Three items model the plant as connected things.

- **Source Lakehouse.** Shortcuts to the Eventhouse tables that have OneLake availability turned on: the dimensions, the relationship tables and the twin tables.
- **Digital twin builder (preview).** An ontology with entity types for the site, areas, lines, the eight asset types and vehicles. Asset entities get their properties from `Assets` and their time series from the 1-minute tables. Relationships connect them, for example `Line contains Press`.
- **Twin Lakehouse.** Created by the twin item, with a name ending in `dtdm`. Its SQL endpoint exposes the twin as views: one for properties and one for time series per entity type, plus one for all relationships.

Notes:

- **Link entities.** Relationships are one-to-many, so two many-to-many facts are modeled as entities of their own: which utility supplies which area, and which vehicle passed through which asset.
- **Runs.** Mappings and relationships only take effect when they are run. The ones that involve vehicles need a schedule, because new vehicles arrive all day.
- **Freshness.** The twin trails the live plant, because of the 5-minute pipeline, the OneLake copy and the mapping schedule. It is for structure and history, not for current status.

### 7. Data agent

The data agent answers questions in plain language from two sources:

| Source | Used for | Example question |
|---|---|---|
| Eventhouse `PlantEH` (KQL) | Anything about now or today, and trends of a single asset | "What is out of range right now?" |
| Twin Lakehouse (SQL) | Plant structure, vehicle journeys and history | "Which areas does Comp02 supply?" |

It is configured to answer only from query results. It does not state causes, forecast or recommend actions, and it reports missing data as missing.

Configuration is spread over four places: agent instructions, short instructions per source, example queries per source, and a description per selected object. Source instructions are limited to 1,024 characters, so the reference detail sits in the agent instructions.

### 8. Operations agent and technician dispatch

The operations agent monitors the silver table and sends a Teams message when a major problem starts.

- **Rules.** Nine rules, each comparing the latest reading of one tag with a fixed threshold. For example, paint booth humidity above 75 %RH.
- **Major, not minor.** Each threshold sits beyond the limit the dashboard uses. A value just outside its normal range shows on the dashboard but does not alert. Andon pulls and single faults have no rule.
- **Action.** With each alert the agent recommends `DispatchTechnician`. When the recipient approves it in Teams, a pipeline emails the technician for that area.

The `DispatchTechnician` pipeline takes four parameters from the alert (`Area`, `AssetId`, `Tag`, `Value`). A Switch activity on `Area` picks the recipient, and an Office 365 Outlook activity sends the email. Areas without their own case go to a default address.

Notes:

- **Tables only.** The agent reads tables, not functions or materialized views, and it could not compute averages or look up limits. That is why its rules use single readings and fixed numbers.
- **Check interval.** It evaluates its rules every 5 minutes.
- **Data issues.** A silent asset produces no rows, so the agent's rules cannot see it. Data issues are shown on the dashboard.

### 9. Semantic model and Fabric app

A custom app shows the live status of each machine.

- **Semantic model.** A DirectQuery model on the Eventhouse with one table per `<AssetType>Latest()` function, so every query returns current data.
- **Fabric app.** Built with Rayfin. It queries the model with DAX through the semantic model connector, as the signed-in user.

The app goes through a semantic model because a new Eventhouse connector could not be added to a Rayfin app in this workspace.

## Deploy Fabric

### Prerequisites

- Fabric capacity and permission to create and administer the target workspaces.
- Tenant settings that allow the required Fabric workloads and GitHub Git integration. Some workloads are in preview and might not be available in every tenant or region.
- Access to this GitHub repository, preferably through your own fork or deployment branch.
- A deployed MQTT broker and simulator; follow [the Azure deployment guide](simulator/README.md).

### Import the workspace items

1. Create two Fabric workspaces on your capacity:
   - Connect the main workspace to the repository folder `Main Fabric Workspace`.
   - Connect the operations-agent workspace to `Operations Agent Workspace`.
2. In each workspace, open **Workspace settings > Git integration**, select GitHub, your repository, deployment branch, and the corresponding folder, then **Connect and sync**. For an empty workspace, import from Git. For subsequent changes, use **Source control > Update all**.
3. Check that the expected items were created. Git support depends on the item type and your tenant's enabled workloads; unsupported items must be deployed through that workload's supported tooling. A successful Git sync alone does not mean every item is ready to run.
4. Configure the target environment before enabling pipelines, schedules, or agents:
   - Create an MQTT connection in Fabric using your broker endpoint and credentials. Bind all three Eventstream MQTT sources to it; their checked-in connection IDs are all-zero placeholders.
   - Create or authorize the Office 365 email connection and bind it to the email pipeline. Its checked-in connection ID is also an all-zero placeholder.
   - Verify the Eventhouse database schema and table setup queries. Rebind lakehouse shortcuts, digital twin mappings, pipelines, dashboards, data-agent sources, and the semantic model to the target items where needed.
   - Update cross-workspace references, including the operations agent's data-source workspace ID. Do not assume source-workspace IDs or all-zero placeholders will resolve in a new workspace.
   - Configure the Rayfin app as described below, and grant the deploying and consuming identities the required access to its semantic model and other data sources.
5. Start ingestion, confirm that telemetry reaches the Eventhouse, then test the twin updates, dashboard, monitoring app, and agent actions. Enable schedules and agents only after those checks pass.

Git integration deploys item definitions, not the simulator containers, stored credentials, or historical telemetry. See Microsoft's [Git integration setup](https://learn.microsoft.com/en-us/fabric/cicd/git-integration/git-get-started) and [supported items](https://learn.microsoft.com/en-us/fabric/cicd/git-integration/intro-to-git-integration#supported-items).

The checked-in workspace and physical database IDs are dummy values, and `https://eventhouse.example.invalid` is a deliberately nonresolving Eventhouse endpoint. Replace that endpoint in the twin-load pipeline, embedded queryset, and all semantic-model table sources with your target Eventhouse query URI. Rebind the dashboard, embedded queryset, and operations agent to the target database. Internal Fabric logical IDs, model lineage IDs, and local query/visual IDs are retained to preserve item relationships; they are not credentials.

### Configure and deploy the Rayfin monitoring app

The app's [runtime configuration](Main%20Fabric%20Workspace/Rayfin%20Components/MonitoringApp.AppBackend/frontend/rayfin.config.json) is also packaged at the root of [static-app.zip](Main%20Fabric%20Workspace/Rayfin%20Components/MonitoringApp.AppBackend/frontend/static-app.zip). All checked-in Rayfin deployment IDs and the publishable key are dummy values, including the fallback values embedded in the compiled frontend. Their formats match real values, but they do not identify a working deployment.

1. Create or import the target Fabric app backend using the tooling supported by your tenant. Obtain its actual API URL, publishable key, workspace ID, app backend item ID, and tenant ID from the target deployment. Rayfin tooling can retrieve deployment settings when deploying an app; do not generate a key yourself.
2. Replace the values in `frontend/rayfin.config.json` with those target settings:

   | Field | Target value |
   |---|---|
   | `apiUrl` | Exact API endpoint supplied by the deployed backend, including its service path |
   | `publishableKey` | Publishable key issued for that backend |
   | `workspaceId` | Workspace containing the app backend |
   | `itemId` | App backend item ID, not the semantic-model item ID |
   | `tenantId` | Target Microsoft Entra tenant ID |
   | `portalUrl` | Fabric portal URL, normally `https://app.fabric.microsoft.com` |

   If the API URL includes tenant, workspace, or app IDs, they must match the corresponding fields. Replace all dummy deployment values together: the frontend merges runtime settings with its embedded defaults field by field.

3. In [rayfin.yml](Main%20Fabric%20Workspace/Rayfin%20Components/MonitoringApp.AppBackend/rayfin.yml), update `connectors.htbsemanticmodel.config.workspaceId` and `itemId` to the workspace and item ID of the target `HTBSemanticModel`. The connector's workspace can differ from the app's workspace; its item ID identifies the semantic model, not the app backend. Apply this backend configuration through the supported deployment tooling.
4. Extract `frontend/static-app.zip` into a temporary local folder, replace its root `rayfin.config.json` with the edited file, and recreate the ZIP from the folder's **contents**, not the parent folder. Keep `index.html`, `rayfin.config.json`, `fabric-app.svg`, `THIRD_PARTY_NOTICES.txt`, and the `assets` directory at the archive root. Editing only the adjacent JSON file does not update the deployed ZIP.
5. Deploy the updated static assets to the target app backend. If the deployment tooling generates its own runtime configuration, verify that it uses the target settings rather than the checked-in dummy values. This repository contains a compiled frontend, not its original frontend build project.
6. Open `/rayfin.config.json` on the app's hosting origin and confirm that it returns JSON with the target settings, not an HTML fallback page. Open the app, sign in, and verify a semantic-model query succeeds.

The app requests `/rayfin.config.json` at startup. A missing file (404) or an HTML response causes it to use embedded defaults, which are deliberately dummy values here. Invalid JSON, invalid settings, other HTTP errors, or network failures produce configuration errors. Supplying real runtime settings avoids rebuilding the compiled frontend for each workspace, but changing the frontend source later requires a separate build.

This configuration is browser-readable. It may contain a publishable key and resource identifiers, but never passwords, client secrets, private API keys, or access tokens. Keep environment-specific configuration on an appropriate deployment branch or supply it during deployment.

## Running the demo

### Before you start

1. Start the simulator: `az container start -g rg-factory-sim -n factory-sim`.
2. Check that the dashboard's three protocol tiles show recent messages.
3. Connect MQTT Explorer to the broker (connection details are in [simulator/README.md](simulator/README.md#verify)).

### Activating scenarios

Publish a JSON command to the topic **`sim/control`** on the broker. In MQTT Explorer, use the Publish panel with the format set to `json`.

Start a scenario:

```json
{"scenario": "humidity_excursion", "action": "start", "duration_s": 900, "ramp_s": 0}
```

Stop it early:

```json
{"scenario": "humidity_excursion", "action": "stop"}
```

| Field | Required | Meaning |
|---|---|---|
| `scenario` | Yes | Scenario name, lowercase, exactly as in the table below |
| `action` | No | `start` (default) or `stop` |
| `duration_s` | No | Seconds to run. `0` runs until stopped. |
| `severity` | No | Strength of the effect. `1.0` is the default. |
| `ramp_s` | No | Seconds to build up to full strength. `0` applies it at once. |
| `start_in_s` | No | Delay before it starts |

To confirm a command arrived, look for `[scenario] <name> scheduled` in the simulator log.

- **Several scenarios can run at once.** They do not block each other.
- **Starting a running scenario restarts it** with the new settings.
- **Scenarios can also start at launch,** through the `SCENARIOS` setting on the simulator container.

### The scenarios

| Scenario | Asset | What changes | Default duration / ramp |
|---|---|---|---|
| `humidity_excursion` | Booth1 | Booth humidity rises. Paint blush failures follow at final inspection about 18 minutes later. | 30 min / 5 min |
| `air_leak` | Comp01 to Comp03 | Air pressure falls and the compressors work harder. Press clutch air falls. Weld robots fault and stop the line. | 1 h / 10 min |
| `tip_wear` | WeldCell03-R1, WeldCell03-R2 | Weld current and welds since tip dress rise. Weld splatter failures follow at final inspection. | 2 h / 1 h |
| `gearbox_degradation` | WeldCell02-R1 | Axis 2 gearbox temperature and motor torque rise. | 6 h / 6 h |
| `ga_bottleneck` | GA-ST4 | Cycle time rises above takt. Stations before it go Blocked, stations after it go Starved. | 1 h / 1 min |
| `die_imbalance` | Press2 | Force shifts from the left side of the press to the right. | 2 h / 1 h |
| `station_offline` | GA-ST5 | The station stops sending data, then comes back. | 5 min / none |
| `idle_energy_waste` | Oven1 | The oven stays at full temperature during breaks, so paint shop power stays high. | 8 h / none |

The default ramps are slow. For a live demo, set `"ramp_s": 0`.

### Small problem or major problem

The same scenario can stay quiet or raise a Teams alert, depending on its parameters. The dashboard shows both versions. Only the larger one crosses the operations agent's threshold.

Every command has the form `{"scenario": "<name>", "action": "start", <parameters>}`.

| Scenario | Dashboard limit | Agent threshold | Parameters that stay quiet | Parameters that alert |
|---|---|---|---|---|
| `humidity_excursion` | above 70 %RH | above 75 %RH | `"duration_s": 120, "ramp_s": 0` | `"duration_s": 900, "ramp_s": 0` |
| `air_leak` | below 92 psi | below 89 psi | `"severity": 0.8, "duration_s": 900, "ramp_s": 0` | `"severity": 1.2, "duration_s": 900, "ramp_s": 0` |
| `tip_wear` | above 11.5 kA | above 12 kA | `"severity": 0.15, "duration_s": 2400, "ramp_s": 0` | `"duration_s": 2400, "ramp_s": 0` |
| `gearbox_degradation` | above 60 degC | above 64 degC | `"severity": 0.6, "duration_s": 1800, "ramp_s": 0` | `"duration_s": 1800, "ramp_s": 0` |
| `ga_bottleneck` | above 60 s | above 70 s | `"severity": 0.3, "duration_s": 900, "ramp_s": 0` | `"duration_s": 900, "ramp_s": 0` |

These parameters were worked out from the simulator's formulas. Treat the timings below as approximate.

- **Time to alert.** Humidity, air leak and bottleneck cross their thresholds within a few minutes. Gearbox takes about 10 minutes and tip wear about 12 to 18. Add up to 5 minutes for the agent's check interval.
- **Repeat alerts.** The agent alerts when a value crosses its threshold, so the value has to recover first. Leave about 10 minutes between runs of the same scenario.
- **Breaks.** During a planned break no vehicles move, so `tip_wear` and `ga_bottleneck` make no progress until the line restarts.

### What to show for each scenario

| Scenario | Where it shows |
|---|---|
| `humidity_excursion` | Paint booth tile and issues list. Agent alert for PaintShop, with dispatch to the paint technician. Later, paint blush failures in the vehicle tiles. The data agent can link the failed vehicles to the humidity during their passage. |
| `air_leak` | Compressed air tile, then press and body shop tiles. Agent alerts for Utilities, with dispatch to the utilities technician. The twin shows which areas the compressors supply. |
| `ga_bottleneck` | General assembly tile, with station states Blocked and Starved. Agent alert for GeneralAssembly, with dispatch to the assembly technician. |
| `tip_wear`, `gearbox_degradation` | Body shop tile and issues list. Agent alerts for BodyShop, which go to the default dispatch address. |
| `die_imbalance` | Press shop tile. No agent rule covers it. |
| `station_offline` | Data health tiles and the general assembly tile, as a data issue. No agent rule covers it. |
| `idle_energy_waste` | Oven and paint shop power during a planned break. |

## Data reference

`docs/Contoso_Plant1_IoT_Data_Reference.pdf` documents every topic, payload format, tag, unit, normal range, Modbus register and scenario the simulator produces. One detail differs from this project: the PDF suggests loading the register map as an Eventhouse table, and here it is written inside the Modbus parsing function.

## Limits of this demo

- **Synthetic data only.** The broker accepts unencrypted MQTT on a public address. Its password and messages can be intercepted; synthetic payloads do not make that connection secure. See the security warning above.
- **Preview features.** Schema-aware Eventstream, Digital twin builder, Operations agent and parts of the Data agent were in preview when this was built. Their behaviour may change.
- **Not sized for production.** Retention, security and capacity were set for a demo.

## License

Original project code and documentation are available under the [MIT License](LICENSE), allowing reuse, modification, and redistribution with the license notice preserved. Third-party components retain their own licenses; preserve the frontend archive's `THIRD_PARTY_NOTICES.txt` and any other applicable notices. Only contribute or upload material you have the right to redistribute.
