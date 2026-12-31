# FireRedASR2S 后端 Docker 镜像

> 版本：v1.23
> 目标：把后端依赖、配置和模型打包成镜像，服务器只需 `docker run` 即可提供 WebSocket API。
> 录音器仍在 Windows/本机独立运行，通过 `ws://<宿主机IP>:8000/ws` 连接。

---

## 1. 镜像内容

| 镜像 | 基础 | 推理 | 用途 |
| --- | --- | --- | --- |
| `firered-asr:latest` | `python:3.10-slim` | sherpa ONNX CPU | 轻量回归/无 GPU |
| `firered-asr:gpu` | `pytorch/pytorch:2.10.0-cuda12.8-cudnn9-runtime` | 官方 AED PyTorch BF16 | 精度优先/GPU 服务器 |

GPU 镜像使用本地缓存：

- 模型：`models/FireRedASR2-AED`（约 4.7GB 权重）
- 上游代码：`models/FireRedASR2S-code`
- Silero VAD、标点模型
- 构建时不下载模型；只拉基础镜像（可覆盖 `BASE_IMAGE`）

---

## 2. 架构

```mermaid
flowchart LR
    R["Windows 录音器"] -- "ws://宿主机IP:8000/ws" --> P["Docker 端口映射 8000:8000"]
    P --> C["容器内 FastAPI:8000"]
    C --> M["AED + Silero VAD + 标点"]
```

---

## 3. 构建

```bash
cd FireRedASR2S
docker build -t firered-asr:latest .
```

- 首次构建会下载 AED + Silero + 标点（约 1.2GB），耗时取决于网络。
### 3.1 使用本机模型构建（不下载）

本机已有 `models/`，直接烤进镜像：

```bash
bash scripts/build_docker_local.sh
```

等价的手工命令（需要 Docker BuildKit）：

```bash
docker build --build-arg SKIP_MODELS=1 -t firered-asr:base .
docker build --build-context models=./models -f Dockerfile.local -t firered-asr:latest .
```

- 脚本会检查 `models/` 里是否有 AED、Silero、标点；缺失会提示先下载。
- 不访问网络下载模型；本机模型原样复制进 `/app/models`。
- 镜像约 1.6GB（AED + Silero + 标点）。

### 3.2 GPU 后端（官方 AED，本地缓存）

```bash
bash scripts/build_docker_gpu_local.sh
docker run -d --gpus all --name firered-asr-gpu \
  -p 8000:8000 --restart unless-stopped \
  -e FIRERED_GPU_MEMORY_FRACTION=0.75 \
  firered-asr:gpu
```

等价命令：

```bash
DOCKER_BUILDKIT=1 docker build \
  --build-context models=./models \
  -f Dockerfile.gpu \
  -t firered-asr:gpu .
```

- 默认配置 `configs/app_docker.yaml`：官方 AED、BF16、beam10、1-best。
- 如果 Docker Hub 拉取基础镜像失败，可用本机已有 CUDA PyTorch 镜像覆盖 `BASE_IMAGE`；本机实测用 `vllm-app:cuda12.8-v0.11.2-compile-fixed` 构建成功，镜像约 **30.4GB**。
- 不默认套 MCE LM：它在 WSYue/SwitchLingua 上会退化。
- 运行必须带 `--gpus all`；宿主机需 NVIDIA Container Toolkit。
- 前台协议不变，录音器仍填 `ws://<宿主机IP>:8000/ws`，无需改代码。

### 3.3 只挂载模型，不烤进镜像

```bash
docker build --build-arg SKIP_MODELS=1 -t firered-asr:local .
```

运行该镜像时把模型目录挂进去：

```bash
docker run -d --name firered-asr \
  -p 8000:8000 \
  -v "$(pwd)/models:/app/models:ro" \
  --restart unless-stopped \
  firered-asr:local
```

---

## 4. 运行

```bash
docker run -d \
  --name firered-asr \
  -p 8000:8000 \
  --restart unless-stopped \
  firered-asr:latest
```

查看启动信息：

```bash
docker logs -f firered-asr
```

应看到：

```text
==================================================================
 FireRedASR2S ASR backend
 ASR backend : firered_aed
 VAD backend : silero
 WebSocket endpoints:
   ws://172.17.0.2:8000/ws
==================================================================
```

> 容器内看到的 `172.x` 是容器 IP；Windows 录音器不要填这个，填 **宿主机 LAN IP**。

健康检查：

```bash
curl http://127.0.0.1:8000/health
docker inspect --format '{{.State.Health.Status}}' firered-asr
```

### 4.1 不需要 Docker Compose

