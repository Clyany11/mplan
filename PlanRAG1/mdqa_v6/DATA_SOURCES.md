# MDQA v3 数据来源

## 原始数据来源
- 海军防空仿真建模公开参数数据集（Markdown文档）
- 美国海军官方资料
- CSIS导弹威胁项目
- GlobalSecurity.org
- CSBA智库报告
- NPS仿真模型

## CSV补充数据来源（v3.1更新）
- **weapons_data.csv**: 红方/蓝方导弹武器扩展数据（55条），包含东风系列弹道导弹、红鸟巡航导弹、ATACMS、鱼叉、LRASM等
- **platforms_data.csv**: 红方/蓝方平台扩展数据（13条），包含055型、052D/DL型、054A型、辽宁舰、山东舰、伯克级各批次等
- **radar_data_1_.csv**: 雷达/传感器装备数据（15条），包含AN/SPY-1系列、AN/SPY-6、AN/SPY-7、AN/APG-77/81、LRDR等

## 数据整合说明
v3.1版本将三个CSV文件数据整合至以下位置：
1. **MySQL**: 新增 `equipment` 表存储雷达数据；`red_missile`/`red_platform`/`blue_ship`/`blue_target`/`threat_spec` 表追加CSV新数据
2. **Neo4j**: 新增 `Equipment` 节点类型和 `配备雷达` 关系类型；扩展搭载/装备/可拦截关系
3. **向量数据库**: 新增装备参数和平台参数文档（EQ01-EQ03, PL01-PL02）
4. **问答集**: 基于扩展数据重新生成（226条，原45条）
