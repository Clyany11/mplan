import torch
from torch.utils.checkpoint import checkpoint as grad_checkpoint
from transformers import AutoModelForCausalLM, BitsAndBytesConfig
import os


class PublicPrivateContrastiveModel(torch.nn.Module):
    """
    domain & sample level soft token under contrastive learning.
    """
    def __init__(self, pretrained_model_name, public_soft_token_count, private_soft_token_count, domain_samples, load_in_4bit=False, use_contrastive=True, contrastive_lambda=1.0):
        super().__init__()
        if load_in_4bit:
            quantization_config = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_compute_dtype=torch.bfloat16,
                bnb_4bit_use_double_quant=True,
                bnb_4bit_quant_type="nf4",
            )
            self.pretrained_llm = AutoModelForCausalLM.from_pretrained(
                pretrained_model_name,
                trust_remote_code=True,
                quantization_config=quantization_config,
            )
        else:
            self.pretrained_llm = AutoModelForCausalLM.from_pretrained(pretrained_model_name, trust_remote_code=True)

        for param in self.pretrained_llm.parameters():
            param.requires_grad = False

        self.public_soft_token_count = public_soft_token_count
        self.private_soft_token_count = private_soft_token_count
        self.domain_samples = domain_samples
        self.hidden_size = self.pretrained_llm.config.hidden_size

        # Domain level soft tokens
        self.public_soft_tokens_embeddings = torch.nn.Embedding(self.public_soft_token_count, self.hidden_size)

        # Sample level soft tokens
        self.private_soft_tokens_embeddings = torch.nn.Embedding(self.domain_samples, self.private_soft_token_count * self.hidden_size)

        # 是否启用对比学习。False 时为「公有 Token-only」消融：仅用公有软 Token 做重建
        self.use_contrastive = use_contrastive
        # 对比项权重（原文 L = L1 + λL2 中的 λ）
        self.contrastive_lambda = contrastive_lambda
        if not use_contrastive:
            # 私有 Token 不参与前向，冻结以避免 DeepSpeed/DDP 报 unused parameters
            self.private_soft_tokens_embeddings.requires_grad_(False)

    def gradient_checkpointing_enable(self, gradient_checkpointing_kwargs=None, **kwargs):
        """
        gradient checkpointing
        """
        # 透传所有参数（不同 transformers 版本会传不同 kwarg，如 v5 的 every_n_layers）
        if gradient_checkpointing_kwargs is not None:
            kwargs["gradient_checkpointing_kwargs"] = gradient_checkpointing_kwargs
        self.pretrained_llm.gradient_checkpointing_enable(**kwargs)

    def forward(self, input_ids, attention_mask, sample_idx, labels=None, **kwargs):
        if labels is None:
            # 兼容旧调用（旧版 dataset 不提供 labels）；新版 dataset 一定传入 labels
            labels = input_ids

        # 验证/推理阶段只走公共 Soft Token 分支，不使用训练集私有 Token
        if not self.training or not self.use_contrastive:
            return self._forward_public_only(input_ids, attention_mask, labels)

        batch_size = input_ids.size(0)

        inputs_embeds = self.pretrained_llm.get_input_embeddings()(input_ids)

        public_soft_token_indices = torch.arange(self.public_soft_token_count, device=inputs_embeds.device).unsqueeze(0).expand(batch_size, -1)
        public_soft_token_embeds = self.public_soft_tokens_embeddings(public_soft_token_indices)

        private_soft_token_embeds = self.private_soft_tokens_embeddings(sample_idx)
        private_soft_token_embeds = private_soft_token_embeds.view(batch_size, self.private_soft_token_count, self.hidden_size)

        loss_public_only, loss_public_private, denominator_matrix = self._compute_losses(
            inputs_embeds,
            attention_mask,
            public_soft_token_embeds,
            private_soft_token_embeds,
            labels,
            sample_idx)

        # Compute contrastive loss
        contrastive_loss, info_nce = self._compute_contrastive_loss(loss_public_only, loss_public_private, denominator_matrix)

        # 记录分项损失，供训练日志判断对比项是否真的在下降（仅诊断用，不参与反传）
        self.last_loss_parts = {
            "L1_public": float(loss_public_only.detach()),
            "L2_public_private": float(loss_public_private.detach()),
            "L2_info_nce": float(info_nce.detach()),
        }

        return {
            "loss": contrastive_loss,
            "loss_public_only": loss_public_only.mean(),
            "loss_public_private": loss_public_private.mean(),
            "loss_contrastive": info_nce.detach(),
            "denominator_matrix": denominator_matrix
        }

    def _forward_public_only(self, input_ids, attention_mask, labels=None):
        """公有 Token-only 消融：仅用公有软 Token 计算重建损失，不做对比。

        labels 由 Dataset 传入（condition 部分已置 -100，仅 target/EOS 被监督）。
        """
        if labels is None:
            labels = input_ids
        batch_size = input_ids.size(0)

        inputs_embeds = self.pretrained_llm.get_input_embeddings()(input_ids)

        public_soft_token_indices = torch.arange(self.public_soft_token_count, device=inputs_embeds.device).unsqueeze(0).expand(batch_size, -1)
        public_soft_token_embeds = self.public_soft_tokens_embeddings(public_soft_token_indices)

        inputs_embeds_public = torch.cat([public_soft_token_embeds, inputs_embeds], dim=1)
        attention_mask_public = torch.cat([torch.ones(batch_size, self.public_soft_token_count, device=inputs_embeds.device), attention_mask], dim=1)
        labels_public = torch.cat([torch.full((batch_size, self.public_soft_token_count), -100, device=input_ids.device), labels], dim=1)

        outputs_public = self.pretrained_llm(
            inputs_embeds=inputs_embeds_public,
            attention_mask=attention_mask_public,
            labels=labels_public
        )
        self.last_loss_parts = {"L1_public": float(outputs_public.loss.detach())}
        return {"loss": outputs_public.loss}

    def _compute_losses(self, inputs_embeds, attention_mask, public_soft_token_embeds, private_soft_token_embeds, labels, sample_idx):
        batch_size = inputs_embeds.size(0)

        # --- Compute CE loss with only public soft tokens ---
        # labels 中 condition 部分已为 -100，仅 target/EOS 参与 CE
        inputs_embeds_public = torch.cat([public_soft_token_embeds, inputs_embeds], dim=1)
        attention_mask_public = torch.cat([torch.ones(batch_size, self.public_soft_token_count, device=inputs_embeds.device), attention_mask], dim=1)
        labels_public = torch.cat([torch.full((batch_size, self.public_soft_token_count), -100, device=labels.device), labels], dim=1)

        outputs_public = self.pretrained_llm(
            inputs_embeds=inputs_embeds_public,
            attention_mask=attention_mask_public,
            labels=labels_public
        )
        loss_public_only = outputs_public.loss

        # --- Compute CE loss with public + private soft tokens ---
        inputs_embeds_public_private = torch.cat([public_soft_token_embeds, private_soft_token_embeds, inputs_embeds], dim=1)
        attention_mask_public_private = torch.cat([torch.ones(batch_size, self.public_soft_token_count + self.private_soft_token_count, device=inputs_embeds.device), attention_mask], dim=1)
        labels_public_private = torch.cat([torch.full((batch_size, self.public_soft_token_count + self.private_soft_token_count), -100, device=labels.device), labels], dim=1)

        outputs_public_private = self.pretrained_llm(
            inputs_embeds=inputs_embeds_public_private,
            attention_mask=attention_mask_public_private,
            labels=labels_public_private
        )
        loss_public_private = outputs_public_private.loss

        # --- ④ Public+Private（无对比）消融：λ=0 时 InfoNCE 对损失与梯度均为零 ---
        # 跳过 batch×batch 的分母矩阵前向（batch 次全量 forward），训练目标严格退化为 L1 + L2。
        if self.contrastive_lambda == 0:
            return loss_public_only, loss_public_private, None

        # --- Compute denominator (sum of CE losses for all other samples) ---
        # 每行 i 是一次全 batch forward（锚点 i 的私有 token 广播到全 batch），
        # logits 形状 (batch, seq, vocab) 且必须保留到反向 → batch=8 时仅 logits 图就 ~19GB。
        # 用 gradient checkpointing 包住：前向不留 logits，反向时重算，显存换时间。
        denominator_matrix = torch.zeros((batch_size, batch_size), device=inputs_embeds.device)
        for i in range(batch_size):
            current_private_embeds = self.private_soft_tokens_embeddings(torch.full((batch_size,), sample_idx[i], device=inputs_embeds.device))
            current_private_embeds = current_private_embeds.view(batch_size, self.private_soft_token_count, self.hidden_size)

            inputs_embeds_denominator = torch.cat([public_soft_token_embeds, current_private_embeds, inputs_embeds], dim=1)
            attention_mask_denominator = torch.cat([torch.ones(batch_size, self.public_soft_token_count + self.private_soft_token_count, device=inputs_embeds.device), attention_mask], dim=1)
            labels_denominator = torch.cat([torch.full((batch_size, self.public_soft_token_count + self.private_soft_token_count), -100, device=labels.device), labels], dim=1)

            if self.training and torch.is_grad_enabled():
                loss_denominator_per_sample = grad_checkpoint(
                    self._denominator_row_loss,
                    inputs_embeds_denominator,
                    attention_mask_denominator,
                    labels_denominator,
                    use_reentrant=False,
                )
            else:
                loss_denominator_per_sample = self._denominator_row_loss(
                    inputs_embeds_denominator, attention_mask_denominator, labels_denominator
                )

            denominator_matrix[i, :] = loss_denominator_per_sample

        return loss_public_only, loss_public_private, denominator_matrix

    def _denominator_row_loss(self, inputs_embeds_denominator, attention_mask_denominator, labels_denominator):
        """锚点私有 token 对全 batch 样本的 per-sample CE（InfoNCE 分母矩阵的一行）。"""
        outputs_denominator = self.pretrained_llm(
            inputs_embeds=inputs_embeds_denominator,
            attention_mask=attention_mask_denominator,
            labels=labels_denominator
        )

        batch_size = inputs_embeds_denominator.size(0)
        shift_logits_denominator = outputs_denominator.logits[..., :-1, :].contiguous()
        shift_labels_denominator = labels_denominator[..., 1:].contiguous()
        loss_fct = torch.nn.CrossEntropyLoss(reduction='none', ignore_index=-100)
        return self._compute_per_sample_loss(shift_logits_denominator, shift_labels_denominator, loss_fct, batch_size)

    def _compute_contrastive_loss(self, loss_public_only, loss_public_private, denominator_matrix):
        """严格 InfoNCE（对齐原文公式 3）：

        每个锚点 S^(i) 的分母 = Σ_{j≠i} p(X^(j) | D, S^(i))，按行 log-sum-exp 后取均值。
        总损失 = L1 + λ·L2，其中 L2 = CE(X|D,S) + log Σ_{j≠i} exp(-CE(X^(j)|D,S^(i)))。
        """
        if denominator_matrix is None:
            # λ=0 消融：无 InfoNCE 项，损失 = L1 + L2
            zero = torch.zeros((), device=loss_public_only.device)
            return loss_public_only + loss_public_private, zero
        batch_size = denominator_matrix.size(0)
        exp_neg = torch.exp(-denominator_matrix)
        diag_mask = torch.eye(batch_size, dtype=torch.bool, device=exp_neg.device)
        # 每行去掉自身（正样本对），得到该锚点的负样本分母
        per_anchor_denom = exp_neg.masked_fill(diag_mask, 0.0).sum(dim=1).clamp_min(1e-9)
        info_nce = torch.log(per_anchor_denom).mean()
        contrastive_loss = loss_public_only + loss_public_private + self.contrastive_lambda * info_nce
        return contrastive_loss, info_nce

    def _compute_per_sample_loss(self, shift_logits, shift_labels, loss_fct, batch_size):
        """Compute per-sample loss"""
        loss_per_token = loss_fct(
            shift_logits.view(-1, shift_logits.size(-1)),
            shift_labels.view(-1)
        ).view(batch_size, -1)

        valid_tokens = (shift_labels != -100).float()
        return (loss_per_token * valid_tokens).sum(dim=1) / valid_tokens.sum(dim=1)
