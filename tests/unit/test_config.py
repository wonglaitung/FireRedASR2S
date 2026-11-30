from __future__ import annotations

from pathlib import Path

from firered_poc.config import AppConfig


def test_load_repo_config() -> None:
    root = Path(__file__).resolve().parents[2]
    cfg = AppConfig.load(root / "configs" / "app.yaml")

    assert cfg.audio.sample_rate == 16000
    assert cfg.audio.frame_samples == 320
    assert cfg.vad.max_end_silence_ms == 550
    assert cfg.vad.pre_roll_ms == 500
    assert cfg.vad.hard_max_segment_ms == 10000
    assert cfg.vad.backend == "silero"
    assert cfg.asr.backend == "firered_aed"
    assert cfg.asr.encoder


def test_load_official_aed_config() -> None:
    root = Path(__file__).resolve().parents[2]
    cfg = AppConfig.load(root / "configs" / "app_official.yaml")

    assert cfg.asr.backend == "firered_aed_torch"
    assert cfg.asr.model_dir.endswith("FireRedASR2-AED")
    assert cfg.asr.use_gpu is True
    assert cfg.asr.use_half is True
    assert cfg.asr.beam_size == 10
    assert cfg.asr.nbest == 10
    assert cfg.asr.lm_path.endswith("mce_lm.json")


def test_load_docker_config() -> None:
    root = Path(__file__).resolve().parents[2]
    cfg = AppConfig.load(root / "configs" / "app_docker.yaml")

    assert cfg.asr.backend == "firered_aed_torch"
    assert cfg.asr.model_dir == "/app/models/FireRedASR2-AED"
    assert cfg.asr.repo_path == "/app/vendor/FireRedASR2S"
    assert cfg.asr.lm_path == ""
    assert cfg.asr.use_gpu is True
    assert cfg.asr.beam_size == 10


def test_connection_log_interval_default() -> None:
    cfg = AppConfig()
    assert cfg.server.connection_log_interval_s == 30.0


def test_max_ws_connections_default() -> None:
    cfg = AppConfig.load("configs/app.yaml")
    assert cfg.server.max_ws_connections == 3


def test_websocket_idle_timeout_default() -> None:
    cfg = AppConfig()
    assert cfg.server.websocket_idle_timeout_s == 120.0


def test_gpu_memory_fraction_default() -> None:
    cfg = AppConfig()
    assert cfg.asr.gpu_memory_fraction == 0.0


def test_clear_cuda_cache_default() -> None:
    cfg = AppConfig()
    assert cfg.asr.clear_cuda_cache_after_infer is True
