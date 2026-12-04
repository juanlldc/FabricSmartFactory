# Factory simulator: Azure deployment

This folder deploys the data source for the demo: a simulated automotive plant that publishes MQTT messages, and the MQTT broker that Microsoft Fabric reads them from. Both run as two containers in one Azure Container Instances (ACI) group. The images come from a private Azure Container Registry (ACR).

For what the simulator produces and how to trigger scenarios, see the [project README](../README.md). For every message format, tag and register, see the data reference PDF in `docs/`.

![Simulator architecture](../docs/diagrams/02_simulator_architecture.png)

## What gets deployed

| Resource | Name used here | Purpose |
|---|---|---|
| Resource group | `rg-factory-sim` | Holds everything below |
| Container registry (Basic) | `<your-acr-name>` | Stores the two images |
| Image | `factory-sim:v1` | The simulator, built from this folder |
| Image | `eclipse-mosquitto:2` | The broker, imported from Docker Hub |
| Container group | `factory-sim` | Runs both containers, with a public IP and DNS name on port 1883 |

Inside the container group:

- **`broker`** runs Eclipse Mosquitto 2 with username and password login. It writes its own config and password file at every start, so it needs no custom image.
- **`simulator`** runs `factory_sim.py`. It connects to the broker on `localhost:1883`, which works because containers in one group share a network.

## Files

| File | Purpose |
|---|---|
| `factory_sim.py` | The simulator (see the note below) |
| `Dockerfile`, `requirements.txt` | Build the simulator image |
| `deploy/plant1.template.yaml` | Container group definition with placeholders |
| `register_map.csv` | Modbus register map, for reference |
| `.gitignore` | Keeps the filled-in `deploy/plant1.yaml` out of Git |

> **`factory_sim.py` is not in this folder yet.** Copy in the script that was used to build the deployed `factory-sim:v1` image, so the repo matches what is running.

## Prerequisites

- An Azure subscription where you can create a resource group.
- Azure CLI, signed in with `az login`.
- No local Docker. ACR builds the image in the cloud.

The commands below use Windows Command Prompt (cmd) syntax. In Bash, set variables with `RG=rg-factory-sim` and use them as `$RG`. Do not paste these into PowerShell: its variable syntax is different and the commands fail.

## Deploy

Run everything from this `simulator` folder.

**1. Set variables**

```bat
set RG=rg-factory-sim
set LOC=eastus
set ACR=<your-acr-name>
```

The registry name must be globally unique, lowercase letters and numbers only. Variables last only for the current terminal window.

**2. Create the resource group and registry**

```bat
az group create -n %RG% -l %LOC%
az acr create -g %RG% -n %ACR% --sku Basic
```

**3. Build the simulator image in ACR**

```bat
az acr build -r %ACR% -t factory-sim:v1 .
```

**4. Import Mosquitto into ACR**

```bat
az acr import -n %ACR% --source docker.io/library/eclipse-mosquitto:2 --image eclipse-mosquitto:2
```

ACI pulling straight from Docker Hub often fails with `RegistryErrorResponse`, so the broker image is served from your own registry. If the import itself is refused, wait a few minutes and retry.

**5. Enable the registry admin user and read its credentials**

```bat
az acr update -n %ACR% --admin-enabled true
az acr credential show -n %ACR% -o table
```

**6. Fill in the deployment file**

```bat
copy deploy\plant1.template.yaml deploy\plant1.yaml
```

Open `deploy\plant1.yaml` and replace the five placeholders listed at the top of the file. Change `location` if you are not using `eastus`. The file now holds two passwords, so do not commit it.

**7. Deploy the container group**

```bat
az container create -g %RG% -f deploy\plant1.yaml
```

## Verify

```bat
az container show -g %RG% -n factory-sim --query "{state:instanceView.state, fqdn:ipAddress.fqdn}" -o table
az container logs -g %RG% -n factory-sim --container-name broker
az container logs -g %RG% -n factory-sim --container-name simulator
```

- The first command should show `Running` and an address like `<dns-label>.<region>.azurecontainer.io`.
- The simulator log should show `[mqtt] connected rc=Success`, then a `[sim]` status line every 5 minutes. One or two `connect failed` lines at the start only mean the broker was still starting.

