# VideoSDK CLI — Agent Cloud Deployment Reference

Command reference for the `videosdk` CLI's `agent` subcommands, used to deploy `agent.py` to VideoSDK's managed Agent Cloud. Confirmed against `docs.videosdk.live/ai_agents/deployments/agent-cloud/cli/*` (installation, authentication, init-agent, build-push, deploy, up-down, sessions, secrets pages) and cross-checked against this project's actual `videosdk.yaml`.

> Note: an older doc page (`ai_agents/deploy-your-agents`) describes a different, simpler command pair (`videosdk run` / `videosdk deploy`) with a different `videosdk.yaml` schema (`deployment.id`, `deployment.entry.path`, `deploy.cloud: true`). This project's `videosdk.yaml` uses `agent.name` / `build.image` / `deploy.id` + `deploy.version` / `secrets.env`, which matches the **Agent Cloud CLI** (`videosdk agent ...`) documented below, not that older page — use the commands here.

## Install

```bash
# pip (all platforms)
pip install videosdk-cli

# curl (Linux/macOS only)
curl -fsSL https://videosdk.live/install | bash

# verify
videosdk --help
```

## Authenticate

```bash
videosdk auth login    # opens your browser, stores an auth token locally
videosdk auth logout   # clears the stored token; existing cloud deployments are unaffected
```

## 1. Initialize a new agent deployment

```bash
videosdk agent init --name my-agent
```

| Flag | Short | Description | Default |
|---|---|---|---|
| `--name` | `-n` | Name for the deployment | auto-generated |
| `--template` | `-t` | Template ID to scaffold from (e.g. `Template01`) | none |

Creates `videosdk.yaml` (agent + deployment IDs) and a starter `Dockerfile` in the current directory. This project's existing `videosdk.yaml` is the output of this step, already run once:

```yaml
agent:
  name: agent-test
build:
  image: vcr.videosdk.live/6a345caabf2f9d07dd6fdfbe/nesta-agent:v2
deploy:
  id: dep_fgqzwy
  version: v_ttufo5
secrets:
  env: 42ec8a13-f41c-469a-b524-bb67423bc8e5
```

| Field | Meaning |
|---|---|
| `agent.name` | Name of the agent shown in the VideoSDK dashboard |
| `build.image` | Last image built/pushed for this agent (`vcr.videosdk.live/...` = VideoSDK's own managed registry) |
| `deploy.id` | This deployment's ID (`dep_...`) |
| `deploy.version` | The currently active version ID (`v_...`) |
| `secrets.env` | ID of the env-secret set (created via `videosdk agent secrets create`, see below) attached to this deployment |

**Required after init/whenever the agent ID changes**: make sure `agent.py`'s `Options(agent_id=...)` matches the agent ID VideoSDK assigned (currently `'TestAgent'` in this project — must match the routing rule's Agent ID, not necessarily the `agent.name` in `videosdk.yaml`).

## 2. Build & push the Docker image

```bash
videosdk agent build --image myrepo/myagent:v1              # build only
videosdk agent build --image myrepo/myagent:v1 -f Dockerfile.prod  # custom Dockerfile path
videosdk agent build                                          # uses image from videosdk.yaml
```

```bash
videosdk agent push --image myrepo/myagent:v1                # push to VideoSDK's own registry (default)
videosdk agent push --image my-agent:v1 --managed             # force push to VideoSDK registry
```

Push to your **own** registry instead (Docker Hub / GHCR / ECR / GCR / ACR) with `--server` + `-u`/`-p`:

```bash
# Docker Hub
videosdk agent push --image myrepo/myagent:v1 --server docker.io -u <user> -p <token>

# GitHub Container Registry
videosdk agent push --image myrepo/myagent:v1 --server ghcr.io -u <user> -p <token>

# AWS ECR
videosdk agent push --image myrepo/myagent:v1 \
  --server <account>.dkr.ecr.<region>.amazonaws.com -u AWS -p $(aws ecr get-login-password --region <region>)

# Google Container Registry
videosdk agent push --image myrepo/myagent:v1 --server gcr.io -u <user> -p <pass>

# Azure Container Registry
videosdk agent push --image myrepo/myagent:v1 --server <registry>.azurecr.io -u <user> -p <pass>
```

If pushing to a private registry, create an **image-pull secret** first so VideoSDK Cloud can pull it (see §5), then pass `--image-pull-secret <name>` at deploy time.

## 3. Deploy & manage versions

