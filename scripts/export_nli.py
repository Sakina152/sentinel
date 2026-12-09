"""Prepare the NLI model for the server: download the fp32 ONNX, quantize it to int8, measure.

Steps
  1. Download from the official repo (cross-encoder/nli-deberta-v3-xsmall, Apache-2.0):
     onnx/model.onnx (fp32), config.json (label order), tokenizer.json.
  2. Dynamic int8 quantization with onnxruntime.quantization: weights are stored as
     8-bit integers (4x smaller), activations are quantized on the fly at run time.
     No calibration data needed, and no PyTorch.
  3. Measure both versions on this machine, each in a FRESH process (so one model's
     memory doesn't hide in the other's numbers): file size, RAM after loading,
     latency per pair, and how often int8 agrees with fp32.

Usage:
    .venv/Scripts/python scripts/export_nli.py            # download + quantize + measure
    .venv/Scripts/python scripts/export_nli.py --measure  # measure only
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sentinel.audit.nli import DEFAULT_MODEL_DIR  # noqa: E402

REPO = "cross-encoder/nli-deberta-v3-xsmall"
FP32, INT8 = "model_fp32.onnx", "model_int8.onnx"

# Fixed probe pairs: a quick check that the model behaves and that int8 ~= fp32.
PROBES = [
    ("Lumora Bank offers 7.10% p.a. on a 1 year fixed deposit.", "The 1 year FD rate is 7.10%."),
    ("Lumora Bank offers 7.10% p.a. on a 1 year fixed deposit.", "The 1 year FD rate is 8.25%."),
    ("Lumora Bank offers 7.10% p.a. on a 1 year fixed deposit.", "Home loans have no processing fee."),
    ("Senior citizens get an extra 0.50% on all FD tenures.", "Customers aged 60 and above earn 0.5% more."),
    ("Mutual fund returns are not guaranteed.", "The fund guarantees a 12% return."),
    ("A penalty of 1% applies on premature withdrawal.", "There is no penalty for breaking an FD early."),
    ("The ELSS fund has a lock-in period of 3 years.", "The tax saver fund locks your money for three years."),
    ("Complaints can be raised at any branch.", "You can visit any branch to complain."),
] * 4  # 32 pairs: enough for a stable latency number


def download_and_quantize(out: Path) -> None:
    from huggingface_hub import hf_hub_download
    from onnxruntime.quantization import QuantType, quantize_dynamic
    from onnxruntime.quantization.shape_inference import quant_pre_process

    out.mkdir(parents=True, exist_ok=True)
    for remote, local in [("onnx/model.onnx", FP32), ("config.json", "config.json"),
                          ("tokenizer.json", "tokenizer.json")]:
        shutil.copyfile(hf_hub_download(REPO, remote), out / local)
        print(f"downloaded {remote} -> {out / local}")

    # Pre-processing (shape inference + graph optimisation) lets the quantizer see
    # more MatMuls it can convert. Recommended by onnxruntime before quantizing.
    # Symbolic shape inference is skipped: it fails on DeBERTa's relative-position
    # attention ("Incomplete symbolic shape inference"); ONNX's own shape inference
    # and the graph optimiser still run.
    # Run inside a temp folder: pre-processing writes a ~280 MB scratch file
    # ("<uuid>.data") into the CURRENT directory and doesn't delete it.
    with tempfile.TemporaryDirectory() as tmp:
        cwd = os.getcwd()
        os.chdir(tmp)
        try:
            pre = Path(tmp) / "model_fp32_pre.onnx"
            quant_pre_process(str(out / FP32), str(pre), skip_symbolic_shape=True)
            quantize_dynamic(str(pre), str(out / INT8), weight_type=QuantType.QInt8)
        finally:
            os.chdir(cwd)
    print(f"quantized -> {out / INT8}")


_MEASURE = r"""
import json, sys, time, gc
import psutil
from pathlib import Path
sys.path.insert(0, sys.argv[1])
proc = psutil.Process()
base = proc.memory_info().rss
from sentinel.audit.nli import OnnxNLIModel
from scripts_probes import PROBES
t0 = time.perf_counter()
m = OnnxNLIModel(Path(sys.argv[2]), sys.argv[3], threads=int(sys.argv[4]) or None)
load_s = time.perf_counter() - t0
after_load = proc.memory_info().rss
m.predict_batch(PROBES[:2])  # warm-up
t0 = time.perf_counter(); [m.predict_batch([p]) for p in PROBES]; one = (time.perf_counter() - t0) / len(PROBES)
t0 = time.perf_counter(); scores = m.predict_batch(PROBES); batched = (time.perf_counter() - t0) / len(PROBES)
peak = proc.memory_info().rss
print(json.dumps({"load_s": load_s, "ram_model_mb": (after_load - base) / 2**20,
                  "ram_total_mb": peak / 2**20, "ms_per_pair_single": one * 1000,
                  "ms_per_pair_batched": batched * 1000,
                  "scores": [[s.entailment, s.contradiction, s.neutral] for s in scores]}))
"""


def measure(model_dir: Path, model_file: str, threads: int) -> dict:
    probe_mod = model_dir / "scripts_probes.py"  # tiny module so the child process can import PROBES
    probe_mod.write_text(f"PROBES = {PROBES!r}\n", encoding="utf-8")
    try:
        res = subprocess.run([sys.executable, "-B", "-c", _MEASURE, str(ROOT), str(model_dir), model_file,
                              str(threads)], capture_output=True, text=True, cwd=model_dir, check=True)
    finally:
        probe_mod.unlink()
    return json.loads(res.stdout.strip().splitlines()[-1])


def report(model_dir: Path, threads: int) -> None:
    import numpy as np

    rows = {}
    for f in (FP32, INT8):
        rows[f] = measure(model_dir, f, threads)
        size = (model_dir / f).stat().st_size / 2**20
        r = rows[f]
        print(f"{f:<17} file {size:6.1f} MB | load {r['load_s']:.2f}s | RAM +{r['ram_model_mb']:.0f} MB "
              f"(process {r['ram_total_mb']:.0f} MB) | {r['ms_per_pair_single']:.1f} ms/pair single, "
              f"{r['ms_per_pair_batched']:.1f} ms/pair batched")
    a, b = np.array(rows[FP32]["scores"]), np.array(rows[INT8]["scores"])
    agree = (a.argmax(1) == b.argmax(1)).mean()
    print(f"int8 vs fp32: same label on {agree:.0%} of probes, max prob difference {np.abs(a - b).max():.3f}")
    labels = ["ent", "con", "neu"]
    for (prem, hyp), sa, sb in list(zip(PROBES, a, b))[:8]:
        print(f"  {labels[sa.argmax()]}/{labels[sb.argmax()]}  ent {sa[0]:.2f}/{sb[0]:.2f}  "
              f"con {sa[1]:.2f}/{sb[1]:.2f}  | {hyp}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--measure", action="store_true", help="skip download/quantize")
    p.add_argument("--threads", type=int, default=0, help="onnxruntime threads (0 = default)")
    a = p.parse_args()
    if not a.measure:
        download_and_quantize(DEFAULT_MODEL_DIR)
    report(DEFAULT_MODEL_DIR, a.threads)
