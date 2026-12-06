# 文档索引

> 版本：v1.3
> 本目录存放 FireRedASR2S POC 的设计、实现、数据、部署与演化文档。

---

## 1. 文档地图

| 文档 | 内容 | 适合谁 |
| --- | --- | --- |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | 正式方案、三语选型、状态机、参数、质量目标 | 架构/决策 |
| [`POC.md`](POC.md) | 当前 POC 范围、接口、配置、实测与运行方式 | 开发/验收 |
| [`EVOLUTION.md`](EVOLUTION.md) | 从第一版 POC 到当前阶段的技术演化、生产化踩坑与经验 | 学习/复盘 |
| [`DATA.md`](DATA.md) | 个人听写/会议全文的数据采集、标注、划分与校验规范 | 数据/评测 |
| [`RECORDER.md`](RECORDER.md) | 桌面录音器协议、跨机器部署、Windows 打包 | 前端/使用 |
| [`DOCKER.md`](DOCKER.md) | CPU/GPU 后端镜像、运行、端口与模型缓存 | 部署/运维 |
| [`VIDEO_SCRIPT.md`](VIDEO_SCRIPT.md) | 十分钟三语语音转写/即时翻译视频文案、成本讲解与录制清单 | 内容/演示 |
| [`convention/`](convention/) | 编码、提交、安全、日志、并发与 AI 应用规约 | 开发/评审 |

---

## 2. 推荐阅读顺序

### 第一次了解项目

1. `ARCHITECTURE.md`
2. `POC.md`
3. `EVOLUTION.md`

### 要改代码

1. `convention/00-编码规约.md` 与相关安全/并发规约
2. `POC.md`
3. `DOCKER.md`（如果涉及后端镜像）
4. `RECORDER.md`（如果涉及前端）

### 要做数据/评测

1. `DATA.md`
2. `POC.md` 的评测部分
3. `EVOLUTION.md` 中的指标与域偏移经验

### 要部署

1. `DOCKER.md`
2. `POC.md` 的启动/健康检查
3. `RECORDER.md` 的连接地址

---

## 3. 编码规约

`docs/convention/` 是本项目的编码与设计约束：

- `00-编码规约.md`：修改即验证、精准修改、DRY、简洁优先。
- `01-提交信息规约.md`：Conventional Commits；AI 提交加 `[AI]`。
- `02-安全规约-代码.md` / `02-安全规约-设计.md`：输入校验、最小权限、凭证与错误处理。
- `03-日志与可观测性.md`：敏感信息、结构化日志、追踪 ID。
- `04-并发·资源·幂等.md`：资源释放、竞态、幂等、重试退避。
- `AI应用开发通用防翻车原则与检查清单.md`：确定性闸门、分层校验、熔断与人工兜底。

## 4. 文档约定

- 文档使用中文 Markdown。
- 架构与流程优先使用 Mermaid。
- 术语首次出现时用括号解释。
- 不写参考项目；过程/历史统一记录在仓库根目录 `progress.md`。
- 修改文档时同步更新版本号，不维护 revision log。
