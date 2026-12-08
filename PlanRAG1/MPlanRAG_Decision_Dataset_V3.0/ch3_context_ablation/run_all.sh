#!/usr/bin/env bash
set -euo pipefail

# One-click Chapter-3 5-Condition Controlled Context Ablation Runner
# Example:
#   export OPENAI_BASE_URL="https://api.deepseek.com/v1"
#   export OPENAI_API_KEY="sk-..."
#   MODELS="deepseek-chat" SUBSET=200 bash ch3_context_ablation/run_all.sh

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$ROOT_DIR"

MODELS="${MODELS:-gpt-4o-mini}"
SUBSET="${SUBSET:-200}"
WORKERS="${WORKERS:-4}"
CONDITIONS="${CONDITIONS:-no_context,mysql_only,static_plus_rules,facts_no_rules,oracle_full}"

echo "=== Step 1: Context isolation & anti-leakage audit ==="
python3 ch3_context_ablation/build_ablation_contexts.py

RUN_DIRS=()
for MODEL in $MODELS; do
  SLUG="$(python3 -c "import re,sys; print(re.sub(r'[^A-Za-z0-9._-]+','_',sys.argv[1]).strip('_') or 'model')" "$MODEL")"
  OUT_DIR="ch3_context_ablation/runs/$SLUG"
  echo "=== Step 2: Running 5-condition ablation for model=$MODEL (subset=$SUBSET) ==="
  python3 ch3_context_ablation/run_ablation.py \
    --model "$MODEL" \
    --subset "$SUBSET" \
    --workers "$WORKERS" \
    --conditions "$CONDITIONS" \
    --out-dir "$OUT_DIR"
  RUN_DIRS+=("$OUT_DIR")
done

echo "=== Step 3: Evaluating runs & generating ABLATION_TABLES.md ==="
python3 ch3_context_ablation/evaluate_ablation.py "${RUN_DIRS[@]}" --out-dir ch3_context_ablation/results

echo "Done! Check ch3_context_ablation/results/ABLATION_TABLES.md"
