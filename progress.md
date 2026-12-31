# Progress

Last updated: 2026-12-20

## 当前状态
- 正式方案 v1.3：默认 FireRedASR2-AED；LLM 仅作为后续精度升级路径，当前不接入。
- **单引擎 AED**：已删除 CTC（配置、下载、Adapter 分支、对比脚本、文档），避免误用；不引入 FunASR。
- **POC MVP 已跑通**：WAV + WebSocket 两条链路，真实 FireRedASR2-AED。
- **桌面录音器已实现并打包**：PyQt6 + WebSocket 客户端；v0.16.0 已由 GitHub Actions 产出。
- **验证集已准备**：`eval/yue/` 20 条粤语、`eval/en/` 20 条英文、`eval/yue_en/` 100 条 MCE、`eval/yue_en_spont/` 153 条 WSYue 自發、`eval/yue_en_dictation/` 100 条 SwitchLingua 听写代理。
- **GPU Docker 已构建**：`firered-asr:gpu`，官方 AED + 本地缓存；最多 3 个 WS 连接；镜像 tar 已导出。
- **官方 AED PyTorch Adapter 已接入**：BF16 + beam10，验证集整体优于 sherpa int8。
- **官方 AED 端到端已跑通**：server + Silero VAD；8.78s 混说音频约 1.5–2.4s 返回；空闲显存约 3.4GB。

## 已验证基线
### sherpa int8 + greedy（CPU）
- 粤语 CER：**11.5%**（`eval/yue`，20 条）
- 英文 WER：**1.1%**（`eval/en`，20 条）
- 粤英混说（100 条）：英文词 F1 **84.3%**、混合 CER **7.2%**（sherpa）
- 汇总：`eval/baseline_aed.json`

### 官方 AED PyTorch（RTX 4090，BF16，beam10）
- 粤语 CER：**4.7%**
- 英文 WER：**0.9%**
- 粤英混说（100 条）：英文词 F1 **87.4%**（P 88.7% / R 86.1%）、混合 CER **6.5%**
- 汇总：`eval/baseline_official_aed.json`
- 原 20 条子集的 n-best 上界：F1 **95.4%**、混合 CER **3.9%**；扩到 100 条后 LM 为 88.4% / 6.0%。
- WSYue 自發 153 条：官方 AED 1-best **71.5% / 10.1%**；MCE LM 退化到 **70.5% / 10.2%**。
- SwitchLingua 个人听写代理 100 条：官方 AED 1-best **88.5% / 6.6%**；MCE LM 退化到 **83.2% / 9.4%**。
- 轻量 n-best 重打分（confidence + 词频）失败：F1 88.6%~88.8%、混合 CER 6.9%，低于 1-best。
- **n-best + 混说 n-gram LM 成功**：100 条混说上 F1 **88.4%**、混合 CER **6.0%**；粤语 CER/英文 WER 保持 4.7% / 0.9%。原 20 条子集 F1 95.4%，说明小集偏乐观；LM 用 2400 条 MCE train 文本训练，排除 100 条评估集。
- held-out 20 条更长混说 sanity check：F1 45.4% → 46.0%，混合 CER 17.3% → 16.7%，正向但绝对值受长句影响。
- 简单 OOV 词表纠错收益有限：F1 90.3% → 90.8%。

