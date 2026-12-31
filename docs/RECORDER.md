# 灵枢-录音器（桌面录音转写器）

> 版本：v2.20
> 目标：在本项目内做一个**独立桌面录音器**：麦克风录音 → WebSocket 推流 → 后端逐句返回文字 → 窗口内流式展示。

---

## 1. 目标与非目标

### 目标

- 一个可独立运行的窗口程序，不依赖命令行操作。
- 录音格式统一为 **16kHz / 16bit / mono PCM**，每帧 20ms（640B）。
- 连接现有 FastAPI `/ws` 后端，发送 `start` / 音频 / `stop`。
- 后端每返回一条 `final`，窗口立即追加显示；支持 `partial` 草稿（后端暂未发送）。
- 支持配置后端地址、模式（balanced/accuracy）、语言（auto/zh/yue/en）与麦克风设备。

### 非目标（本期）

- 不做逐字流式（后端是句级非流式；文字按句出现）。
- 不做本地后端自动启动（录音器只做客户端；后端需先运行）。
- 不做降噪、回声消除、说话人分离。
- 不做安装包与自动更新（先保证源码可跑通）。

---

## 2. 架构

```mermaid
flowchart LR
    MIC["麦克风"] --> CAP["MicCapture<br/>QtMultimedia"]
    CAP --> FRAME["20ms PCM16<br/>16kHz mono"]
    FRAME --> WS["AsrStreamClient<br/>WebSocket"]
    WS --> BE["FastAPI /ws<br/>FireRedASR2"]
    BE --> WS
    WS --> UI["RecorderWindow<br/>逐句追加 final"]
```

交互时序：

```mermaid
sequenceDiagram
    participant U as 用户
    participant R as 录音器
    participant B as 后端
    U->>R: 开始录音
    R->>B: start
    B-->>R: ready
    R->>B: audio(20ms) × N
    B-->>R: final(segment)
    R-->>U: 追加文字
    U->>R: 停止
    R->>B: stop
    B-->>R: stopped
```

**分层原则**：录音器只负责采集、推流、展示；模型与切分全在后端。二者通过 WebSocket 协议解耦，换后端不影响窗口。

### 4.1 本地 Session 存档

每场录音一个目录：

```text
sessions/
└── 20261128-220000-abcdef/
    ├── audio.flac      # 16k/16bit/mono
    ├── segments.csv    # 人工校对
    └── session.json    # 元数据
```

- 默认目录：**录音器所在目录下的 `sessions/`**
  - 源码运行：项目根目录 `sessions/`
  - PyInstaller：`FireRedRecorder.exe` 同目录下的 `sessions/`
- `audio.flac`：整场逐帧写入，无损压缩，约 50–70MB/小时
- `segments.csv`：每条 `final` 一行，UTF-8 with BOM
- 字段：`start_ms, end_ms, asr_text, corrected_text, review_status`
- 人工只改 `corrected_text`，状态改 `approved`
- 「清空」只清窗口显示，不删除 session
- 可用环境变量 `FIRERED_RECORDER_DATA_DIR` 覆盖目录

生成训练清单：

```bash
PYTHONPATH=src python3 scripts/export_train_jsonl.py sessions/<id>
```

只导出 `review_status=approved` 且 `corrected_text` 非空的行到 `train.jsonl`。

---

## 3. MVP 功能

| 编号 | 功能 |
| --- | --- |
| R1 | 窗口内开始/停止录音，显示录音时长与电平 |
| R2 | 麦克风设备下拉选择；格式不支持时自动用设备首选格式并重采样到 16k |
| R3 | 20ms PCM 帧经 WebSocket 发送 |
| R4 | 逐条追加 `final` 文本，带句级时间戳 |
| R5 | 显示连接/录音/错误状态；后端断开时提示 |
| R5.1 | 后端连接数已满（最多 3 个）时提示，不自动重试 |
| R6 | 清空、复制转写结果 |
| R7 | 无窗口 `--file` 模式，便于自动化测试与无麦克风环境验证 |
| R8 | 窗口/标题图标使用 `assets/icon.svg`、`assets/icon-small.svg` |
| R9 | 新 `final` 追加后自动滚到最底部 |
| R10 | 每场录音保存 `audio.flac` + `segments.csv` + `session.json`；关闭窗口后保留 |
| R13 | 按「停止」只结束录音，不退出窗口；界面显示 session 保存位置 |
| R14 | 显示层按标点+停顿做文本后处理：短停顿合并、句末标点拆分 |
| R15 | 本地运行日志；记录连接、麦克风、停止、异常、Qt 消息和原生崩溃 |
| R11 | 转写区优先；连接配置默认收起，点击「连接设置」展开 |
| R12 | 会议字幕模式：顶部两行、置顶、半透明、鼠标穿透；任务栏恢复主窗口 |

