"""Windows measurements for one isolated run of production_comparison."""
import ctypes as ct
import json
import threading
import time
from unittest.mock import patch

from experiments import production_comparison as cmp


def sampler():
    nv = ct.WinDLL("nvml.dll")
    device = ct.c_void_p()
    if nv.nvmlInit_v2() or nv.nvmlDeviceGetHandleByIndex_v2(0, ct.byref(device)):
        raise RuntimeError("NVML unavailable")
    gpu = (ct.c_uint64 * 3)()
    ram = (ct.c_uint64 * 8)()
    ram[0] = ct.sizeof(ram)

    def sample():
        if nv.nvmlDeviceGetMemoryInfo(device, ct.byref(gpu)) or not ct.windll.kernel32.GlobalMemoryStatusEx(ram):
            raise RuntimeError("Resource reading failed")
        return gpu[2] // 1048576, (ram[1] - ram[2]) // 1048576

    return sample


def measure(model, job, profiles, mapping, info, folder):
    calls = []
    readings = [sample()]
    stop = threading.Event()
    load = json.load
    started = time.perf_counter()

    def watch():
        while not stop.wait(0.25):
            readings.append(sample())

    def capture(response, *a, **kw):
        reply = load(response, *a, **kw)
        if isinstance(reply, dict) and "done_reason" in reply:
            calls.append({k: reply.get(k) for k in (
                "model", "done_reason", "prompt_eval_count", "eval_count", "load_duration",
                "total_duration", "eval_duration", "prompt_eval_duration", "response")})
        return reply

    worker = threading.Thread(target=watch, daemon=True)
    worker.start()
    stats = {"calls": calls}
    try:
        with patch.object(json, "load", capture):
            return original(model, job, profiles, mapping, info, folder)
    except Exception as exc:
        stats["exception"] = str(exc)[:250]
        raise
    finally:
        stop.set()
        worker.join()
        stats.update(initial_mib=readings[0], peak_mib=list(map(max, zip(*readings))),
                     samples=len(readings), elapsed=time.perf_counter() - started)
        path = folder / "measurements.json"
        if path.exists():
            path = folder / f"measurements-{time.time_ns()}.json"
        cmp.save(path, stats)
        print(model, folder.name, len(calls), round(stats["elapsed"], 1), stats.get("exception", ""), flush=True)


if __name__ == "__main__":
    sample = sampler()
    print("GPU/RAM MiB", sample(), flush=True)
    original = cmp.run_case
    with patch.object(cmp, "run_case", measure):
        cmp.run(cmp.base.MODELS)