## 已完成
- 减少短语碎片：端点 `max_end_silence_ms` 550→900，显示合并 `merge_gap_ms` 1200→1800，标点不再阻断合并。
- 录音器记住最后一次后端地址（QSettings）；命令行 `--url` 覆盖并保存。
- 前端展示校正状态：后端 `ready` 返回 `correction_enabled`/`correction_model`，转写区头部标签实时显示。
- 校正可观测性：`/health` 暴露 `correction_enabled`/`correction_model`；HTTP 错误记录 `http_status` 与 `detail`（如 OpenCode 402 余额不足）。
- 可选外部文本校正：opencode 兼容请求（`x-opencode-*` 头），URL/key/model 环境变量注入，超时回退，保留 `asr_text`/`corrected_text`。
- 视频文案截图素材：`assets/video/recorder-main.png`、`assets/video/recorder-mixed-crop.png`、`assets/video/recorder-subtitle.png`。
- `docs/VIDEO_SCRIPT.md` v1.1：十分钟视频文案；现场演示改为静态截图，新增截图规范与素材清单。
- 编码规约已从 `/data/smart-hub/docs/convention/` 复制到 `docs/convention/`；`AGENTS.md` 与 `docs/README.md` 已建立引用。
- `README.md` v3.24：按当前状态重写：官方 AED、GPU Docker、最多 3 个 WS 连接、单 worker/3 段队列、听写/字幕双模式、FLAC/CSV、文本后处理、统一日志字段、空闲连接、显存上限、cache 释放、10s 硬切与压力脚本；文首增加带星标的 GitHub Star 呼吁。
- `docs/README.md` v1.3：文档索引与推荐阅读顺序，新增视频文案。
- `docs/ARCHITECTURE.md` v1.10：三语（粤/普/英 + 混说）、精度优先方案、3 连接、单 worker/3 段队列边界、日志可观测性。
- `docs/POC.md` v3.12：AED-only POC、官方 AED 对照、端到端、MCE/WSYue/听写代理验证与 n-best LM。
- `docs/EVOLUTION.md` v1.3：从第一版 POC 到当前阶段的完整技术演化、生产化经验与背压复盘。
- `docs/DATA.md` v1.0：个人听写/会议全文的采集、标注、划分与校验规范。
- `docs/RECORDER.md` v2.14：灵枢-录音器 UI、听写/字幕双模式、停止保留窗口、每场 FLAC/CSV、人工校对与 JSONL 导出、3 连接/3 段队列提示、客户端经验与日志字段。
- `docs/DOCKER.md` v1.18：AED-only 镜像、端口、模型挂载、3 连接上限、3 段队列、压力测试、运行经验与日志格式。
- **删除 CTC**：`configs/app_ctc.yaml`、`scripts/compare_backends.py`、sherpa CTC 分支、CTC 下载逻辑均移除。
- 验证集：
  - `eval/yue/`：words.hk，CC BY 4.0，20 条纯粤语。
  - `eval/en/`：LibriSpeech validation.clean，CC BY 4.0，20 条英文。
  - `eval/yue_en/`：MCE，研究用途，100 条粤英混说。
  - `scripts/eval_suite.py`：一次跑三套，输出 CER/WER/英文 P/R/F1、混合 CER；英文按 token 边界匹配。
- 官方 AED：`src/firered_poc/asr/official.py`、`configs/app_official.yaml`、`scripts/setup_official_aed.sh`；模型/代码缓存于 `models/`。
- 后端：`src/firered_poc/`（Silero VAD、segmenter+merge、AED Adapter、postprocess、CLI、WS server）。
- 录音器：`src/firered_recorder/`（PyQt6 + QtMultimedia + WebSocket）。
- 打包：`scripts/build_recorder.py`、`.github/workflows/build-recorder.yml`；Windows exe 已产出。
- Docker：`Dockerfile`（AED-only）、`Dockerfile.local`（只复制 AED/Silero/标点）、`scripts/build_docker_local.sh`。
- 质量门禁：`ruff check .` PASS；`pytest` 101 passed。
- 报告：`/tmp/opencode/reports/`。

