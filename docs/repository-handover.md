# 独立仓库交付索引（2026-12-22）

唯一后续维护仓库：https://github.com/northwaymisty24-afk/little-days-ai-assistant（私有，main）。检查基线 `baf538e1f8c2d231ccaee8220f67d4c9164d42a0`。原上线版本为 `af8c4f19a4e90ed5106c031aed566aec36ce2cc7`，仅作历史来源，不再依赖原共享仓库运行。

## 完整性核查
原交付快照 113 个文件；新仓库基线 121 个文件。原文件中 111 个路径存在，唯一移出原位置的两个工作流在 ci/workflow-templates/ 保留，未启用自动部署。新增 deploy.sh、手机验收、真实模型评测数据等，前端、后端、业务、迁移、测试、PRD、SPEC 与素材均存在。对 115 个本地运行文件逐个 Git blob SHA 校验一致；其余两个原始 DOCX 与四个新增评测文件在远程树中确认。原文档和许可证保留。

## 本次复核结果
```bash
LLM_MODE=mock python -m unittest discover -s mvp/tests -q
LLM_MODE=mock python -m unittest discover -s tests/acceptance -q
bash -n deploy.sh
```
73 项单元测试全部通过；验收套件 42 项中 32 通过、10 跳过；脚本语法检查通过。未使用真实密钥、未修改生产数据库或重新部署。真实模型评测为团队留存的 12/12 合成用例自动检查，需人工复核；非本次重新请求模型。公网验收 18/18 为团队实测报告。

## 交付路径
- 产品设计： [PRD](PRD_v0.7.docx)、[SPEC](MVP_SPEC_v1.0.docx)、[补充需求](product-clarifications-and-cases.md)
- 源码： [mvp](../mvp/)、[API 契约](../contracts/openapi.yaml)、[数据迁移](../mvp/migrations/)
- 回归： [单元测试](../mvp/tests/)、[验收测试](../tests/acceptance/)、[评测工具](../ci/evaluate_product.py)
- 实测： [部署验收](production-acceptance-20261222.md)、[真实模型结果](evaluation/20261222-live/)、[手机验收](mobile-acceptance.md)
- 部署： [Linux 脚本](../deploy.sh)、[Linux 单元](../deploy/linux/)、[部署文档](urgent-deployment-linux.md)

## 维护
段婧曦负责项目产品设计、交互及对话规划、真实部署、公众号联通及验收；史舒婷负责规格、最简 MVP、架构协作及原始仓库维护评审；王虹杰负责任务、习惯、提醒和公共数据及路演 PPT；史新羽负责日记、经验、周回顾、标注评估及商业计划书。保留团队贡献和 MIT 许可。后续仅在新仓库维护；对外展示源码须为授权人员开放访问。商业计划书与路演材料另行交付，不将个人联系方式或用户数据放入源码。

已有线上服务仍应保持运行；仓库迁移不是重新部署。下次维护由服务器管理员备份数据库、核对当前 git 版本和 remote、配置私有仓库只读授权，再按已验证的提交更新。不要删除原仓库或覆盖线上环境。
