# 规则引擎（OPEN-AI-01）

把材料包识别结果变成核保结论和报告。**全部结论来自规则表**，业务改规则不需要改代码。

## 用法

```bash
python -m engine.cli samples/case_b_reject.json              # 输出 Markdown 报告
python -m engine.cli samples/case_c_conditional.json --json  # 输出结构化 JSON
python -m engine.cli <结果.json> --out 报告.md --phase 1      # 写入文件
python tests/test_engine.py                                  # 跑四套样例自测
```

## 输入格式（识别结果 JSON）

```json
{
  "case_id": "CASE-A",
  "applicant": { "insured_name": "", "insured_address": "", "policy_start_date": "" },
  "site": { "province": "", "city": "", "history_max_hail_mm": 25 },
  "materials": [
    {
      "id": "M1",
      "provided": true,
      "files": ["a.jpg", "b.jpg"],
      "confidence": 0.94,
      "checks": {
        "M1-1": {
          "signal": "hit",
          "labels": ["涉水"],
          "confidence": 0.89,
          "evidence": { "file": "a.jpg", "location": "画面左侧", "quote": "紧邻河道水面" }
        }
      }
    }
  ]
}
```

要点：

- `signal` 会拼成 `on_<signal>` 去规则表里查结论。例如 `signal: "hit"` 匹配规则里的 `on_hit: 拒保`。
- 一条检查项可以给多个信号：`"signals": ["insufficient", "insufficient_with_condition"]`。
- **没有给 signal 就是通过**，所以干净的材料只需要写 `confidence` 和 `evidence`。
- `confidence` 低于规则表 `low_threshold`（默认 0.6）时，系统不出具核保结论，改为"建议补材"。

## 结论口径

| 结论 | 含义 |
| --- | --- |
| 通过 | 该项无风险 |
| 提示 / 预警 | 不拦截，但写入报告给核保人看 |
| 附加条件 / 加费 | 有风险但可承保，需加费或加免责条款 |
| 拦截 / 不承保 | 按规则不能按标准条件承保 |
| 拒保 | 硬性拒保，命题底线，不做变通 |
| 建议补材 | 材料缺失或置信度不足，不出结论 |

综合核保意见的合成规则：

1. 只要出现拒保级风险点，总体就是**拒保**（低置信度也挡不住拒保，但会标注"建议人工复核"）。
2. 没有拒保但材料缺失或置信度不足 → **建议补材**。
3. 其余按最严重的风险点输出：附加条件 / 加费 / 加费 + 附加条件 / 承保。

## 目录

- `ruleset.py` 读规则表并校验
- `evaluator.py` 规则匹配与结论合成
- `report.py` 报告渲染（Markdown / JSON）
- `cli.py` 命令行入口