To see the data, connect [MQTT Explorer](https://mqtt-explorer.com) from your laptop:

| Field | Value |
|---|---|
| Protocol | `mqtt://` |
| Host | the address from the first command |
| Port | `1883` |
| Encryption (TLS) | Off |
| Username | `fabric` |
| Password | the MQTT password from `plant1.yaml` |

Three topic trees should update live: `opcua`, `spBv1.0` and `modbus`.

## Connect Microsoft Fabric

In the Eventstream MQTT source:

| Setting | Value |
|---|---|
| Broker URL | `tcp://<dns-label>.<region>.azurecontainer.io:1883` |
| Username / password | `fabric` and the MQTT password |
| Topics | `opcua/#`, `spBv1.0/#`, `modbus/#` |
| Data format | JSON |

If you use more than one MQTT source against this broker, make sure each connects with its own client ID. Two connections that share an ID disconnect each other about once a second. The broker log then fills with `session taken over`, and data arrives late or not at all.

## Scenarios

Scenarios are started and stopped by publishing a JSON command to the topic `sim/control`. The commands, parameters and expected effects are in the [project README](../README.md#running-the-demo).

## Simulator settings

Set these as environment variables on the `simulator` container. None are required except the MQTT login.

| Variable | Default | Effect |
|---|---|---|
| `MQTT_HOST`, `MQTT_PORT` | `localhost`, `1883` | Broker to publish to |
| `MQTT_USER`, `MQTT_PASS` | none | Broker login |
| `SCENARIOS` | `{}` | Scenarios to start at launch, as JSON |
| `TAKT_S` | `60` | Seconds per vehicle |
| `PLANT_TZ_OFFSET_H` | `-5` | Plant local time, used for shifts and breaks |
| `OPC_INTERVAL_S`, `SPB_SCAN_S`, `MODBUS_POLL_S` | `1`, `1`, `5` | Publish interval per protocol, in seconds |
| `REBIRTH_EVERY_S` | `1800` | How often Sparkplug devices resend their full state |
| `BACKFILL_HOURS` | `0` | Start this many hours in the past and catch up as fast as possible |
| `SEED` | random | Fixed seed for repeatable data. The same VINs are then reused after every restart. |
| `DRY_RUN` | off | Print messages to the log instead of publishing |

## Day to day

| Task | Command |
|---|---|
| Stop (stops compute billing) | `az container stop -g %RG% -n factory-sim` |
| Start again | `az container start -g %RG% -n factory-sim` |
| Restart both containers | `az container restart -g %RG% -n factory-sim` |
| Live simulator log | `az container attach -g %RG% -n factory-sim --container-name simulator` |
| Remove everything | `az group delete -n %RG% -y` |

- **Use `stop` and `start`, not `create`.** Running `create` again redeploys the group.
- **The DNS name survives a stop and start.** The IP address may change, so always connect by name.
- **A restart resets the simulator.** It starts again in the current time, with new counter values. Data already in Fabric is not affected.
- **The registry bills a small daily fee** whether or not the containers run.

## Changing the deployment

Edit `deploy\plant1.yaml` and redeploy:

```bat
az container delete -g %RG% -n factory-sim -y
az container create -g %RG% -f deploy\plant1.yaml
```

ACI can apply some changes in place, such as an image tag or an environment variable, but it cannot add ports, a public IP or a container to a running group. Deleting first always works.

To ship a new simulator version, build it with a new tag (`az acr build -r %ACR% -t factory-sim:v2 .`), change the image tag in the YAML, and redeploy.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| "... is not recognized" errors on the variable lines | The terminal is PowerShell, not cmd | Switch the terminal to Command Prompt and rerun |
| `InternalServerError` from `az container create` | In this project it happened when the commands were run from PowerShell by mistake | Rerun from Command Prompt. If it continues, deploy under a different group name. |
| `az container show` prints no address, and the IP column is empty | The `ipAddress` block was ignored because of its indentation | Indent `ipAddress:` two spaces, level with `osType` and `containers`, then delete and redeploy |
| `RegistryErrorResponse` from `index.docker.io` | Docker Hub refused the pull | Use the imported image: `<your-acr-name>.azurecr.io/eclipse-mosquitto:2` |
| Simulator log repeats `connect failed` | The broker container is not running, or the passwords differ | Check the broker log and that both containers have the same `MQTT_PASS` |
| Broker log repeats `session taken over` | Two MQTT clients share a client ID | Give each Fabric MQTT source its own client ID, or delete and re-add the source |
| MQTT Explorer cannot connect | Wrong login, group stopped, or port 1883 blocked on your network | Check the group state and password, or try another network |

## Security and cost

- **No TLS: demo use only.** The broker accepts plain MQTT on a public address. Network observers can intercept the username, password, telemetry, and control messages; synthetic data does not protect credentials. Use unique, disposable demo credentials and restrict network access. Enable TLS before any non-demo use, and never send real data or reuse production credentials.
- **Secrets.** `plant1.yaml` contains the registry password and the MQTT password in plain text. It is ignored by Git. Rotate both if the file is ever shared.
- **Cost.** The group requests 1 vCPU and 1 GB of memory in total. Stop it between demos.
