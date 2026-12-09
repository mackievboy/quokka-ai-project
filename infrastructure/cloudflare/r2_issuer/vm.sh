#!/usr/bin/env bash
set -euo pipefail
umask 077

release_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
config_dir="${QUOKKA_R2_ISSUER_CONFIG:-$HOME/.config/quokka-r2-issuer}"
image="${QUOKKA_R2_ISSUER_IMAGE:-quokka-r2-issuer:dev}"
backend_network="${QUOKKA_R2_ISSUER_NETWORK:-quokka-backend-dev_default}"

compose() {
  sudo -n env QUOKKA_R2_ISSUER_CONFIG="$config_dir" QUOKKA_R2_ISSUER_IMAGE="$image" \
    QUOKKA_R2_ISSUER_NETWORK="$backend_network" \
    docker compose -f "$release_dir/compose.vm.yaml" "$@"
}

prepare_tls() (
  if [[ -f "$config_dir/tls/ca.crt" && -f "$config_dir/tls/server.crt" && -f "$config_dir/tls/server.key" ]]; then
    openssl verify -CAfile "$config_dir/tls/ca.crt" -verify_hostname r2-issuer "$config_dir/tls/server.crt"
    return
  fi

  temp_dir=$(mktemp -d "$config_dir/tls.XXXXXX")
  trap 'rm -rf -- "$temp_dir"' EXIT
  mkdir -m 755 "$temp_dir/tls"
  openssl req -x509 -newkey rsa:3072 -nodes -days 90 -sha256 \
    -subj '/CN=Quokka Development R2 Issuer CA' \
    -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' \
    -addext 'keyUsage=critical,keyCertSign,cRLSign' \
    -keyout "$temp_dir/ca.key" -out "$temp_dir/ca.crt" 2>"$temp_dir/openssl.log"
  openssl req -newkey rsa:2048 -nodes -subj '/CN=r2-issuer' \
    -keyout "$temp_dir/server.key" -out "$temp_dir/server.csr" 2>>"$temp_dir/openssl.log"
  cat > "$temp_dir/server.ext" <<'EOF'
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:r2-issuer
EOF
  openssl x509 -req -days 90 -sha256 -in "$temp_dir/server.csr" \
    -CA "$temp_dir/ca.crt" -CAkey "$temp_dir/ca.key" -CAcreateserial \
    -extfile "$temp_dir/server.ext" -out "$temp_dir/server.crt"
  openssl verify -CAfile "$temp_dir/ca.crt" -verify_hostname r2-issuer "$temp_dir/server.crt"
  install -m 644 "$temp_dir/"{ca.crt,server.crt} "$temp_dir/tls/"
  sudo -n install -o 10001 -g 10001 -m 400 "$temp_dir/server.key" "$temp_dir/tls/server.key"
  mv -T -- "$temp_dir/tls" "$config_dir/tls"
)

configure() (
  if [[ -s "$config_dir/issuer.env" ]]; then
    printf '%s\n' 'Using the existing issuer.env.'
    return
  fi
  [[ -t 0 ]] || { printf '%s\n' 'Open an interactive SSH terminal to enter the development R2 keys.' >&2; return 1; }
  read -r -p 'Cloudflare Account ID: ' account
  account=${account,,}
  [[ "$account" =~ ^[a-f0-9]{32}$ ]] || { printf '%s\n' 'Invalid Cloudflare Account ID.' >&2; return 1; }
  read -rs -p 'Development R2 Access Key ID: ' access_key
  printf '\n'
  [[ "$access_key" =~ ^[A-Za-z0-9_+/=-]+$ ]] || { printf '%s\n' 'Invalid R2 Access Key ID.' >&2; return 1; }
  read -rs -p 'Development R2 Secret Access Key: ' secret_key
  printf '\n'
  [[ "$secret_key" =~ ^[A-Za-z0-9_+/=-]+$ ]] || { printf '%s\n' 'Invalid R2 Secret Access Key.' >&2; return 1; }

  temp_env=$(mktemp "$config_dir/issuer.env.XXXXXX")
  trap 'rm -f -- "$temp_env"' EXIT
  printf 'R2_ISSUER_ACCOUNT_ID=%s\nR2_ISSUER_PARENT_ACCESS_KEY_ID=%s\nR2_ISSUER_PARENT_SECRET_ACCESS_KEY=%s\nR2_ISSUER_SERVICE_BEARER=%s\n' \
    "$account" "$access_key" "$secret_key" "$(openssl rand -hex 32)" > "$temp_env"
  ln -- "$temp_env" "$config_dir/issuer.env"
)

check_from_backend() {
  local container="$1"
  {
    sed -n 's/^R2_ISSUER_SERVICE_BEARER=//p' "$config_dir/issuer.env"
    cat "$config_dir/tls/ca.crt"
  } | sudo -n docker exec -i "$container" python -c "$(cat "$release_dir/check-vm.py")"
}

case "${1:-}" in
  prepare)
    install -d -m 700 "$config_dir"
    sudo -n docker network inspect "$backend_network" >/dev/null
    prepare_tls
    sudo -n docker build --tag "$image" "$release_dir"
    ;;
  start)
    [[ -f "$config_dir/tls/ca.crt" ]] || { printf '%s\n' 'Run prepare first.' >&2; exit 1; }
    sudo -n docker image inspect "$image" >/dev/null
    configure
    compose config --quiet
    compose up -d --no-build --pull never
    ;;
  verify)
    check_from_backend "${2:-quokka-backend-dev-backend-1}"
    ;;
  stop)
    compose down
    ;;
  *)
    printf 'Usage: %s {prepare|start|verify [backend-container]|stop}\n' "$0" >&2
    exit 2
    ;;
esac
