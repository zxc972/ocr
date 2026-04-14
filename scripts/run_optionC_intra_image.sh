#!/bin/bash
#SBATCH --job-name=xiangtie_optionC_intra
#SBATCH --partition=gpu
#SBATCH --gres=gpu:tesla:1
#SBATCH --cpus-per-task=10
#SBATCH --mem=32G
#SBATCH --time=02:00:00
#SBATCH --output=slurm_optionC_intra_%j.out
#SBATCH --error=slurm_optionC_intra_%j.err

set -euo pipefail
PROJECT_DIR="/home/users/astar/gis/tpcongs/scratch/OCR/xiangtieOCR2.0/xiangtieOCR2.0_2026.4.8/Text_extraction_11_16"
TEMPLATE_DIR="/home/users/astar/gis/tpcongs/scratch/OCR/templates"
ENV_DIR="/home/users/astar/gis/tpcongs/scratch/envs/xiangtie_ocr"

export LLM_PROVIDER="${LLM_PROVIDER:-qwen}"
export DASHSCOPE_API_KEY="${DASHSCOPE_API_KEY:-}"
export LLM_API_BASE="${LLM_API_BASE:-https://dashscope.aliyuncs.com/compatible-mode/v1}"
export LLM_MODEL="${LLM_MODEL:-qwen3.6-plus}"
export PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK="${PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK:-True}"

if [ -z "${DASHSCOPE_API_KEY}" ]; then
  echo "DASHSCOPE_API_KEY 未设置"
  exit 1
fi
export XIANGTIE_TEMPLATE_DIR="${TEMPLATE_DIR}"

# Option C: self-supervised intra-image glyph consistency, no learned priors
export ENABLE_GLYPH_DISAMBIGUATION=0
export DISABLE_FIELD_CORRECTION=1
export USE_CTC_RERECOG=1
export USE_CTC_CHAR_BOXES=1
export USE_NOISY_CHANNEL=0
export USE_NOISY_CHANNEL_GATED=0
export USE_MULTI_REC=0
export USE_LLM_RESCORE=0

module load cuda/11.8.0 2>/dev/null || true
source "${ENV_DIR}/bin/activate"

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Option C: self-supervised intra-image glyph"
cd "${PROJECT_DIR}"
python -u run_optionC_intra_image.py \
    --val-dir "${PROJECT_DIR}/XT_dataset_val" \
    --gt-dir  "${PROJECT_DIR}/test_results_llm" \
    --template-dir "${TEMPLATE_DIR}" \
    --output-dir "${PROJECT_DIR}/test_results_optionC_mosaics"
echo "[$(date '+%Y-%m-%d %H:%M:%S')] Done"
