#!/usr/bin/env bash
# Rebuild the image with a working Docker daemon (equivalent to gateway/Dockerfile).
set -euo pipefail
cd "$(dirname "$0")"
docker build -t marco-spider-gateway:latest .
docker image ls marco-spider-gateway
