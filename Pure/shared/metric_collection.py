import psutil
import pynvml
try:
    from adlx import ADLX
except ImportError:
    ADLX = None
import os
import asyncio
import time
from datetime import datetime

tracked_processes = {}

def get_system_metrics():
    metrics = {}

    # Python app
    process = psutil.Process(os.getpid())
    processes = {p.pid: p for p in [process] + process.children(recursive=True)}

    # independently Ollama
    for p in psutil.process_iter(["name"]):
        try:
            name = (p.info["name"] or "").lower()

            if "ollama" in name:
                processes[p.pid] = p

                for child in p.children(recursive=True):
                    processes[child.pid] = child

        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass

    processes = list(processes.values())
    pids = {p.pid for p in processes if p.is_running()}

    # summing metrics across processes (for the distributed version)
    current_time = time.perf_counter()
    current_processes = {}
    cpu_percent = 0.0

    for p in processes:
        try:
            if p.is_running():
                create_time = p.create_time()
                cpu_times = p.cpu_times()
                cpu_time = cpu_times.user + cpu_times.system

                previous = tracked_processes.get(p.pid)

                if previous is not None and previous[0] == create_time:
                    elapsed_time = current_time - previous[2]
                    if elapsed_time > 0:
                        cpu_percent += max(0, cpu_time - previous[1]) / elapsed_time * 100

                current_processes[p.pid] = (create_time, cpu_time, current_time)

        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass

    tracked_processes.clear()
    tracked_processes.update(current_processes)

    metrics["cpu_percent"] = cpu_percent
    metrics["ram_used_mb"] = sum(p.memory_info().rss for p in processes if p.is_running()) / (1024*1024)

    # default variables
    metrics["gpu_vram_used_mb"] = 0 # total device vram
    metrics["gpu_app_vram_used_mb"] = 0 # vram for a process
    metrics["gpu_util_percent"] = None
    metrics["gpu_util_percent_by_device"] = []
    metrics["gpu_version"] = []

    # handling NVIDIA
    try:
        pynvml.nvmlInit() # if this fails the method will go on to try AMD version

        for i in range(pynvml.nvmlDeviceGetCount()):
            handle = pynvml.nvmlDeviceGetHandleByIndex(i)

            mem_info = pynvml.nvmlDeviceGetMemoryInfo(handle)
            metrics["gpu_vram_used_mb"] += mem_info.used / (1024 * 1024)

            utilization = pynvml.nvmlDeviceGetUtilizationRates(handle)
            metrics["gpu_util_percent_by_device"].append({"version": "NVIDIA", "gpu_index": i, "utilization": utilization.gpu})

            gpu_processes = {}
            for method in (pynvml.nvmlDeviceGetComputeRunningProcesses,pynvml.nvmlDeviceGetGraphicsRunningProcesses):
                try:
                    for gpu_process in method(handle):
                        if gpu_process.pid in pids and gpu_process.usedGpuMemory is not None:
                            gpu_processes[gpu_process.pid] = max(gpu_processes.get(gpu_process.pid, 0),gpu_process.usedGpuMemory)
                except pynvml.NVMLError:
                    pass

            metrics["gpu_app_vram_used_mb"] += (sum(gpu_processes.values()) / (1024 * 1024))

        metrics["gpu_version"].append("NVIDIA")

    except pynvml.NVMLError:
        pass
    finally:
        try:
            pynvml.nvmlShutdown()
        except Exception:
            pass

    # AMD (Windows - ADLX)
    if ADLX:
        helper = ADLX.ADLXHelper()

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
                        metrics["gpu_util_percent_by_device"].append({"version": "AMD","gpu_index": i,"utilization": utilization})

                    if vram_used is not None:
                        metrics["gpu_vram_used_mb"] += vram_used

                    if "AMD" not in metrics["gpu_version"]:
                        metrics["gpu_version"].append("AMD")

        except Exception as e:
            print(f"AMD GPU monitoring error: {e}")

        finally:

            gpu_metrics = None
            gpu = None
            gpus = None
            monitoring = None
            system = None
            import gc
            gc.collect()

            try:
                helper.Terminate()
            except Exception as e:
                print(f"AMD GPU termination error: {e}")

    gpu_utils = [gpu["utilization"]
                 for gpu in metrics["gpu_util_percent_by_device"]
                 if isinstance(gpu["utilization"], (int, float))]
    if gpu_utils:
        metrics["gpu_util_percent"] = sum(gpu_utils) / len(gpu_utils)

    metrics["timestamp"] = datetime.now().isoformat()
    return metrics



async def metrics_logger(interval: float, metrics_list: list, stop_event: asyncio.Event):
    while not stop_event.is_set():
        metrics_list.append(get_system_metrics())
        await asyncio.sleep(interval)


# cpu_percent: combined CPU usage of the Python app and Ollama processes, in logical-core percentage units.
# ram_used_mb: combined resident memory (RSS) of those processes, in MB.
# gpu_vram_used_mb: total GPU memory reported by the GPU monitoring API, in MB.
# gpu_app_vram_used_mb: GPU memory attributed to tracked experiment processes, in MB.
# gpu_util_percent: average utilization across detected GPUs, in percent.
# gpu_util_percent_by_device: utilization percentage for each detected GPU.
# gpu_version: detected GPU vendors.
# timestamp: time the measurement was collected.