---

### 4.2 本地日志

录音器会写：

```text
<录音器目录>/logs/recorder-YYYYMMDD-HHMMSS.log
```

记录内容：

- 启动、Python/进程 ID
- WebSocket 连接/断开、`ready`、`stop`
- 若后端开启外部校正：`final` 区分 `asr_text` 与 `corrected_text`
- `ready` 事件带 `correction_enabled` / `correction_model`，转写区头部显示「校正：开启 · <model>」或「校正：关闭」
- 显示层合并：短停顿 ≤1800ms 合并，标点不再阻断合并；句末强标点仍拆行
- 麦克风设备/格式/启动/停止
- 每 10 秒左右的音频帧进度
- 每条 `final` 的时间段和字符数
- API 异常、未捕获异常、线程异常
- Qt 消息和原生崩溃（`faulthandler`）
- 进程退出

不记录转写正文，避免日志泄露内容。

日志格式：

```text
2026-11-30T12:00:00.123+0800 INFO     [MainThread] [firered_recorder] event=session_created session_id=... path=...
```

关键字段：

- `event`：`logging_start`、`ws_connect`、`ws_connected`、`ws_event`、`record_start`、`session_created`、`audio_progress`、`asr_final`、`backend_error`、`record_finished`、`process_exit`
- `session_id` 与 `code` 用于对齐服务端 `QUEUE_FULL`、`PROTOCOL_ERROR`、`SERVER_BUSY`
- `session_id`：后端 `ready` 返回的追踪 ID；前端写入日志，便于和 `docker logs` 对齐
- `frames` / `chars` / `elapsed_ms` / `code`：定位采集、识别和错误路径
- 不记录转写正文；异常堆栈只写本地日志文件

排障时先用 `session_id` 对齐前后端：

```bash
grep 'session_id=<id>' <录音器目录>/logs/recorder-*.log
docker logs firered-asr-gpu 2>&1 | grep 'session_id=<id>'
```

界面会显示当前日志路径。

---

### 4.3 Phase 1 文本后处理

只影响窗口显示和字幕，不改训练 CSV：

- 相邻 ASR 段间隔 ≤1200ms 且前段没有句末标点：合并显示
- 合并后按 `。！？!?` 拆成句子行
- 单次合并最多 20s
- `segments.csv` 仍保留原始 ASR 段和时间戳
- 不做语义模型，不做 LLM

---

## 4. 会议字幕模式

主窗口点击「会议字幕」后：

- 显示顶部独立字幕窗，只保留**最近两行视觉文本**
- 主窗口最小化，任务栏保留
- 录音/WebSocket 不中断，转写仍写 CSV
- 字幕窗无按钮、无边框、始终置顶、鼠标穿透
- 点击任务栏恢复主窗口时，自动退出字幕模式
- 不做自动隐藏；无新字时保持最后两行

字幕是**句级准同步**：每句 `final` 到达后更新，不是逐字流式。

---

## 5. 协议

与 `docs/POC.md` 的 WebSocket 协议一致。

**客户端 → 服务端**

| 类型 | 载荷 |
| --- | --- |
| `start` | `{"type":"start","sample_rate":16000,"format":"pcm_s16le","mode":"balanced","lang":"auto","output_script":"simplified"}` |
| `audio` | 二进制 PCM（20ms = 640B） |
| `stop` | `{"type":"stop"}` |

**服务端 → 客户端**

| 类型 | 载荷 |
| --- | --- |
| `ready` | `{"type":"ready","session_id":"..."}` |
| `final` | `{"type":"final","segment_id":1,"text":"...","start_ms":0,"end_ms":3200}` |
| `partial`（可选） | `{"type":"partial","text":"..."}` |
| `error` | `{"type":"error","code":"...","message":"..."}` |
| `stopped` | `{"type":"stopped"}` |

> 当前后端只发 `final`；录音器已预留 `partial` 展示位。

---

## 5. 运行方式

先启动后端：

