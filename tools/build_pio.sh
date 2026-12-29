#!/usr/bin/env bash
# Builds the firmwares that have no release from their public source, at the commit named in catalog.json.
#   tools/build_pio.sh OUT_DIR
set -euo pipefail
out=$(realpath -m "$1"); root=$(cd "$(dirname "$0")/.." && pwd); work=$(mktemp -d)
python3 - "$root/catalog.json" <<'PY' | while IFS=$'\t' read -r id owner repo ref path env platform; do
import json, sys
c = json.load(open(sys.argv[1]))
for f in c["firmware"]:
    s = f["source"]
    if s["kind"] == "pio":
        print(f["id"], c["owner"], f["repo"], s["ref"], s["path"], s["env"], s.get("platform", "-"), sep="\t")
PY
  git clone -q "https://github.com/$owner/$repo" "$work/$id"
  git -C "$work/$id" checkout -q "$ref"
  # A project that doesn't pin its platform would otherwise change under us with every PlatformIO release.
  [ "$platform" = - ] || sed -i "s|^platform *=.*|platform = $platform|" "$work/$id/$path/platformio.ini"
  pio run -d "$work/$id/$path" -e "$env" </dev/null
  pio pkg list -d "$work/$id/$path" -e "$env" </dev/null
  build="$work/$id/$path/.pio/build/$env"
  mkdir -p "$out/$id"
  cp "$build"/{bootloader,partitions,firmware}.bin "$out/$id/"
  cp "${PLATFORMIO_CORE_DIR:-$HOME/.platformio}/packages/framework-arduinoespressif32/tools/partitions/boot_app0.bin" "$out/$id/"
done
