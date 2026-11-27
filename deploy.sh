#!/bin/sh
set -eu

cd "$(dirname "$0")"
git pull --ff-only
mkdir -p data
docker compose up --build -d --remove-orphans
docker compose ps

