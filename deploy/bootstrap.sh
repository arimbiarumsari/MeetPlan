#!/usr/bin/env bash
# Run on the selected Ubuntu VM after cloning the repository.
set -euo pipefail
if ! command -v docker >/dev/null; then
  sudo apt-get update
  sudo apt-get install -y docker.io docker-compose-v2
fi
sudo systemctl enable --now docker
sudo docker compose -f deploy/compose.yml up -d --build
sudo docker compose -f deploy/compose.yml ps
curl --fail --retry 10 --retry-delay 3 --retry-connrefused http://127.0.0.1/api/health
