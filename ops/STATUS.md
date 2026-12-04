# LCEDA-Preflight 运行状态

- **阶段**：Phase 2a · v0.1 Sprint 1（L1 保底包）
- **最新状态（2026-12-03）**：分支 `feat/v0.1-ir-and-rules` 已完成 L0（`lceda-pro` 安全桥接 + 离线 `.esch2` 解析 + 与客户端 Protel2 网表交叉校验）、L1（R01–R12 十二条确定性规则，见 `docs/RULES_CATALOG.md`）、CLI `preflight check`，以及 TC-01 / TC-05 / TC-06 与 12 条规则正反例测试。demo555：18 网络 / 66 引脚、与客户端网表一致、0 ERROR、原工程 SHA256 不变。
- **复核状态**：`CROSS_FAMILY_VERIFIED`——已由 **Gemini 4 Neon High** 完成独立代码复核与实机复跑（`121/121 pytest` 全过、离线与联机 `preflight check` 退出码 0、客户端网表 18 网络 / 66 引脚 100% 一致、0 残留 CLI 会话；并补齐 `.gitignore` 屏蔽内部隐私笔记与 `out/` 输出目录），已合并 `main` 并发布 `v0.1.0`。
- **下一步**：P2a 余项——补齐剩余 4 套参考工程（TP4056 / CH340 / ESP32-C3 / STM32）与 ≥60 题故障注入基准集（检出率 ≥90%、干净工程 ERROR 误报 = 0），向 `v0.2.0` 推进。

## 常用命令

```bash
make venv                                     # 建 .venv（借系统 pytest）
make test                                     # 离线单测
make test-extract                             # 真客户端联机测试（无客户端自动跳过）
make bench-rules                              # 规则耗时
.venv/bin/python -m lceda_preflight check fixtures/demo555/demo555.eprj3 --offline
```

退出码：0 通过 / 1 有 ERROR（可用 `--fail-on` 调）/ 2 环境不满足 / 3 工程无法解析 / 4 修复失败已回滚（预留）/ 10 降级告警（与客户端网表不一致）。
