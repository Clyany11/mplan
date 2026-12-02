# MPlanRAG Decision Dataset V3.0（100 场景 × 10 题 = 1,000 题终版）

面向防空反导作战仿真推演环境的 **100 个连贯精品场景 × 每场景严格 10 题（2 L1 + 3 L2 + 5 L3）= 1,000 题** 高质量三级动态决策基准数据集（红 50 : 蓝 50，48/48 主防御地点全覆盖，内置 60 对跨时点决策翻转配对 + 40 个真实五波次新增轨迹场景）。

## 目录结构

```text
MPlanRAG_Decision_Dataset_V3.0/
├── build_v3.py                            # 可复现构建脚本（seed=20261201）
├── validate_v3.py                         # 12 项质量、口径一致性、翻转验真与盲审零未来引用校验
├── independent_verify_v3.py               # 独立 SQLite + 规则引擎 1,000/1,000 全量复算
├── diversity_audit_v3.py                  # V2.4 vs V3.0 量化多样性审计
├── docs/DATASET_CARD_V3.md                # 数据集卡片与实测对比表
└── dataset/
    ├── manifest.json                      # 全局清单与知识底座 SHA-256 指纹
    ├── kb_snapshot.json                   # 静态知识底座统一快照
    ├── scenario_index.json                # 100 个连续场景索引（SCN_000001..SCN_000100）
    ├── temporal_flip_pairs.json           # 60 对经实证验证的跨时点状态翻转配对清单
    ├── questions_visible.json             # 全量 1,000 道公开题目
    ├── gold_hidden.json                   # 全量 1,000 道金标准答案与轨迹
    ├── validation_report.json             # 12/12 通过校验报告
    ├── independent_validation_report.json # 1,000/1,000 独立复算报告
    ├── diversity_report.json              # V2.4 vs V3.0 多样性对比报告
    ├── agent_visible/                     # 导出给 Agent 的静态公开包
    └── scenarios/SCN_000001..SCN_000100/  # 100 个场景目录（每场景 7 个文件，严格 10 题）
```

详见 [docs/DATASET_CARD_V3.md](docs/DATASET_CARD_V3.md)。
