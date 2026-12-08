import os
import asyncio
import gc
import json
import time
from pathlib import Path
from datetime import datetime

import psutil
import pynvml
try:
    from adlx import ADLX
except ImportError:
    ADLX = None


_process_cache = {}
tracked_processes = {}


def get_cached_process(pid):
    try:
        process = _process_cache.get(pid)

        if process is not None and process.is_running():
            return process

        process = psutil.Process(pid)
        _process_cache[pid] = process
        return process

    except (psutil.NoSuchProcess, psutil.AccessDenied):
        _process_cache.pop(pid, None)
        raise


def get_system_metrics(include_ollama=True, include_gpu=True):
    metrics = {}
    processes = {}

    try:
        main_process = get_cached_process(os.getpid())
        processes[main_process.pid] = main_process

        for child in main_process.children(recursive=True):
            try:
                processes[child.pid] = get_cached_process(child.pid)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

    except (psutil.NoSuchProcess, psutil.AccessDenied):
        pass

    if include_ollama:
        for process in psutil.process_iter(["pid", "name"]):
            try:
                name = (process.info["name"] or "").lower()

                if "ollama" in name:
                    ollama_process = get_cached_process(process.info["pid"])
                    processes[ollama_process.pid] = ollama_process

                    for child in ollama_process.children(recursive=True):
                        try:
                            processes[child.pid] = get_cached_process(child.pid)
                        except (psutil.NoSuchProcess, psutil.AccessDenied):
                            pass

            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

    pids = set()
    ram_total = 0
    current_time = time.perf_counter()
    current_processes = {}
    cpu_total = 0.0

    for process in processes.values():
        try:
            if process.is_running():
                create_time = process.create_time()
                cpu_times = process.cpu_times()
                cpu_time = cpu_times.user + cpu_times.system

                previous = tracked_processes.get(process.pid)

                if previous is not None and previous[0] == create_time:
                    elapsed_time = current_time - previous[2]
                    if elapsed_time > 0:
                        cpu_total += max(0, cpu_time - previous[1]) / elapsed_time * 100

                current_processes[process.pid] = (create_time, cpu_time, current_time)
                ram_total += process.memory_info().rss
                pids.add(process.pid)

        except (psutil.NoSuchProcess, psutil.AccessDenied):
            _process_cache.pop(process.pid, None)

    tracked_processes.clear()
    tracked_processes.update(current_processes)

    metrics["cpu_percent"] = cpu_total
    metrics["ram_used_mb"] = ram_total / (1024 * 1024)

    metrics["gpu_vram_used_mb"] = 0
    metrics["gpu_app_vram_used_mb"] = 0
    metrics["gpu_util_percent"] = None
    metrics["gpu_util_percent_by_device"] = []
    metrics["gpu_version"] = []

    if include_gpu:
        nvml_initialized = False

        try:
            pynvml.nvmlInit()
            nvml_initialized = True

            for i in range(pynvml.nvmlDeviceGetCount()):
                handle = pynvml.nvmlDeviceGetHandleByIndex(i)

                mem_info = pynvml.nvmlDeviceGetMemoryInfo(handle)
                metrics["gpu_vram_used_mb"] += mem_info.used / (1024 * 1024)

                utilization = pynvml.nvmlDeviceGetUtilizationRates(handle)

                metrics["gpu_util_percent_by_device"].append({
                    "version": "NVIDIA",
                    "gpu_index": i,
                    "utilization": utilization.gpu
                })

                gpu_processes = {}

                for method in ( pynvml.nvmlDeviceGetComputeRunningProcesses,pynvml.nvmlDeviceGetGraphicsRunningProcesses):
                    try:
                        for gpu_process in method(handle):
                            if gpu_process.pid in pids and gpu_process.usedGpuMemory is not None:
                                gpu_processes[gpu_process.pid] = max(gpu_processes.get(gpu_process.pid, 0), gpu_process.usedGpuMemory)

                    except pynvml.NVMLError:
                        pass

                metrics["gpu_app_vram_used_mb"] += (sum(gpu_processes.values()) / (1024 * 1024))
            metrics["gpu_version"].append("NVIDIA")

        except pynvml.NVMLError:
            pass

        finally:
            if nvml_initialized:
                try:
                    pynvml.nvmlShutdown()
                except Exception:
                    pass

        if ADLX:
            helper = ADLX.ADLXHelper()
            gpu_metrics = None
            gpu = None
            gpus = None
            monitoring = None
            system = None

            try:
                result = helper.Initialize()

                if result == ADLX.ADLX_RESULT.ADLX_OK:
                    system = helper.GetSystemServices()
                    monitoring = system.GetPerformanceMonitoringServices()
                    gpus = system.GetGPUs()

                    for i, gpu in enumerate(gpus):
                        gpu_metrics = monitoring.GetCurrentGPUMetrics(gpu)

                        utilization = gpu_metrics.GPUUsage()
                        vram_used = gpu_metrics.GPUVRAM()

                        if utilization is not None:
                            metrics["gpu_util_percent_by_device"].append({
                                "version": "AMD",
                                "gpu_index": i,
                                "utilization": utilization
                            })

                        if vram_used is not None:
                            metrics["gpu_vram_used_mb"] += vram_used

                        if "AMD" not in metrics["gpu_version"]:
                            metrics["gpu_version"].append("AMD")

            except Exception as e:
                print(f"AMD GPU monitoring error: {e}")

            finally:
                gpu_metrics = None # will crash if these aren't here
                gpu = None
                gpus = None
                monitoring = None
                system = None

                gc.collect()

                try:
                    helper.Terminate()
                except Exception as e:
                    print(f"AMD GPU termination error: {e}")

        gpu_utils = [
            gpu["utilization"]
            for gpu in metrics["gpu_util_percent_by_device"]
            if isinstance(gpu["utilization"], (int, float))
        ]

        if gpu_utils:
            metrics["gpu_util_percent"] = sum(gpu_utils) / len(gpu_utils)

    metrics["timestamp"] = datetime.now().isoformat()

    return metrics



import tempfile

def save_metrics_file(output_path, metrics_snapshot):
    output_path = Path(output_path)
    fd, temporary_name = tempfile.mkstemp(prefix=f"{output_path.stem}_",suffix=".tmp",dir=output_path.parent)
    temporary_path = Path(temporary_name)

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(metrics_snapshot,f,indent=4,ensure_ascii=False)

        for attempt in range(5):
            try:
                os.replace(temporary_path, output_path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.2 * (attempt + 1))

    finally:
        if temporary_path.exists():
            temporary_path.unlink()



async def metrics_logger(interval: float, metrics_list: list,stop_event: asyncio.Event,include_ollama=True,include_gpu=True,output_file=None):
    output_path = Path(output_file) if output_file else None

    if output_path:
        output_path.parent.mkdir(parents=True, exist_ok=True)

    while not stop_event.is_set():
        try:
            metrics = await asyncio.to_thread(get_system_metrics,include_ollama=include_ollama, include_gpu=include_gpu)
            metrics_list.append(metrics)

            if output_path:
                snapshot = list(metrics_list)

                await asyncio.to_thread(save_metrics_file,output_path,snapshot)

        except Exception as e:
            print(f"Metrics collection error: {e}")

        try:
            await asyncio.wait_for(stop_event.wait(),timeout=interval )
        except asyncio.TimeoutError:
            pass

    if output_path:
        try:
            snapshot = list(metrics_list)

            await asyncio.to_thread(save_metrics_file,output_path,snapshot)

        except Exception as e:
            print(f"Final metrics save error: {e}")