单容器直接用 `docker run` 即可。等以后加入队列、缓存、多副本或 GPU Worker 池时，再考虑 compose / Kubernetes。

---

## 5. 录音器连接

Windows 录音器「后端」填：

```text
ws://<宿主机LAN-IP>:8000/ws
```

例如：

```text
ws://192.168.1.20:8000/ws
```

- 不要填容器 IP `172.17.x.x`。
- 不要填 `127.0.0.1`（除非录音器也在同一台机器）。
- 宿主机防火墙放行 8000/TCP。

---

## 6. 端口与配置

### 换宿主机端口

```bash
docker run -d --name firered-asr -p 8001:8000 --restart unless-stopped firered-asr:latest
```

录音器改成：

```text
ws://<宿主机IP>:8001/ws
```

### 修改配置

两种方式：

1. 重新构建镜像（配置已烤进镜像）。
2. 挂载配置目录：

```bash
docker run -d --name firered-asr \
  -p 8000:8000 \
  -v "$(pwd)/configs:/app/configs:ro" \
  firered-asr:latest
```

---

### 6.1 长时压力测试

使用真实 WebSocket 循环推流：

```bash
PYTHONPATH=src python3 scripts/soak_ws.py \
  --url ws://127.0.0.1:8000/ws \
  --wav eval/yue_en/audio/yue_en_004.wav \
  --duration 300
```

- 默认按实时 20ms 帧发送
- 输出 final 数、error 数、耗时
- 出现 error 时退出码为 1
- 可加 `--no-realtime` 做快速压力测试

## 7. 资源与限制

| 项 | 说明 |
| --- | --- |
| CPU | CPU 镜像为 sherpa int8；GPU 镜像需 `--gpus all` |
| GPU | `firered-asr:gpu` 使用 PyTorch CUDA；可用 `FIRERED_GPU_MEMORY_FRACTION` 限制显存上限；默认每次推理后释放 CUDA cache |
| 镜像体积 | CPU `SKIP_MODELS=1` 约 289MB；GPU 镜像含 4.7GB 官方权重；本机本地 CUDA 基础镜像构建约 30.4GB，换瘦基础镜像可减小 |
| 并发 | 最多 3 个 WS 连接；单进程 + 单模型，推理串行；第 4 个连接返回 `SERVER_BUSY` |
| 安全 | 无鉴权、无 TLS；仅建议可信局域网 |
| 更新模型 | 重新 `docker build`（加 `--no-cache` 可强制重下） |

### 7.1 3 连接与并发实测

测试条件：

- 镜像 `firered-asr:gpu`，官方 AED、BF16、beam10、1-best
- 8.78s 粤英混说音频
- 最多 3 个录音器客户端同时推送
- 容器未设置 CPU/内存上限
- 当前上限为 3 个 WS 连接；第 4 个返回 `SERVER_BUSY`

| 指标 | 实测 |
| --- | ---: |
| 3 路总耗时 | 约 **5.4s** |
| CPU 峰值 | 约 **1.46 核**（Docker `CPU%` 146%） |
| 容器内存 | 约 **4.36GB** |
| GPU 显存 | 约 **3.4GB**（空闲） |

推荐启动参数：

```bash
docker run -d --gpus all \
  --name firered-asr-gpu \
  -p 8000:8000 \
  --cpus=4 \
  --memory=16g \
  --memory-swap=16g \
  --shm-size=2g \
  -e FIRERED_GPU_MEMORY_FRACTION=0.75 \
  --restart unless-stopped \
  firered-asr:gpu
```

- 3 连接：**4 核 / 16GB**；8GB 在模型加载阶段可能 OOM。
- 显存上限可用 `-e FIRERED_GPU_MEMORY_FRACTION=0.75` 覆盖；0.75 在 24GB 卡上约 18GB。
- 每次推理后 `torch.cuda.empty_cache()`：实测 allocated≈2.2GB、reserved≈2.4GB，空闲整卡约 3.4GB；3 连接 8.78s 无 OOM。
- 硬切上限已改为 10s；此前 18.9s 长段在 beam10 + 18GB 上限下会 OOM。
- 会议长流或更稳：CPU 提到 **6 核**。
- Docker 默认不限制 CPU/内存，会按需占用宿主机资源；生产建议显式限制。
- 当前仍是单模型串行推理，超过 3 个连接会被拒绝。

### 7.2 运行经验

