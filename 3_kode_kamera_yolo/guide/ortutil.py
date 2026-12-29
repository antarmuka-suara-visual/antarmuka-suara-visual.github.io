"""Pembuat sesi ONNX Runtime yang hemat memori (dipakai YOLO, ArcFace, OSNet).

Di Jetson memori CPU dan GPU satu pool (unified), jadi alokasi GPU ikut menghabiskan RAM robot.
Opsi di bawah menghindari pencarian algoritma cuDNN eksaustif dan arena memori yang membengkak.
Variabel lingkungan ORT_PROVIDER=cpu|cuda|tensorrt memaksa provider (untuk pengujian)."""
import os

import onnxruntime as ort

_PRELOADED = False


def _preload():
    """Muat pustaka CUDA/cuDNN dari paket pip nvidia-* (laptop). Di Jetson tidak ada/tidak perlu: diabaikan."""
    global _PRELOADED
    if _PRELOADED:
        return
    _PRELOADED = True
    try:
        ort.preload_dlls()
    except Exception:
        pass


def providers(prefer=None):
    avail = ort.get_available_providers()
    want = (os.environ.get("ORT_PROVIDER") or prefer or "").lower()
    out = []
    if want in ("", "cuda") and "CUDAExecutionProvider" in avail:
        out.append(("CUDAExecutionProvider", {
            "device_id": 0,
            "arena_extend_strategy": "kSameAsRequested",
            "cudnn_conv_algo_search": "HEURISTIC",
            "cudnn_conv_use_max_workspace": "0",
            "gpu_mem_limit": 384 * 1024 * 1024,
        }))
    if want == "tensorrt" and "TensorrtExecutionProvider" in avail:
        cache = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models", "trt_cache")
        os.makedirs(cache, exist_ok=True)
        out.append(("TensorrtExecutionProvider", {
            "trt_fp16_enable": True, "trt_engine_cache_enable": True, "trt_engine_cache_path": cache,
            "trt_max_workspace_size": 256 * 1024 * 1024,
        }))
    out.append("CPUExecutionProvider")
    return out


def session(path, threads=None, prefer=None):
    _preload()
    so = ort.SessionOptions()
    so.enable_cpu_mem_arena = False
    so.enable_mem_pattern = False
    if threads:
        so.intra_op_num_threads = int(threads)
    return ort.InferenceSession(path, sess_options=so, providers=providers(prefer))
