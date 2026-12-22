# 小日子 · AI 人生助手（Little Days AI Assistant）

本仓库是项目负责人账号下的独立私有主仓库，后续开发、交付和部署以本仓库 `main` 为准。原团队贡献、产品文档与 MIT 许可保留。

- 产品入口：https://47.250.122.9 （微信测试号消息下发一次性登录链接）
- [上线验收报告](docs/production-acceptance-20261222.md)
- [独立仓库核查与交付索引](docs/repository-handover.md)
- [手机验收操作](docs/mobile-acceptance.md)
- [真实模型 12 条合成用例](docs/evaluation/20261222-live/README.md)

## 本地运行（不需要 API Key）

Python 3.10+，运行时仅依赖标准库。私有仓库须先完成 GitHub 授权，不要把访问令牌写入命令或仓库。

```bash
git clone https://github.com/northwaymisty24-afk/little-days-ai-assistant.git
cd little-days-ai-assistant
export LLM_MODE=mock
python -m unittest discover -s mvp/tests -v
python -m unittest discover -s tests/acceptance -v
python -m mvp.app --port 18765
```

Windows PowerShell 使用 `$env:LLM_MODE = "mock"` 替代 export。浏览器打开 http://127.0.0.1:18765。不要在生产数据库运行 demo 或 reset。

## 交付状态（2026-12-22）

| 项目 | 状态 |
| --- | --- |
| 真实公网部署 | 团队上线报告 18/18；微信、H5、令牌登录、账号隔离、服务与 HTTPS 已联通 |
| 模型 | 百炼 qwen3.7-plus，OpenAI 兼容 API；12/12 合成语义用例自动通过，仍需人工复核 |
| 自动化回归 | 当前代码 73/73 单元测试；验收 32 通过、10 跳过 |
| 业务 | 任务、习惯、提醒、对话、日记、周回顾、经验本、标注与追踪及导出代码已迁入；部分手账交互仍为浏览器本地状态 |
| 架构 | 单进程 Python + SQLite，A/B/C 为逻辑职责，不宣称已拆成独立网络服务 |
| 待补验收 | 长期真实试用、定时提醒实收、全部扩展功能与权限边界；合成评测不等于总体模型准确率 |
| 持续集成 | CI 和 Windows 历史部署模板在 ci/workflow-templates/，未自动部署线上 |

## 目录

| 路径 | 用途 |
| --- | --- |
| mvp/ | 后端、模型调用、业务服务、身份、微信、数据库迁移、H5 与素材 |
| docs/ | PRD、SPEC、需求澄清、联调、验收和评测证据 |
| contracts/ | 接口契约 |
| tests/acceptance/、mvp/tests/ | 自动化测试 |
| deploy.sh、deploy/linux/ | Linux 部署、systemd、环境示例 |
| deploy/bluepc/、ci/ | 历史部署工具、发布构建、评估及工作流模板 |

## 部署与安全

当前线上服务使用 Ubuntu 24.04、Nginx、systemd 和 SQLite。见 [部署与交接](docs/urgent-deployment-linux.md) 和 [上线报告](docs/production-acceptance-20261222.md)。私有源码需授权；现有部署不应因迁仓自动重启或替换数据库。环境文件、真实数据库、私钥、API Key、微信密钥、真实登录令牌及用户日志一律不提交。密钥曾暴露时应轮换。模型免费额度耗尽禁止自动转收费。

协作遵循 [CONTRIBUTING.md](CONTRIBUTING.md)。原始许可证见 [LICENSE](LICENSE)。