- **不要用权重大小估算峰值**：BF16 权重约 2.2GB，但 8.78s 推理峰值约 11.3GB；量化权重不能解决激活/beam/cache 的峰值。
- **长段优先限制**：18.9s 长段曾在 18GB 上限下 OOM；当前硬切 10s，长音频必须单独压测。
- **连接数不是推理并行度**：3 个 WS 连接共享一个全局推理锁，实际仍是串行排队。
- **错误要看后端堆栈**：`1011`/连接关闭可能是 ASR OOM 的结果，不是 keepalive 根因；先查 `ASR failed` 日志。
- **先验证再导出**：lint、单测、3+1 连接、3 路压力测试通过后再 `docker save`。

---

### 7.4 可选外部文本校正（opencode 兼容）

默认关闭。通过环境变量开启后，后端对每句 `final` 额外调用一次外部大模型做文本校正：

```bash
docker run -d --gpus all \
  -p 8000:8000 \
  -e FIRERED_CORRECTION_ENABLED=1 \
  -e FIRERED_CORRECTION_BASE_URL=https://your-gateway/v1 \
  -e FIRERED_CORRECTION_API_KEY=your-key \
  -e FIRERED_CORRECTION_MODEL=your-model \
  firered-asr:gpu
```

环境变量（全部可选，除开启与 URL/模型）：

| 变量 | 说明 |
|---|---|
| `FIRERED_CORRECTION_ENABLED` | `1/true/yes` 开启；默认关闭 |
| `FIRERED_CORRECTION_BASE_URL` | OpenAI 兼容 `/v1` 地址，拼 `/chat/completions` |
| `FIRERED_CORRECTION_API_KEY` | Bearer key；也接受 `OPENCODE_API_KEY` |
| `FIRERED_CORRECTION_MODEL` | 模型 ID，例如 `opencode/claude-sonnet-5` |
| `FIRERED_CORRECTION_TIMEOUT_S` | 超时秒数，默认 2.0 |
| `FIRERED_CORRECTION_OPENCODE_HEADERS` | 默认 `1`，模拟 opencode 请求头；设 `0` 关闭 |
| `FIRERED_CORRECTION_USER_AGENT` | 默认 `opencode/1.19.4` |
| `FIRERED_CORRECTION_CLIENT` | 默认 `cli` |
| `FIRERED_CORRECTION_PROJECT` | 可选 `x-opencode-project` |
| `FIRERED_CORRECTION_EXTRA_HEADERS` | 额外请求头 JSON 对象 |

- 请求头包含 `Authorization: Bearer`、`User-Agent`、`x-opencode-session-id`、`x-opencode-session`、`x-opencode-request`、`x-opencode-client`、`x-session-affinity`、`X-Session-Id`、`X-Title`。
- 校正只写 `corrected_text`，`asr_text` 原样保留；超时或失败自动回退 `asr_text`，不阻塞录音。
- 确定性闸门拒绝解释、Markdown、超长输出；日志只记录长度与原因，不记录正文和 key。

如何确认校正是否生效：

```bash
curl http://127.0.0.1:8000/health
```

返回 `correction_enabled: true` 和 `correction_model` 表示已开启。再看日志：

```bash
docker logs firered-asr-gpu 2>&1 | grep 'event=correction'
```

- `ok=True reason=ok`：校正成功，`corrected_text` 有值。
- `reason=http_402` 或 `event=correction_http_error http_status=...`：上游拒绝，查看 `detail`（例如 OpenCode 余额不足时必须换 Go 模型或充值）。
- `reason=timeout` / `error`：超时或网络失败，已回退 `asr_text`。

### OpenCode Go 订阅配置（推荐）

Go 订阅必须走 Go 网关，且带 `x-opencode-session` 和 `x-opencode-org-id` 头：

```bash
docker run -d --gpus all \
  -p 8000:8000 \
  -e FIRERED_CORRECTION_ENABLED=1 \
  -e FIRERED_CORRECTION_BASE_URL=https://opencode.ai/inference/go/openai/v1 \
  -e FIRERED_CORRECTION_API_KEY=your-token \
  -e FIRERED_CORRECTION_MODEL=glm-5.3-flash \
  -e FIRERED_CORRECTION_TIMEOUT_S=6 \
  -e FIRERED_CORRECTION_EXTRA_HEADERS='{"x-opencode-org-id":"wrk_xxx"}' \
  firered-asr:gpu
```

- `x-opencode-session` / `x-opencode-session-id` 由后端自动生成；`x-opencode-org-id` 用 `FIRERED_CORRECTION_EXTRA_HEADERS` 传入。
- `wrk_xxx` 可从 `https://opencode.ai/console/api/config` 的 `x-opencode-org-id` 获取。
- 模型推荐 **`glm-5.3-flash`**：不推理、约 2s、校对干净；不建议用带长推理的模型（如 `deepseek-v4.1-flash` 需 ~4s、`hy4-flash` 可达 16s）。
- 若误用余额网关 `.../inference/openai/v1`，会返回 **402**；Go 网关缺 session 头会返回 **400 MissingSessionID**。