## 待办
- [x] 删除 CTC，统一 AED。
- [x] 准备粤语/英文/粤英混说三套验证集与基线。
- [x] 将 POC 从 sherpa int8 greedy 切到官方 AED PyTorch（BF16 + beam5）。
- [x] n-best + 混说 n-gram LM 重打分（100 条 F1 88.4%；原 20 条子集 95.4%）。
- [x] 扩到 100 条同分布混说验证集，确认 20 条明显偏乐观。
- [x] 补 WSYue 自發混说 153 条。
- [ ] 为自發域单独训练/选择 LM，或按场景开关 LM。
- [x] 个人听写/会议全文数据采集、标注、划分与校验规范（`docs/DATA.md`）。
- [x] 接 SwitchLingua 个人听写公开代理 100 条（非真实听写）。
- [x] GPU Docker 配置：官方 AED + 本地模型/代码缓存。已构建 `firered-asr:gpu`，健康检查与录音器 E2E 通过；本机因 Docker Hub 基础镜像拉取超时，使用本地 `vllm-app` CUDA 基础镜像，镜像约 30.4GB。
- [x] 3 连接上限：后端 3 个连接成功，第 4 个 `SERVER_BUSY`/1013；前端保留提示不自动重试。
- [x] 单 ASR worker + 每连接 3 个待处理段；队列满 `QUEUE_FULL`/1013，reader 与推理解耦。
- [x] 协议校验：非法 JSON、未 start 发音频、重复 start、未知类型返回 `PROTOCOL_ERROR`/1008。
- [x] 3 路并发实测：8.78s 音频约 3.5s，CPU 峰值约 1.46 核、内存约 4.36GB。
- [x] GitHub Actions `build-recorder` 构建 v0.12.0 成功（run 46426117154，artifact 约 104MB）。
- [x] GitHub Actions `build-recorder` 构建 v0.13.0 成功（run 46436662629，artifact 约 104MB；日志可追踪版本）。
- [x] GitHub Actions `build-recorder` 构建 v0.14.0 成功（run 46994305873，artifact 约 104MB；含 3 段队列与协议错误处理）。
- [x] GitHub Actions `build-recorder` 构建 v0.15.0 成功（run 52901341302，artifact 约 104MB；含校正状态展示与 HTTP 错误详情）。
- [x] GitHub Actions `build-recorder` 构建 v0.16.0 成功（run 52921712197，artifact 约 104MB；记住最后一次后端地址）。
- [x] Docker GPU 镜像重新导出（含统一日志、3 段队列、协议校验与 opencode 兼容外部文本校正）：`dist/firered-asr-gpu.tar.gz`，sha256 `547c75aa320c5b142751359106c38fb5b8ee55526b4d24a03a09fabf970a3c50`。
- [x] 后端每 30s 打印 `[connections] active=N`；`/health` 返回 `active_connections`。
- [ ] 采集个人听写 pilot 100–200 条，并用单句 harness 跑基线。
- [ ] 采集会议 pilot 3 场，并用全文/切分 harness 跑基线。
- [ ] 用 `eval_suite.py` 对比官方 AED 与当前基线，重点看粤语 CER、英文 WER、英文召回。
- [ ] 重建 Docker 镜像（AED-only）并复测。
- [ ] 真实 Windows 双击冒烟、真机麦克风冒烟。
- [ ] 补自發粤英对话验证集。
- [ ] 工程化：server 重试/超时、并发压测、生产部署。

## 经验教训
- OpenCode Go 订阅必须走 `/inference/go/openai/v1` 并带 `x-opencode-org-id`，否则打到余额网关返回 402；文本校对用不推理的 `glm-5.3-flash`。
- 外部模型网关可能只认特定客户端：通过环境变量配置 URL/key，请求头模拟 opencode 调用，同时保留确定性闸门与回退。
- 日志不齐/格式不统一会直接拖慢定位：统一 `event= key=value`、ISO 时间、`session_id`、段 ID、耗时和异常类型；错误堆栈只进日志，不把正文/PII 写入日志。
- 单测通过 != 真实前端通过：CPU sherpa/短音频/无长连接的测试覆盖不到 GPU AED、长段和 Qt 生命周期。
- 显存看峰值与缓存，不是权重：BF16 权重 2.2GB，8.78s 峰值约 11.3GB，18.9s 长段曾 OOM；先做 10s 硬切和 cache 释放，再谈量化。
- 连接并发 != 推理并发：3 个 WS 连接共享一个全局锁，ASR 串行；第 4 个连接必须显式 `SERVER_BUSY`/1013。
- 错误事件可能丢失：前端必须同时识别 `error` 事件和关闭码 1013，不能只依赖 transport 异常。
- Qt 停止必须异步且保留错误状态：不要延迟删除仍可能发信号的 QThread，不要让 `_on_client_finished` 覆盖 busy/ASR 错误。
- 先验证再打包：lint → pytest → 3+1 联调 → 3 路压测 → GitHub Actions/镜像导出。

## 风险 / 阻塞
- CPU 路径仍是 sherpa int8 + greedy；GPU 默认已是官方 AED。
- MCE 仅限研究，商用需授权；全部来自 train split，不是官方测试集。
- 验证集偏朗讀/半自發，不能完全代表真实港式粤英对话。
- `eval/en` 是 native English，不是香港口音英文。
- AED CPU 推理较慢；官方 beam/LM 需要 GPU 更合适。
- 当前 3 连接上限是连接数，不是推理并行度；推理仍串行。
- 录音器包只含客户端，不含后端与模型；当前版本 v0.16.0。
- 当前容器无真实麦克风；录音器麦克风链路仅做设备枚举/格式转换/offscreen GUI 验证。
- 未做代码签名；Windows SmartScreen 可能拦截。
- 本仓库当前 pytest 为 101 passed（含严格评测、LM、官方 AED/Docker、数据校验、录音器 FLAC/CSV/字幕/日志、文本后处理、空闲连接、3 连接上限、显存上限、cache 释放、长时 WS 压力脚本与前端异常回归）。
