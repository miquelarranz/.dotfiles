#!/usr/bin/env bash
# Usage: scaffold.sh <name> [--dir PATH] [--app FLY_APP] [--domain DOMAIN] [--cheap]
# Copies ../templates into a new directory and fills the placeholders.
#   {{name}} {{Name}} {{app}} {{domain}} {{date}} {{autostop}} {{minmachines}}
# Placeholders written as {{Some words.}} are prose for Claude to fill in; the script lists them.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
templates="$here/../templates"

name="${1:?usage: scaffold.sh <name> [--dir PATH] [--app APP] [--domain DOMAIN] [--cheap]}"
shift
dir="$PWD/$name"; app="$name"; domain=""; cheap=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dir) dir="$2"; shift 2 ;;
    --app) app="$2"; shift 2 ;;
    --domain) domain="$2"; shift 2 ;;
    --cheap) cheap=1; shift ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done
[[ "$name" =~ ^[a-z][a-z0-9-]*$ ]] || { echo "name must be lowercase letters, digits and dashes" >&2; exit 2; }
[[ -e "$dir" ]] && { echo "$dir already exists; refusing to overwrite" >&2; exit 1; }
[[ -n "$domain" ]] || domain="$app.fly.dev"

if (( cheap )); then autostop="stop"; minmachines=0; else autostop="off"; minmachines=1; fi
Name="$(tr '[:lower:]' '[:upper:]' <<<"${name:0:1}")${name:1}"
date="$(date +%F)"

mkdir -p "$dir"
cp -a "$templates"/. "$dir"/

# Fill the simple placeholders in every text file.
while IFS= read -r -d '' f; do
  sed -i \
    -e "s/{{name}}/$name/g" -e "s/{{Name}}/$Name/g" -e "s/{{app}}/$app/g" \
    -e "s/{{domain}}/$domain/g" -e "s/{{date}}/$date/g" \
    -e "s/{{autostop}}/$autostop/g" -e "s/{{minmachines}}/$minmachines/g" "$f"
done < <(find "$dir" -type f -print0)

git -C "$dir" init -q -b main
echo "Created $dir"
echo
echo "Prose placeholders left for you to fill in:"
grep -rnE '\{\{[^}]*[ .][^}]*\}\}' "$dir" --exclude-dir=.git | grep -v '\${{' || echo "  none"
