#!/usr/bin/env bash
# Local deployment with health check and automatic rollback.
#
#   ./scripts/deploy.sh            deploy the current code (images tagged with the git commit)
#   ./scripts/deploy.sh rollback   go back to the previous working version
#
# How rollback works: after every successful deploy we write the image tag to
# .deploy/current, and the one before it to .deploy/previous. Rolling back just
# starts the stack again with the previous tag (images are kept locally).
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .deploy

health_check() {
  for _ in $(seq 1 30); do
    if curl -fsS http://localhost:8000/health >/dev/null; then
      echo "health check OK"
      return 0
    fi
    sleep 2
  done
  echo "health check FAILED"
  return 1
}

start() {  # start the stack with an existing image tag
  IMAGE_TAG="$1" docker compose up -d --no-build --wait
}

if [ "${1:-deploy}" = "rollback" ]; then
  previous=$(cat .deploy/previous 2>/dev/null || true)
  [ -n "$previous" ] || { echo "nothing to roll back to"; exit 1; }
  echo "rolling back to $previous"
  start "$previous" && health_check
  cp .deploy/current .deploy/previous 2>/dev/null || true
  echo "$previous" > .deploy/current
  exit 0
fi

tag=$(git rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M%S)
echo "deploying $tag"
IMAGE_TAG="$tag" docker compose build
if start "$tag" && health_check; then
  [ -f .deploy/current ] && cp .deploy/current .deploy/previous
  echo "$tag" > .deploy/current
  echo "deployed $tag"
else
  previous=$(cat .deploy/current 2>/dev/null || true)
  if [ -n "$previous" ]; then
    echo "new version is unhealthy, rolling back to $previous"
    start "$previous" && health_check
  fi
  exit 1
fi