```bash
PYTHONPATH=src python3 -m firered_poc.server --config configs/app.yaml
```

再启动窗口录音器：

```bash
python3 -m pip install --user -r requirements-recorder.txt
PYTHONPATH=src python3 -m firered_recorder
```

默认后端地址：`ws://127.0.0.1:8000/ws`，可在窗口内修改。

### 5.1 前后端不同机（推荐部署）

后端启动时会打印监听信息，例如：

```text
==================================================================
 FireRedASR2S ASR backend
 ASR backend : firered_aed
 VAD backend : silero
 Postprocess : punctuation=True itn=True script=simplified

 WebSocket endpoints:
   ws://127.0.0.1:8000/ws
   ws://192.168.1.20:8000/ws

 Health check:
   http://192.168.1.20:8000/health
==================================================================
```

**后端机**

```bash
PYTHONPATH=src python3 -m firered_poc.server --config configs/app.yaml
```

- `configs/app.yaml` 的 `server.host` 必须是 `0.0.0.0`（默认已配置）。
- 防火墙放行 8000/TCP：
  - Linux：`sudo ufw allow 8000/tcp`
  - Windows：`New-NetFirewallRule -DisplayName "FireRed ASR" -Direction Inbound -LocalPort 8000 -Protocol TCP -Action Allow`
- 在录音器所在机器先用浏览器访问 `http://<后端IP>:8000/health`，确认连通。

**录音器机**

- 后端地址填 `ws://<后端IP>:8000/ws`，不要用 `127.0.0.1`。
- 点「开始录音」后先建立 WebSocket；收到 `ready` 才真正打开麦克风，连不上不会白录。
- 带宽约 256 kbps（16kHz × 16bit），普通局域网足够。

> 跨公网时不要直接暴露裸 WS；应加 WSS/反向代理/鉴权。当前 POC 只面向可信局域网。

### 5.2 Windows exe 使用（已构建）

1. GitHub → Actions → `build-recorder` → 最近一次成功运行 → 下载 artifact `FireRedRecorder-windows`。
2. 解压到能看到 `FireRedRecorder.exe` 与 `_internal` 同目录：
   ```text
   FireRedRecorder/
   ├── FireRedRecorder.exe
   └── _internal/
   ```
3. 双击 `FireRedRecorder.exe`。
4. 在「后端」填 `ws://<后端IP>:8000/ws`，点「开始录音」。
5. 首次运行若被 SmartScreen 拦截：更多信息 → 仍要运行。

注意：

- 不要只拷贝 `FireRedRecorder.exe`；`_internal` 必须同目录。
- 默认地址是 `ws://127.0.0.1:8000/ws`，前后端不同机时必须改成后端 LAN IP。
- 录音器会记住最后一次使用的后端地址（QSettings，存于用户配置目录），下次打开自动填回；命令行 `--url` 覆盖并保存。
- 录音器只含客户端；后端与模型仍在服务器。
- 当前 exe 未签名；正式分发需做代码签名。

无麦克风/无窗口验证（把 WAV 当麦克风流）：

```bash
PYTHONPATH=src python3 -m firered_recorder \
  --url ws://127.0.0.1:8000/ws \
  --file models/sherpa-onnx-fire-red-asr2-zh_en-int8-2026-02-26/test_wavs/0.wav \
  --no-realtime
```

---

## 6. 音频采集

- 首选请求 `16kHz / mono / Int16`。
- 设备不支持时使用 `preferredFormat()`，自动：
  - Int16 / Int32 / Float / UInt8 → float32；
  - 多声道混为单声道；
  - 任意采样率重采样到 16kHz；
  - 按 320 samples（20ms）切帧并转 Int16。
- 电平条按帧 RMS 计算，仅作提示，不影响识别。

---

## 7. 代码结构

```text
src/firered_recorder/
├── app.py          # PyQt6 窗口、麦克风采集、客户端线程
├── audio.py        # 格式转换 / 重采样 / 分帧 / 电平
├── client.py       # WebSocket 客户端与协议
├── file_stream.py  # WAV 文件模拟推流
├── cli.py          # GUI / 文件模式入口
├── storage.py      # 本地 CSV 持久化
└── __main__.py
requirements-recorder.txt
tests/unit/test_recorder_*.py
tests/integration/test_recorder_file.py
tests/gui/test_recorder_window.py
```

---

## 8. 验证结果