## 8. 验证

```bash
# 1. 容器健康
curl http://127.0.0.1:8000/health

# 2. 宿主机文件模式（可选，需本机有 Python 与 recorder 依赖）
PYTHONPATH=src python3 -m firered_recorder \
  --url ws://127.0.0.1:8000/ws \
  --file models/sherpa-onnx-fire-red-asr2-zh_en-int8-2026-02-26/test_wavs/0.wav \
  --no-realtime
```

期望返回 `final` 文本。

### 8.1 本机验证结果

| 项 | 结果 |
| --- | --- |
| `SKIP_MODELS=1` 镜像 | 289MB；挂载 `models/` 后健康检查 200 |
| 容器 + 录音器 E2E | 返回 2 条 `final`：`昨天是MONDAY。` / `TODAY IS礼拜二。THE DAY AFTER TOMORROW是星期三。` |
| 模型烤入镜像 | 本地验证镜像约 1.6GB（AED）；E2E 通过 |
| 说明 | 生产构建默认 `MODELS=aed`；模型下载步骤依赖网络，首次构建需等待 |

> 本机 8000 端口已被其他容器占用，验证时使用 `-p 8100:8000`；实际部署按宿主机端口调整。

### 8.2 推理队列与背压

- 单进程只有一个 ASR worker，推理串行。
- 每个 WS 连接最多保留 **3 个待处理语音段**（排队中 + 推理中）。
- 队列满时服务端返回：

```json
{"type": "error", "code": "QUEUE_FULL", "message": "服务端待处理语音段已满（最多 3 段），请稍后重试"}
```

随后以 **1013** 关闭；客户端提示用户并停止本次录音，不自动重连、不静默丢音频。
- `/health` 增加 `queued_segments`，日志增加 `asr_queued pending=N`、`asr_dequeued queue_wait_ms=N` 和 `ws_queue_full`。
- WebSocket 协议 ping 仍关闭；心跳/超时需等实际推理耗时分布确认后再设置。

### 8.3 日志格式与排障字段

后端统一使用 **ISO 8601 时间 + 级别 + logger + 结构化 key=value**：

```text
2026-11-30T12:00:00.123+0800 INFO     [firered_poc.server] event=asr_final session_id=... segment_id=3 start_ms=1200 end_ms=3400 chars=18 elapsed_ms=842
```

必带字段：

| 字段 | 含义 |
|---|---|
| `event` | 事件名：`ws_connected`、`ws_rejected`、`session_start`、`asr_start`、`asr_final`、`asr_failed`、`ws_closed` 等 |
| `session_id` | 一次 WebSocket 录音会话的追踪 ID；后端生成，返回 `ready`，前端后续日志复用 |
| `segment_id` | 单次 ASR 请求序号 |
| `start_ms` / `end_ms` | 音频段在会话内的起止时间 |
| `chars` | 识别结果字符数；**不记录正文** |
| `elapsed_ms` | 段级耗时 |
| `queue_wait_ms` | 段在队列中的等待时间 |
| `last_rx_ago_ms` | 连接关闭前最后一次收到消息的间隔 |
| `active` / `max` / `queued` | 当前连接数/上限/全局排队段数 |
| `error_type` | 异常类型；完整堆栈只进日志，不回传客户端 |

排障顺序：

```bash
docker logs --tail 200 firered-asr-gpu 2>&1 | grep 'event='
docker logs --tail 200 firered-asr-gpu 2>&1 | grep 'event=asr_failed'
docker logs --tail 200 firered-asr-gpu 2>&1 | grep 'session_id=<id>'
```

不记录密码、令牌、PII 或转写正文；错误响应只返回通用提示，不泄露堆栈/SQL/框架细节。

---

## 9. 常见问题

| 现象 | 处理 |
| --- | --- |
| 构建卡在下载模型 | 网络慢；可先在本地 `./scripts/download_model.sh`，再用 `SKIP_MODELS=1` + 挂载 `models/` |
| 端口 8000 被占用 | 改 `-p 8001:8000`，录音器 URL 同步改 |
| 录音器连不上 | 确认用宿主机 LAN IP、防火墙放行、`curl http://IP:8000/health` 可达 |
| 容器健康检查失败 | `docker logs firered-asr`；首次加载模型可能需 20~30s |
