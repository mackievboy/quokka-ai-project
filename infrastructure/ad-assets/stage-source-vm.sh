#!/usr/bin/env bash
set -euo pipefail

# Run by the VM operator after Backend supplies the store and source asset IDs.
if (( $# != 5 )); then
  echo "Usage: stage-source-vm.sh STORE_ID ASSET_ID MAX_WIDTH MAX_HEIGHT MAX_PIXELS < PHOTO" >&2
  exit 2
fi
exec /usr/bin/docker run --rm --pull never -i --network none \
  --user 1007:1008 --read-only --cap-drop ALL --security-opt no-new-privileges \
  --memory 384m --memory-swap 384m --cpus 0.5 --pids-limit 32 --log-driver none \
  --mount type=bind,src=/opt/quokka-ad-assets/stage_source.py,dst=/stage_source.py,readonly \
  --mount type=bind,src=/var/lib/quokka-ad-assets/sources,dst=/assets \
  --entrypoint python sha256:2a17e54ebbaeae0500fc8930a922fbf9469c813a30fe51b6ba20c3f0d89e65b5 \
  -I -B /stage_source.py --store "$1" --asset "$2" \
  --max-width "$3" --max-height "$4" --max-pixels "$5"
