#!/usr/bin/env bash
# Usage: audit.sh [repo-path]
# Compares a repo with the scaffold standard and prints the drift. Read-only.
set -uo pipefail

repo="${1:-$PWD}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
std_node="$(tr -d '[:space:]' < "$here/../templates/.nvmrc")"
drift=0
flag() { printf '  ✗ %s\n' "$1"; drift=$((drift + 1)); }
ok()   { printf '  ✓ %s\n' "$1"; }

cd "$repo" || exit 2
echo "Auditing $repo"

echo "Files"
for f in README.md CLAUDE.md docs/README.md docs/decisions/README.md docs/deploy.md biome.json \
         .nvmrc Dockerfile fly.toml docker-compose.yml .env.example .gitleaks.toml \
         .github/workflows/ci.yml .github/workflows/secret-scan.yml; do
  [[ -e "$f" ]] && ok "$f" || flag "missing $f"
done

echo "Node and CI"
[[ "$(tr -d '[:space:]' < .nvmrc 2>/dev/null)" == "$std_node" ]] && ok "Node $std_node" || flag ".nvmrc is $(cat .nvmrc 2>/dev/null), standard is $std_node"
grep -q "node:$std_node" Dockerfile 2>/dev/null && ok "Dockerfile base image" || flag "Dockerfile base image is not node:$std_node"
grep -q corepack Dockerfile 2>/dev/null && flag "Dockerfile uses corepack, which Node 25+ no longer ships (npm install -g pnpm instead)" || ok "Dockerfile installs pnpm directly"
for pin in 'actions/checkout@v7' 'pnpm/action-setup@v6' 'actions/setup-node@v7'; do
  grep -q "$pin" .github/workflows/ci.yml 2>/dev/null && ok "$pin" || flag "ci.yml does not use $pin"
done
grep -qr 'needs: check' .github/workflows 2>/dev/null && ok "deploy waits for checks" || flag "no workflow gates deploy on the check job (needs: check)"

echo "README"
for h in "## Features" "## Quick start" "## Layout" "## Documentation" "## Decisions"; do
  grep -q "^$h" README.md 2>/dev/null && ok "$h" || flag "README lacks '$h'"
done
grep -q '!\[' README.md 2>/dev/null && ok "README has screenshots" || flag "README has no images"

echo "Decisions"
if [[ -d docs/decisions ]]; then
  dups="$(ls docs/decisions | grep -E '^[0-9]{4}-' | cut -c1-4 | sort | uniq -d)"
  [[ -z "$dups" ]] && ok "ADR numbers are unique" || flag "duplicate ADR numbers: $(echo $dups)"
fi

echo "Fly"
grep -q 'release_command' fly.toml 2>/dev/null && ok "release_command runs migrations" || flag "fly.toml has no release_command"
grep -q 'path = "/health"' fly.toml 2>/dev/null && ok "health check" || flag "fly.toml has no /health check"

echo
(( drift )) && echo "$drift item(s) drift from the standard." || echo "No drift."
exit 0