| 检查 | 结果 |
| --- | --- |
| `ruff check .` | PASS |
| `pytest` | **101 passed**（全仓库；含录音器协议、音频转换、GUI 冒烟、自动滚动、CSV 持久化、真实后端文件推流、3 连接上限） |
| GUI 冒烟 | offscreen 渲染 980×680 窗口，截图保存在本机临时目录（未入库） |
| 文件模式 E2E | 真实后端返回 2 条 `final`：`昨天是MONDAY。` / `TODAY IS礼拜二。THE DAY AFTER TOMORROW是星期三。` |
| GitHub Actions | `build-recorder` run `45915057637` 成功；artifact 约 103MB |

> 当前容器没有真实麦克风语音输入；麦克风链路以「格式转换 + QtMultimedia 设备枚举 + offscreen GUI」验证，真机录音需在 Windows/Linux 桌面手动冒烟。

---

## 9. 打包（已提供脚本）

PyInstaller 不支持跨平台构建：**Windows exe 必须在 Windows 上构建**（或走 GitHub Actions）。

`scripts/build_recorder.py` 会通过 `--add-data` 把 `assets/` 打进产物，窗口图标和标题图标不依赖源码目录。

### 9.1 Windows 本地构建

```powershell
cd FireRedASR2S
py -3.10 -m venv .venv-build
.\.venv-build\Scripts\Activate.ps1
python -m pip install -U pip
pip install -r requirements-recorder.txt pyinstaller
python scripts\build_recorder.py
```

产物：

```text
dist\FireRedRecorder\FireRedRecorder.exe
dist\FireRedRecorder\...
```

把整个 `dist\FireRedRecorder` 目录压缩分发；双击 `FireRedRecorder.exe` 即可。
需要单文件版时：

```powershell
python scripts\build_recorder.py --onefile
```

产物为 `dist\FireRedRecorder.exe`（启动稍慢，体积更大）。

### 9.2 GitHub Actions（推荐，无需 Windows 机器）

仓库已提供 `.github/workflows/build-recorder.yml`：

1. push 代码到 GitHub；
2. 打开 Actions → `build-recorder` → Run workflow；
3. 下载 artifact `FireRedRecorder-windows`（zip）；解压到能看到 `FireRedRecorder.exe` 与 `_internal` 同目录为止。

### 9.3 说明

- 打包只包含录音器客户端，**不包含后端与模型**；后端仍需单独运行。
- `--collect-all PyQt6` 会带上 QtMultimedia/FFmpeg 插件，体积较大但最稳。
- 未做代码签名；Windows 首次运行可能提示 SmartScreen，选择「更多信息 → 仍要运行」。
- 后端可继续用 Python 源码运行；后续可再打包后端 sidecar。

---

## 10. 限制与后续

- **句级展示**：文字一句一句出现，不是逐字；要逐字需后端加 `partial`。
- **后端需先运行**：录音器不自动拉起 Python 服务。
- **平台音频后端**：QtMultimedia 在 Linux 依赖 PipeWire/GStreamer；容器内会打印缺失警告，但 offscreen UI 正常。Windows 使用系统音频栈。
- **未做**：托盘/快捷键、录音文件保存、断线重连、自动重连、打包安装包。
- **未验证**：真实麦克风长时录音、设备热插拔、48k/立体声设备兼容性。

### 10.1 队列满与背压

- 服务端每连接最多 3 个待处理段；超过时返回 `QUEUE_FULL`，客户端显示“待处理语音段已满（最多 3 段）”。
- 客户端收到后停止本次录音，不自动重连，不静默丢弃已采集音频。
- 服务端 1013 如果没有对应事件到达，客户端显示通用“服务端繁忙”兜底。
- 协议错误返回 `PROTOCOL_ERROR` 并以 1008 关闭；客户端保留具体提示。

### 10.2 客户端接入经验

- 后端最多 **3 个 WS 连接**；第 4 个返回 `SERVER_BUSY` 并以 **1013** 关闭。
- `error` 事件可能在关闭时丢失，客户端必须同时识别 1013 并合成 busy 提示。
- busy 后**不自动重连**，避免连接风暴；由用户手动重试。
- 停止要异步：不要在音频线程里等待线程退出；不要延迟删除仍可能发信号的 QThread。
- 客户端线程结束后不能无条件把状态改成“已停止”，否则会覆盖 busy/ASR 错误提示。
