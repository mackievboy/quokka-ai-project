#!/usr/bin/env bash
set -euo pipefail
umask 077

release_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
backend_config="${QUOKKA_BACKEND_VM_CONFIG:-$HOME/.config/quokka-backend-dev}"
r2_config="${QUOKKA_R2_BACKEND_CONFIG:-$backend_config/r2-issuer}"
issuer_config="${QUOKKA_R2_ISSUER_CONFIG:-$HOME/.config/quokka-r2-issuer}"

prepare() (
  mapfile -t bearer < <(sed -n 's/^R2_ISSUER_SERVICE_BEARER=//p' "$issuer_config/issuer.env")
  if [[ ${#bearer[@]} -ne 1 || ! "${bearer[0]:-}" =~ ^[[:graph:]]+$ ]]; then
    printf '%s\n' 'The issuer must contain one valid service Bearer.' >&2
    return 1
  fi
  openssl x509 -in "$issuer_config/tls/ca.crt" -checkend 0 -noout >/dev/null

  install -d -m 700 "$r2_config"
  stage=$(mktemp -d "$r2_config/.update.XXXXXX")
  trap 'rm -f -- "$stage/r2-issuer.env" "$stage/r2-issuer-ca.crt"; rmdir -- "$stage"' EXIT
  printf '%s\n' \
    'R2_ISSUER_URL=https://r2-issuer:8443/internal/r2/temporary-credentials' \
    'R2_ISSUER_CA_CERT=/run/secrets/r2-issuer-ca.crt' \
    "R2_ISSUER_SERVICE_BEARER=${bearer[0]}" > "$stage/r2-issuer.env"
  install -m 644 "$issuer_config/tls/ca.crt" "$stage/r2-issuer-ca.crt"
  mv -T -- "$stage/r2-issuer-ca.crt" "$r2_config/r2-issuer-ca.crt"
  mv -T -- "$stage/r2-issuer.env" "$r2_config/r2-issuer.env"
  printf '%s\n' 'Backend R2 environment and CA prepared.'
)

verify() {
  local base_compose="$1"
  shift
  local compose=(
    sudo -n env QUOKKA_R2_BACKEND_CONFIG="$r2_config"
    docker compose --env-file "$backend_config/compose.env" -f "$base_compose"
  )
  for override in "$@"; do
    compose+=(-f "$override")
  done
  compose+=(-f "$release_dir/compose.backend-r2.yaml")

  "${compose[@]}" config --quiet
  "${compose[@]}" run --rm --no-deps --pull never -T --name quokka-backend-r2-config-check backend python -c '
import io
import os
import sys
from pathlib import Path

url = os.environ["R2_ISSUER_URL"]
ca = Path(os.environ["R2_ISSUER_CA_CERT"])
bearer = os.environ["R2_ISSUER_SERVICE_BEARER"]
if url != "https://r2-issuer:8443/internal/r2/temporary-credentials" or not bearer:
    raise SystemExit("Incorrect issuer URL or missing service Bearer")
if str(ca) != "/run/secrets/r2-issuer-ca.crt" or not os.statvfs(ca).f_flag & os.ST_RDONLY:
    raise SystemExit("The development CA is missing from the expected read-only mount")
if "R2_ISSUER_PARENT_ACCESS_KEY_ID" in os.environ or "R2_ISSUER_PARENT_SECRET_ACCESS_KEY" in os.environ:
    raise SystemExit("Unexpected R2 parent credential in the Backend")

probe = sys.stdin.read()
sys.stdin = io.StringIO(bearer + "\n" + ca.read_text())
exec(compile(probe, "check-vm.py", "exec"))
print("Backend environment, read-only CA mount and issuer call passed")
' < "$release_dir/check-vm.py"
}

case "${1:-}" in
  prepare)
    prepare
    ;;
  verify)
    shift
    [[ $# -gt 0 ]] || { printf '%s\n' 'Provide the base Compose file and any existing overrides.' >&2; exit 2; }
    verify "$@"
    ;;
  *)
    printf 'Usage: %s {prepare|verify BASE_COMPOSE [OVERRIDE ...]}\n' "$0" >&2
    exit 2
    ;;
esac
