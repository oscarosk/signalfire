#!/usr/bin/env bash
# Downloads the HumAID event splits used by SignalFire into data/ (git-ignored).
#
# Source: https://huggingface.co/datasets/QCRI/HumAID-events (CC BY-NC-SA 4.0).
# Do not redistribute the downloaded files.
set -euo pipefail

BASE_URL="https://huggingface.co/datasets/QCRI/HumAID-events/resolve/main"
DATA_DIR="$(cd "$(dirname "$0")/.." && pwd)/data"

fetch() {
  local event="$1" split="$2"
  local dest="$DATA_DIR/$event/$split.json"
  mkdir -p "$(dirname "$dest")"
  echo "Fetching $event/$split.json"
  curl -fL --retry 3 --retry-delay 2 -o "$dest" "$BASE_URL/$event/$split.json"
}

for split in train dev test; do
  fetch kerala_floods_2018 "$split"
done

# Second disaster for the generalization run (bench/generalize.py): test split only.
fetch cyclone_idai_2019 test

echo "Done. Files are in $DATA_DIR/kerala_floods_2018 and $DATA_DIR/cyclone_idai_2019"
