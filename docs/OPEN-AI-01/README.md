# Design Notes

This folder documents the product and engineering decisions behind the
underwriting platform.

| File | What it explains |
| --- | --- |
| [rules.v0.yaml](rules.v0.yaml) | The underwriting rulebook: 8 material types and 32 checks, each with a phase and a source |
| [组件参数查询.md](组件参数查询.md) | Component model lookup: how a nameplate model becomes public wind / snow / hail parameters |
| [模型通道说明.md](模型通道说明.md) | Multi-model routing, protocol selection, health checks and fallback |
| [照片分类评测.md](照片分类评测.md) | Evaluation method and metrics for photo classification |

## Core design principle

The model reads; the rule engine decides; a human confirms.

The model is treated as an unreliable narrator: it describes what it sees, but
it never produces the final underwriting decision. Every decision is traceable
to a rule, an evidence photo and a source link. When confidence is low, the
system asks for more material instead of guessing.
