from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class AudioConfig:
    sample_rate: int = 16000
    frame_ms: int = 20

    @property
    def frame_samples(self) -> int:
        return int(self.sample_rate * self.frame_ms / 1000)


@dataclass
class VadConfig:
    backend: str = "energy"
    energy_threshold: float = 0.02
    pre_roll_ms: int = 500
    post_roll_ms: int = 500
    max_end_silence_ms: int = 550
    min_speech_ms: int = 250
    hard_max_segment_ms: int = 10000
    merge_gap_ms: int = 1200
    silero_model: str = ""
    silero_threshold: float = 0.5
    silero_min_silence_ms: int = 500
    silero_min_speech_ms: int = 250
    silero_max_speech_ms: int = 20000
    silero_window_size: int = 512


@dataclass
class PostprocessConfig:
    punctuation: bool = False
    punctuation_model: str = ""
    itn: bool = False
    output_script: str = "as-is"  # as-is | simplified | traditional


@dataclass
class AsrConfig:
    backend: str = "firered_aed"
    tokens: str = ""
    encoder: str = ""
    decoder: str = ""
    num_threads: int = 2
    provider: str = "cpu"
    # Official PyTorch AED (optional, separate from the sherpa-onnx path)
    model_dir: str = ""
    repo_path: str = ""
    use_gpu: bool = False
    use_half: bool = False
    gpu_memory_fraction: float = 0.0
    clear_cuda_cache_after_infer: bool = True
    beam_size: int = 5
    nbest: int = 1
    decode_max_len: int = 0
    softmax_smoothing: float = 1.25
    aed_length_penalty: float = 0.6
    eos_penalty: float = 1.0
    elm_dir: str = ""
    elm_weight: float = 0.0
    lm_path: str = ""
    lm_weight: float = 0.5
    rank_weight: float = 0.05
    confidence_weight: float = 0.0


@dataclass
class CorrectionConfig:
    enabled: bool = False
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    timeout_s: float = 2.0
    max_chars: int = 500
    temperature: float = 0.0
    opencode_headers: bool = True
    user_agent: str = "opencode/1.19.4"
    client: str = "cli"
    project: str = ""
    extra_headers: str = ""
    prompt: str = (
        "你是三语（粤语/普通话/英文）语音转写校对器。只输出校对后的一句话，"
        "不要解释、不要引号、不要 Markdown。规则："
        "1) 仅删除明确填充词（嗯、呃、er、um、uh），"
        "不要删除粤语助词（嘅、啦、啰、啩、喎、吧、呢）；"
        "2) 仅修正明显识别错字和标点，保持原意、原语言与简繁体；"
        "3) 不新增事实、不改写风格。"
    )


@dataclass
class ServerConfig:
    host: str = "0.0.0.0"
    port: int = 8000
    max_ws_connections: int = 3
    connection_log_interval_s: float = 30.0
    websocket_idle_timeout_s: float = 120.0


def _build(cls: type, data: dict | None):
    if not data:
        return cls()
    names = {f.name for f in dataclasses.fields(cls)}
    return cls(**{k: v for k, v in data.items() if k in names})


@dataclass
class AppConfig:
    audio: AudioConfig = field(default_factory=AudioConfig)
    vad: VadConfig = field(default_factory=VadConfig)
    asr: AsrConfig = field(default_factory=AsrConfig)
    correction: CorrectionConfig = field(default_factory=CorrectionConfig)
    postprocess: PostprocessConfig = field(default_factory=PostprocessConfig)
    server: ServerConfig = field(default_factory=ServerConfig)

    @classmethod
    def load(cls, path: str | Path) -> AppConfig:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        return cls(
            audio=_build(AudioConfig, raw.get("audio")),
            vad=_build(VadConfig, raw.get("vad")),
            asr=_build(AsrConfig, raw.get("asr")),
            correction=_build(CorrectionConfig, raw.get("correction")),
            postprocess=_build(PostprocessConfig, raw.get("postprocess")),
            server=_build(ServerConfig, raw.get("server")),
        )
