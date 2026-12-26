# Ollama + Open WebUI on the laptop server

Optional AI add-on for the home server: run small language models locally and chat
with them from any device (browser, phone via Tailscale).

- **Ollama** - the local LLM runtime and API (`127.0.0.1:11434`, systemd service `ollama`).
- **Open WebUI** - the chat web app in Docker (`:8090` by default), with accounts,
  history and model management.

Nothing here is required by the core suite; it is a separate, optional service.

## Hardware fit

Target: old Intel laptop, 16 GB RAM, no GPU, Debian + XFCE.

| Workload | Runs? | Rough speed (CPU) |
| :--- | :--- | :--- |
| 1B-4B models (q4) | Yes, comfortably | usable chat |
| 7B-9B models (q4) | Yes, ~6-8 GB RAM | slow but usable |
| 13B+ models | Not recommended | too slow, RAM pressure |
| Image/video generation, fine-tuning | No | CPU-only is impractical |

Disk: models are 1-6 GB each; the Open WebUI image is ~4 GB. Keep at least
10-15 GB free and remember the laptop HDD is old - back up before large installs.

## Install

```bash
sudo bash scripts/install_ollama_openwebui.sh
# options:
#   --model qwen3:4b     pull a different model
#   --no-model          install without pulling anything
#   --port 8090         Open WebUI port
#   --no-docker         Ollama only
#   --ufw               allow the web port through UFW (if active)
```

Then open `http://<server-ip>:8090/` (or `http://<tailscale-ip>:8090/` from anywhere)
and create the first account - it becomes the admin.

## Picking a model for 16 GB RAM

Suggested starting points (any Ollama tag works, `ollama list` shows what you have):

| Model | Size | Good for |
| :--- | :--- | :--- |
| `qwen2.5:3b` | ~2 GB | default: fast general chat |
| `qwen3:4b` | ~2.6 GB | newer small model, reasoning |
| `llama3.2:3b` | ~2 GB | fast English chat |
| `qwen2.5:7b` | ~4.7 GB | better quality, slower |
| `deepseek-r1:1.5b` | ~1.1 GB | tiny reasoning model |

```bash
ollama pull qwen3:4b        # add a model
ollama list                # what is installed
ollama rm <model>          # free disk space
```

The model loads into RAM while in use; with 16 GB there is plenty of room next to
the dashboard/bot suite (~1 GB).

## Managing the services

| Task | Command |
| :--- | :--- |
| Ollama status | `systemctl status ollama` |
| Restart Ollama | `sudo systemctl restart ollama` |
| Update Ollama | re-run the official installer, then `sudo systemctl restart ollama` |
| Open WebUI status | `docker ps --filter name=open-webui` |
| Open WebUI logs | `docker logs -f open-webui` |
| Restart Open WebUI | `docker restart open-webui` |
| Update Open WebUI | `docker pull ghcr.io/open-webui/open-webui:main` then re-run the installer |
| Backup chat data | `docker run --rm -v open-webui:/data -v "$PWD":/backup alpine tar -czf /backup/open-webui-backup.tgz -C /data .` |
| Uninstall Open WebUI | `docker rm -f open-webui` (keeps data) - add `docker volume rm open-webui` to wipe it |

## Security notes

- Ollama listens on `127.0.0.1` only - not exposed to the network.
- Open WebUI is the only exposed service; it has its own login. After creating your
  admin account, disable new signups in *Admin Panel -> Settings -> Authentication*.
- Expose it on the LAN/Tailscale only; do not port-forward it on the router.
- The first-run flow downloads code from the internet (Ollama installer, Docker
  image) - same trust boundary as any package install.
