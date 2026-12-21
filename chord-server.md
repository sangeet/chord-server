# Linux systemd Helper (`chord-server`)

`chord-server` is an optional, **Linux-only** convenience CLI that runs the app as a
`systemd --user` service (`chord-finder.service`). The app itself has no dependency on
it — on any system you can simply run `./start.sh` (or `python3 server.py`).
See [README.md](README.md) for setup and [docs/FEATURES.md](docs/FEATURES.md) for the
architecture and feature walkthrough.

## One-time setup

```bash
# Put the CLI on your PATH
ln -sf "$PWD/chord-server" ~/.local/bin/chord-server

# Install the systemd user unit with this checkout's path
mkdir -p ~/.config/systemd/user
sed "s|__PROJECT_DIR__|$PWD|g" scripts/chord-finder.service \
  > ~/.config/systemd/user/chord-finder.service
systemctl --user daemon-reload
```

The service runs `start.sh`, which prefers `.venv/bin/python` (or `venv/bin/python`)
and falls back to `python3`. Make sure `ffmpeg` is installed and models are downloaded
(`python3 scripts/download_models.py`) before starting.

## Commands

```bash
chord-server start      # Start the service and wait for http://localhost:8085
chord-server stop       # Stop the service
chord-server restart    # Restart the service
chord-server status     # Show PID, local URL and LAN/tablet URL
chord-server logs       # Follow the service logs (journalctl)
chord-server enable     # Auto-start on login
chord-server disable    # Disable auto-start on login
chord-server precompute # Run batch_precompute.py over the library
```

The server listens on `0.0.0.0:8085`: `http://localhost:8085` on the PC and
`http://<LAN_IP>:8085` from a tablet or phone on the same Wi-Fi.
