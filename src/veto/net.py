"""The network: a small encoder, mean pooling, one head over the verdicts and one over the flags.
Lives in the package so the hook can load trained weights without the training code."""
import torch.nn as nn
from transformers import AutoModel

from .schema import FLAGS, VERDICTS


class Veto(nn.Module):
    def __init__(self, base, attn=None):
        super().__init__()
        self.enc = AutoModel.from_pretrained(base, **({"attn_implementation": attn} if attn else {}))
        h = self.enc.config.hidden_size
        self.drop = nn.Dropout(0.1)
        self.verdict = nn.Linear(h, len(VERDICTS))
        self.flags = nn.Linear(h, len(FLAGS))

    def forward(self, ids, mask):
        x = self.enc(input_ids=ids, attention_mask=mask).last_hidden_state
        pooled = (x * mask.unsqueeze(-1)).sum(1) / mask.sum(1, keepdim=True).clamp(min=1)  # mean pool
        pooled = self.drop(pooled)
        return self.verdict(pooled), self.flags(pooled)
