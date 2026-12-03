#!/usr/bin/env bash
# Run on the selected Ubuntu VM after cloning the repository.
set -euo pipefail
if ! command -v docker >/dev/null; then
  sudo apt-get update
  sudo apt-get install -y docker.io docker-compose-v2
fi
sudo systemctl enable --now docker
compose_args=(-f deploy/compose.yml)
if [[ -f .env ]]; then compose_args=(--env-file .env "${compose_args[@]}"); fi
sudo docker compose "${compose_args[@]}" up -d --build
sudo docker compose "${compose_args[@]}" ps
if [[ -f .env ]]; then
  site_address=$(sed -n 's/^SITE_ADDRESS=//p' .env | head -n 1)
  curl --fail --retry 10 --retry-delay 3 --retry-connrefused "https://${site_address}/api/health"
else
  curl --fail --retry 10 --retry-delay 3 --retry-connrefused http://127.0.0.1/api/health
fi