```bash
videosdk agent deploy --image myrepo/myagent:v1 --profile cpu-medium --region in002
```

| Flag | Description |
|---|---|
| `--image` / `-i` | Image URL to deploy |
| `--version-tag` | Version label (e.g. `main/0.0.2`) |
| `--min-replica` | Minimum replicas (default `0`) |
| `--max-replica` | Maximum replicas (default `3`) |
| `--profile` | Compute profile: `cpu-small` \| `cpu-medium` \| `cpu-large` |
| `--region` | `in002` \| `us002` |
| `--agent-id` / `--deployment-id` | Override the IDs from `videosdk.yaml` |
| `--env-secret` | Env-secret set ID/name to attach (see §5) |
| `--image-pull-secret` | Private-registry pull-secret name (see §5) |

Every `deploy` creates a new **version**, managed independently:

```bash
videosdk agent version list --deployment-id dep_fgqzwy
videosdk agent version describe --version-id v_ttufo5
videosdk agent version status --version-id v_ttufo5
videosdk agent version update --version-id v_ttufo5 --min-replica 1 --max-replica 5
videosdk agent version activate --version-id v_ttufo5     # promote this version live
videosdk agent version deactivate --version-id v_ttufo5   # take a version offline (--force to skip active-session check)
```

## 4. Shortcut: `up` / `down`

`up` runs build → push → deploy in one call — use this day-to-day instead of the three separate commands:

```bash
videosdk agent up --image my-agent:v1                        # build + push + deploy
videosdk agent up --image myrepo/myagent:v1 --skip-build      # reuse an already-built local image
```

```bash
videosdk agent down              # deactivate all versions; lets in-flight calls finish
videosdk agent down --force -y   # deactivate immediately, skip confirmation
```

## 5. Secrets

**Env secrets** (bundles this project's `.env` into a named, versioned secret set attached at deploy time):

```bash
videosdk agent secrets create my-secrets --file .env --region in002
videosdk agent secrets list
videosdk agent secrets describe my-secrets     # values masked
videosdk agent secrets add my-secrets          # add keys
videosdk agent secrets remove my-secrets       # remove keys
videosdk agent secrets delete my-secrets
```

**Image-pull secrets** (only needed if pushing to a private registry other than VideoSDK's own):

```bash
videosdk agent image-pull-secret my-dockerhub-secret \
  --server https://index.docker.io/v1/ -u <user> -p <password>
```

Then reference both at deploy time:
```bash
videosdk agent deploy --image ghcr.io/myorg/myagent:v1 \
  --env-secret my-secrets --image-pull-secret ghcr-secret
```

This project's `secrets.env: 42ec8a13-f41c-469a-b524-bb67423bc8e5` in `videosdk.yaml` is the ID of an already-created env-secret set — update it (`videosdk agent secrets add`/`remove`) rather than recreating it whenever `.env` changes, so the same ID keeps working.

## 6. Sessions (manual testing against a live deployment)

```bash
videosdk agent session start -v v_ttufo5 -r room-abc     # start a session on a specific version/room
videosdk agent session stop -r room-abc                  # stop by room
videosdk agent sessions list --version-id v_ttufo5 --page 1
```

## Before your next deploy — checklist for this project

`agent.py` was extended this session (Sarvam STT, `prompts.py`, latency/language changes) but the build inputs weren't updated to match:

- [ ] **`Dockerfile`** only does `COPY agent.py .` — it does **not** copy `prompts.py`, which `agent.py` now imports (`import prompts`). Add `COPY prompts.py .` or the container will crash on import at startup.
- [ ] **`requirements.txt`** is missing dependencies `agent.py` now needs: `videosdk-plugins-sarvamai` (Sarvam STT + TTS) and `scipy` (required by `SarvamAISTT` for audio resampling). It also still lists `videosdk-agents[deepgram,elevenlabs,silero,turn_detector]` — fine to keep since ElevenLabs is still the fallback TTS, but Deepgram is no longer used at all (STT switched to Sarvam) so that extra can be dropped if you want a smaller image.
- [ ] Confirm `SARVAMAI_API_KEY` is present in whatever `.env` file gets bundled into the `secrets.env` set (§5) — it's required by both `SarvamAISTT` and `SarvamAITTS` now, not just TTS.

Typical redeploy once the above is fixed:
```bash
videosdk agent secrets add my-secrets           # if .env keys changed
videosdk agent up --image vcr.videosdk.live/6a345caabf2f9d07dd6fdfbe/nesta-agent:v3
```
