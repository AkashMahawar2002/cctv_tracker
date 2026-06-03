#!/bin/bash
# run.sh — One-command pipeline runner
# Usage: bash run.sh [clips_dir] [output_events.jsonl]
# Example: bash run.sh "../CCTV Footage" ../data/events.jsonl

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

CLIPS_DIR="${1:-${PROJECT_DIR}/CCTV Footage}"
OUTPUT="${2:-${PROJECT_DIR}/data/events.jsonl}"
LAYOUT="${PROJECT_DIR}/data/store_layout.json"
POS="${PROJECT_DIR}/data/pos_transactions.csv"
DEVICE="${DEVICE:-cpu}"
MODEL="${MODEL:-yolov8s.pt}"
SKIP_FRAMES="${SKIP_FRAMES:-2}"

echo "=========================================="
echo " Store Intelligence — Detection Pipeline"
echo "=========================================="
echo " Clips dir : $CLIPS_DIR"
echo " Output    : $OUTPUT"
echo " Device    : $DEVICE"
echo "=========================================="

# Truncate existing output
> "$OUTPUT"

python "${SCRIPT_DIR}/detect.py" \
    --clips "$CLIPS_DIR" \
    --layout "$LAYOUT" \
    --pos "$POS" \
    --output "$OUTPUT" \
    --device "$DEVICE" \
    --model "$MODEL" \
    --skip-frames "$SKIP_FRAMES"

echo ""
echo "Events written to: $OUTPUT"
echo "Total events: $(wc -l < "$OUTPUT")"
