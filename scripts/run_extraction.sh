#!/bin/bash
#SBATCH --job-name=xiangtie_clean_test
#SBATCH --partition=gpu
#SBATCH --gres=gpu:tesla:1
#SBATCH --cpus-per-task=10
#SBATCH --mem=32G
#SBATCH --time=02:00:00
#SBATCH --output=slurm_clean_%j.out
#SBATCH --error=slurm_clean_%j.err

set -euo pipefail
# Absolute paths so SLURM runtime dir doesn't affect us.
PKG_ROOT="/home/users/astar/gis/tpcongs/scratch/OCR/xiangtieOCR2.0/xiangtie_ocr_clean"
PROJECT_DIR="${PKG_ROOT}/src"
ENV_DIR="/home/users/astar/gis/tpcongs/scratch/envs/xiangtie_ocr"

# Data (not in the package to keep size down)
VAL_DIR="/home/users/astar/gis/tpcongs/scratch/OCR/xiangtieOCR2.0/xiangtieOCR2.0_2026.4.8/Text_extraction_11_16/XT_dataset_val"
TEMPLATE_DIR="/home/users/astar/gis/tpcongs/scratch/OCR/templates"

export LLM_PROVIDER="${LLM_PROVIDER:-qwen}"
export DASHSCOPE_API_KEY="${DASHSCOPE_API_KEY:-}"
export LLM_API_BASE="${LLM_API_BASE:-https://dashscope.aliyuncs.com/compatible-mode/v1}"
export LLM_MODEL="${LLM_MODEL:-qwen3.6-plus}"
export PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK="${PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK:-True}"
export XIANGTIE_TEMPLATE_DIR="${TEMPLATE_DIR}"

if [ -z "${DASHSCOPE_API_KEY}" ]; then
  echo "DASHSCOPE_API_KEY 未设置"
  exit 1
fi

module load cuda/11.8.0 2>/dev/null || true
source "${ENV_DIR}/bin/activate"

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Cleaned code verification run"
cd "${PROJECT_DIR}"
python -u run_extraction.py \
    --val-dir  "${VAL_DIR}" \
    --gt-dir   "${PKG_ROOT}/gt" \
    --template-dir "${TEMPLATE_DIR}" \
    --output-dir "${PKG_ROOT}/results_cleaned"
echo "[$(date '+%Y-%m-%d %H:%M:%S')] Done"
