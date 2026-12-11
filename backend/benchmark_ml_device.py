import argparse
import os
from pathlib import Path
import platform
import statistics
import time

import numpy as np
import rasterio
import torch

from backend.ml.predict_landcover import (
    DEVICE,
    MODEL_FILE,
    build_prediction_model,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROCESSED_ROOT = (
    PROJECT_ROOT / "data" / "satellite" / "processed" / "locations"
)


def _find_input_path(input_path):
    if input_path:
        path = Path(input_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Four-band input not found: {path}")
        return path

    candidates = list(PROCESSED_ROOT.rglob("*_4band_10m.tif"))
    if not candidates:
        raise FileNotFoundError(
            "No processed four-band raster found. Pass --input PATH."
        )
    return max(candidates, key=lambda path: path.stat().st_mtime)


def _sync_if_mps(device):
    if device.type == "mps":
        torch.mps.synchronize()


def _load_model(device):
    started_at = time.perf_counter()
    model = build_prediction_model(device)
    _sync_if_mps(device)
    return model, time.perf_counter() - started_at


def _run_once(model, input_tensor, device):
    _sync_if_mps(device)
    started_at = time.perf_counter()
    with torch.inference_mode():
        logits = model(input_tensor)
        prediction = logits.argmax(dim=1).squeeze(0).to("cpu").numpy()
    _sync_if_mps(device)
    elapsed = time.perf_counter() - started_at
    return prediction.astype(np.uint8, copy=False), elapsed


def _benchmark(device_name, thread_count, input_tensor, warmups, runs):
    device = torch.device(device_name)
    torch.set_num_threads(thread_count)
    model, load_seconds = _load_model(device)
    _sync_if_mps(device)
    transfer_started_at = time.perf_counter()
    prepared_input = input_tensor.to(device)
    _sync_if_mps(device)
    transfer_seconds = time.perf_counter() - transfer_started_at

    for _ in range(warmups):
        _run_once(model, prepared_input, device)

    measured_seconds = []
    predictions = []
    for _ in range(runs):
        prediction, elapsed = _run_once(model, prepared_input, device)
        measured_seconds.append(elapsed)
        predictions.append(prediction)

    return {
        "device": device_name,
        "threads": thread_count,
        "load_seconds": load_seconds,
        "transfer_seconds": transfer_seconds,
        "mean_seconds": statistics.mean(measured_seconds),
        "median_seconds": statistics.median(measured_seconds),
        "predictions": predictions,
    }


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Benchmark the project's trained four-band U-Net on a real "
            "processed raster using CPU and Apple MPS."
        )
    )
    parser.add_argument(
        "--input",
        help="Four-band GeoTIFF (defaults to the most recently processed one).",
    )
    parser.add_argument("--warmups", type=int, default=5)
    parser.add_argument("--runs", type=int, default=10)
    args = parser.parse_args()
    if args.warmups < 1 or args.runs < 5:
        parser.error("--warmups must be at least 1 and --runs at least 5.")

    input_path = _find_input_path(args.input)
    if not MODEL_FILE.is_file():
        raise FileNotFoundError(f"Model checkpoint not found: {MODEL_FILE}")

    with rasterio.open(input_path) as source:
        if source.count != 4:
            raise ValueError(
                f"Expected a four-band raster; found {source.count} bands."
            )
        image = source.read().astype(np.float32) / 10000.0
        image_tensor = torch.from_numpy(image).unsqueeze(0)
        dimensions = (source.height, source.width)
        crs = str(source.crs)

    if not np.isfinite(image).all():
        raise ValueError("Input raster contains non-finite values.")

    logical_cores = os.cpu_count() or 1
    default_torch_threads = torch.get_num_threads()
    cpu_threads = sorted(
        {
            min(threads, max(1, logical_cores))
            for threads in (1, 2, 4, 6, 8, logical_cores)
        }
    )

    print(
        f"Hardware: {platform.machine()}, {logical_cores} logical CPU cores; "
        f"PyTorch default threads: {default_torch_threads}"
    )
    print(f"PyTorch: {torch.__version__}")
    print(f"Currently configured application device: {DEVICE}")
    print(
        "MPS available: "
        f"{torch.backends.mps.is_available()} "
        f"(built: {torch.backends.mps.is_built()})"
    )
    print(f"Input: {input_path}")
    print(f"Raster: {dimensions[1]}x{dimensions[0]}, 4 bands, CRS {crs}")
    print(f"Checkpoint: {MODEL_FILE.name} ({MODEL_FILE.stat().st_size:,} bytes)")
    print(f"Runs: {args.runs} measured, {args.warmups} warm-up per configuration")
    print()

    results = []
    for thread_count in cpu_threads:
        results.append(
            _benchmark(
                "cpu",
                thread_count,
                image_tensor,
                args.warmups,
                args.runs,
            )
        )

    if torch.backends.mps.is_available():
        mps_thread_counts = sorted(
            {
                min(threads, max(1, logical_cores))
                for threads in (1, 2, 4, default_torch_threads)
            }
        )
        for thread_count in mps_thread_counts:
            try:
                results.append(
                    _benchmark(
                        "mps",
                        thread_count,
                        image_tensor,
                        args.warmups,
                        args.runs,
                    )
                )
            except (RuntimeError, NotImplementedError) as error:
                print(
                    f"MPS benchmark failed at {thread_count} CPU threads; "
                    "no result will be reported for that configuration: "
                    f"{type(error).__name__}: {error}"
                )

    cpu_results = [result for result in results if result["device"] == "cpu"]
    fastest_cpu = min(cpu_results, key=lambda result: result["median_seconds"])
    cpu_prediction = fastest_cpu["predictions"][-1]
    cpu_consistent = all(
        np.array_equal(cpu_prediction, prediction)
        for result in cpu_results
        for prediction in result["predictions"]
    )

    print(
        "Device results (inference includes argmax and CPU output copy; "
        "input transfer and model loading are separate):"
    )
    print(
        "device  CPU threads  model load (s)  input transfer (s)  "
        "mean inference (s)  median inference (s)"
    )
    for result in results:
        print(
            f"{result['device']:6}  {result['threads']:11}  "
            f"{result['load_seconds']:14.4f}  "
            f"{result['transfer_seconds']:18.4f}  "
            f"{result['mean_seconds']:18.4f}  "
            f"{result['median_seconds']:20.4f}"
        )

    print()
    print(
        f"Fastest CPU: {fastest_cpu['median_seconds']:.4f}s median "
        f"at {fastest_cpu['threads']} threads; "
        f"all CPU configurations class-identical: {cpu_consistent}"
    )
    print(f"Output dimensions: {cpu_prediction.shape[1]}x{cpu_prediction.shape[0]}")

    mps_results = [result for result in results if result["device"] == "mps"]
    recommended = "cpu"
    if mps_results:
        fastest_mps = min(
            mps_results,
            key=lambda result: (
                result["median_seconds"] + result["transfer_seconds"]
            ),
        )
        mps_consistent = all(
            np.array_equal(cpu_prediction, prediction)
            for result in mps_results
            for prediction in result["predictions"]
        )
        mismatch_count = max(
            int(np.count_nonzero(cpu_prediction != prediction))
            for result in mps_results
            for prediction in result["predictions"]
        )
        total_pixels = int(cpu_prediction.size)
        print(
            f"MPS class-map mismatches (max across thread settings/runs): "
            f"{mismatch_count}/{total_pixels} "
            f"({100 * mismatch_count / total_pixels:.6f}%)"
        )
        print(f"MPS predictions identical across all runs: {mps_consistent}")
        if cpu_consistent and mps_consistent and mismatch_count == 0:
            cpu_per_request = (
                fastest_cpu["median_seconds"]
                + fastest_cpu["transfer_seconds"]
            )
            mps_per_request = fastest_mps["median_seconds"] + fastest_mps[
                "transfer_seconds"
            ]
            if mps_per_request < cpu_per_request:
                recommended = "mps"
        else:
            print("MPS is not recommended because class predictions differ.")
        print(
            f"Fastest MPS: {fastest_mps['median_seconds']:.4f}s median "
            f"at {fastest_mps['threads']} CPU threads "
            f"(input transfer {fastest_mps['transfer_seconds']:.4f}s)"
        )

    print(f"Measured recommendation for this raster: {recommended}")
    if recommended == "mps" and mps_results:
        print(f"Recommended MPS CPU thread count: {fastest_mps['threads']}")
    elif recommended == "cpu":
        print(f"Recommended CPU thread count: {fastest_cpu['threads']}")
    print(
        "This result measures the supplied raster and checkpoint only; "
        "it is not a full-analysis benchmark."
    )


if __name__ == "__main__":
    main()
