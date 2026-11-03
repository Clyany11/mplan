#!/bin/bash
# DOMINO 军事防空问答软 Token 训练
source ~/miniconda3/bin/activate domino

LLM_MODEL="${LLM_MODEL:-Qwen/Qwen2.5-Coder-1.5B-Instruct}"
TRAIN_DATA="./data/train_military.jsonl"
VALID_DATA="./data/valid_military.jsonl"
OUTPUT_DIR="./outputs/contrastive_military"

PUBLIC_SOFT_TOKEN_COUNT=256
PRIVATE_SOFT_TOKEN_COUNT=256
EPOCH=3

deepspeed --master_port 1115 --include localhost:0 train_contrastive.py \
    --model_name_or_path "${LLM_MODEL}" \
    --use_fast_tokenizer True \
    --train_data_path "${TRAIN_DATA}" \
    --valid_data_path "${VALID_DATA}" \
    --save_strategy "no" \
    --max_seq_len 512 \
    --public_soft_token_count ${PUBLIC_SOFT_TOKEN_COUNT} \
    --private_soft_token_count ${PRIVATE_SOFT_TOKEN_COUNT} \
    --output_dir "${OUTPUT_DIR}" \
    --overwrite_output_dir True \
    --deepspeed ../configs/ds_z2.json \
    --gradient_checkpointing True \
    --num_train_epochs ${EPOCH} \
    --per_device_train_batch_size 1 \
    --gradient_accumulation_steps 2 \
    --learning_rate 1e-3 \
    --lr_scheduler_type "linear" \
    --warmup_steps 50 \
    --bf16 True \
    --logging_strategy "steps" \
    --logging_steps 10 \
    --logging_dir "${OUTPUT_DIR}/logs" \
    --report_to "none" \
    --evaluation_strategy "no" \
    --per_device_eval_batch_size 1
