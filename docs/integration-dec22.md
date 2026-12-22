# 12 月 22 日交付候选（本地集成）

基线：主仓 main bc64cfc3；包含已合入 #4、#5/#6；合并草稿 #7、#8 后修复数据迁移编号冲突和 HTTP 装配。未经主仓维护者确认，不直接合并。

## 启动

```bash
python -m mvp.app --host 127.0.0.1 --port 18765 --db ./demo-integration.db
```

默认使用无凭据的规则解析器（演示用）；按项目已有环境变量配置真实模型。打开 http://127.0.0.1:18765/ 进入真实数据库版，/prototype 为原手账设计预览（不读取真实数据）。示例：`待办：毕业论文；今天日记：和朋友聊天很开心。`。可创建习惯、打卡、确认经验、明日计划，保存提醒。周回顾仅显示已具备证据的统计，实际完成数待②提供完成事实接口。

本地测试（不要对已有数据库执行 reset）：

```bash
python -m unittest discover -s mvp/tests -q
python -m unittest discover -s tests/acceptance -q
python -m unittest tests.acceptance.test_integrated_delivery.IntegratedDeliveryTest.test_integrated_channels_and_life -v
```

## 交付前必须确认

- 这是单进程装配，尚未达成 A/B/C 三服务网络边界。原设计页面仍保留，真实交互使用简化 H5。
- 新建数据库或由主仓/独立 #7 的数据库升级；独立 #8 已使用版本 002 的数据库需备份后专门迁移，启动会拒绝直接覆盖。
- 公网部署必须设置 AUTH_REQUIRED=true、SESSION_COOKIE_SECURE=true、HTTPS 反代、PUBLIC_BASE_URL、WECHAT_TOKEN 和项目所需凭据。未认证的本地演示模式不可公开部署。
- 真机检查公众号回调、令牌登录、两个不同账号隔离、真实模型输出、发送审计；提醒本次仅验证保存，调度与真实主动触达未经公网验证。
- 追踪与复核导出见 role-three-handoff.md。未验证完整删除、真实发送覆盖率、生产稳定性或全部模型意图；回归标注不等于微调。
- 合并建议：以此整合 PR 一次合并 #7/#8，而不是重复合并原草稿；先复核差异和 CI。
