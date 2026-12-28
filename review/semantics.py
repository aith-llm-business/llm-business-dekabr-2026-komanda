"""Локальный энкодер MiniLM. Дочерний процесс видит только активные выдержки."""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parents[1] / "models" / "encoder"
RUNTIME = ROOT / "runtime"
REPO = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
FILES = {
    "tokenizer.json": (9_081_518, "2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8"),
    "onnx/model_quint8_avx2.onnx": (118_453_870, "98a01d88b7de996cdea58c32ca71208c09968d143798814b2ea09d3439dc334f"),
}
MAX_QUERIES = 8
MAX_PASSAGES = 96
MAX_CHARS = 800
MAX_SECONDS = 8
MAX_MEMORY = 1536 * 1024**2
_slot = threading.BoundedSemaphore(1)


def model_file(name: str) -> Path:
    return ROOT / Path(name).name


def verified_bytes(name: str) -> bytes:
    size, expected = FILES[name]
    with model_file(name).open("rb") as stream:
        data = stream.read(size + 1)
    if len(data) != size or hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("Повреждён файл локальной модели поиска.")
    return data


def available() -> bool:
    """Быстрая проверка, окончательная проверка байтов выполняется в обработчике."""
    if sys.platform != "win32" or os.getenv("SVERKA_ENCODER") == "off":
        return False
    try:
        return all((RUNTIME / name).is_dir() for name in ("numpy", "onnxruntime", "tokenizers")) and all(
            model_file(name).stat().st_size == size for name, (size, _) in FILES.items()
        )
    except OSError:
        return False


def _encode(texts: list[str]):
    """Mean pooling по маске и L2-нормировка для косинусного сходства."""
    sys.path.append(str(RUNTIME))
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_str(verified_bytes("tokenizer.json").decode("utf-8"))
    tokenizer.enable_truncation(max_length=128)
    tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
    config = ort.SessionOptions()
    config.intra_op_num_threads = 3
    config.inter_op_num_threads = 1
    config.enable_cpu_mem_arena = False
    config.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
    session = ort.InferenceSession(verified_bytes("onnx/model_quint8_avx2.onnx"),
                                   sess_options=config, providers=["CPUExecutionProvider"])
    inputs = {field.name for field in session.get_inputs()}
    vectors = []
    for start in range(0, len(texts), 8):
        batch = tokenizer.encode_batch(texts[start:start + 8])
        ids = np.asarray([row.ids for row in batch], dtype=np.int64)
        mask = np.asarray([row.attention_mask for row in batch], dtype=np.int64)
        fields = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in inputs:
            fields["token_type_ids"] = np.zeros_like(ids)
        hidden = session.run(None, fields)[0]
        weights = mask[:, :, None].astype(np.float32)
        pooled = (hidden * weights).sum(axis=1) / weights.sum(axis=1).clip(min=1)
        vectors.append(pooled / np.linalg.norm(pooled, axis=1, keepdims=True).clip(min=1e-8))
    return np.concatenate(vectors)


def _worker() -> None:
    # До назначения лимитов родитель не передаёт запрос.
    queries, passages = json.loads(sys.stdin.buffer.read(512 * 1024))
    encoded = _encode(queries + passages)
    similarity = (encoded[:len(queries)] @ encoded[len(queries):].T).clip(-1, 1)
    sys.stdout.buffer.write(json.dumps(similarity.tolist(), allow_nan=False).encode("ascii"))


def _assign(job, pid: int) -> None:
    import win32api
    import win32con
    import win32job

    info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
    info["BasicLimitInformation"]["LimitFlags"] = (
        win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY | win32job.JOB_OBJECT_LIMIT_ACTIVE_PROCESS
        | win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    )
    info["BasicLimitInformation"]["ActiveProcessLimit"] = 1
    info["ProcessMemoryLimit"] = MAX_MEMORY
    win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
    handle = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, pid)
    try:
        win32job.AssignProcessToJobObject(job, handle)
    finally:
        handle.Close()


def _request(payload: bytes) -> list:
    import win32job

    command = [sys._base_executable, "-I", "-S", "-B", str(Path(__file__).resolve())]
    env = {"SystemRoot": os.environ["SystemRoot"], "TOKENIZERS_PARALLELISM": "false",
           "OPENBLAS_NUM_THREADS": "1", "HF_HUB_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1"}
    job = win32job.CreateJobObject(None, "")
    try:
        with subprocess.Popen(command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
                              close_fds=True) as process:
            timer = threading.Timer(MAX_SECONDS, process.kill)
            try:
                # Ограничиваем и запись в канал. На Windows она может блокироваться.
                timer.start()
                _assign(job, process.pid)
                output, _ = process.communicate(payload, timeout=MAX_SECONDS)
            finally:
                timer.cancel()
                if process.poll() is None:
                    process.kill()
                if timer.ident is not None:
                    timer.join()
            if process.returncode:
                raise RuntimeError("Энкодер недоступен.")
            return json.loads(output)
    finally:
        job.Close()


def similarities(queries: list[str], passages: list[str]) -> list[list[float]] | None:
    """Лишь матрица сходства. При отказе или занятом слоте остаётся обычный поиск."""
    if not (0 < len(queries) <= MAX_QUERIES and 0 < len(passages) <= MAX_PASSAGES):
        return None
    if not all(isinstance(s, str) and 0 < len(s) <= MAX_CHARS for s in (*queries, *passages)):
        return None
    if not available() or not _slot.acquire(blocking=False):
        return None
    try:
        matrix = _request(json.dumps([queries, passages], ensure_ascii=False).encode("utf-8"))
        if (isinstance(matrix, list) and len(matrix) == len(queries)
                and all(isinstance(row, list) and len(row) == len(passages) and all(
                    type(v) in (float, int) and math.isfinite(v) and -1 <= v <= 1 for v in row
                ) for row in matrix)):
            return matrix
    except Exception:
        # Не записываем в журнал запросы, выдержки или вывод дочернего процесса.
        return None
    finally:
        _slot.release()
    return None


if __name__ == "__main__":
    _worker()
