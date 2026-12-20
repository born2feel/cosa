"""Local Linux diagnostics, bounded Ollama warmup and direct measurements."""
import argparse
import json
import os
import shutil
import statistics
import subprocess
import time
import urllib.request
from pathlib import Path

MODEL = "cosa:latest"
OLLAMA = "http://127.0.0.1:11434"
PROMPTS = ["Привет", "Какое моё кодовое слово?", "Что такое Rust? Ответь в трёх предложениях"]
UNITS = ["ollama", "cosa-telegram", "cosa-memory", "cosa-memory-proxy", "cosa-ollama-proxy"]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def api(path, body=None, timeout=3):
    url = "http://127.0.0.1:5678/healthz" if path == "/healthz" else OLLAMA + path
    payload = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    with HTTP.open(req, timeout=timeout) as response:
        result = json.load(response)
    if not isinstance(result, dict) or "error" in result:
        raise ValueError("invalid API response")
    return result


def resident():
    models = api("/api/ps").get("models")
    if not isinstance(models, list):
        raise ValueError("invalid model list")
    return any(isinstance(m, dict) and MODEL in (m.get("name"), m.get("model")) for m in models)


def warmup():
    submitted = False
    for attempt in range(1, 7):
        try:
            if resident():
                print("model=resident", flush=True)
                return 0
            if not submitted:
                submitted = True
                print("model=loading", flush=True)
                api("/api/generate", {"model": MODEL, "stream": False, "keep_alive": -1}, 90)
                if resident():
                    print("model=ready", flush=True)
                    return 0
        except (OSError, ValueError) as error:
            print(f"attempt={attempt} error={type(error).__name__}", flush=True)
        if attempt < 6:
            time.sleep(min(2 ** attempt, 10))
    print("model=unconfirmed")
    return 1


def command(*args):
    try:
        return subprocess.check_output(args, stderr=subprocess.DEVNULL, timeout=4, text=True).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def counters():
    cpu = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    swap = dict(line.split() for line in Path("/proc/vmstat").read_text().splitlines())
    return cpu, int(swap["pswpin"]), int(swap["pswpout"])


def health():
    before, incoming, outgoing = counters()
    started = time.monotonic()
    time.sleep(1)
    after, pages_in, pages_out = counters()
    duration = time.monotonic() - started
    delta = [end - start for start, end in zip(before, after)]
    ticks = sum(delta)
    mem = {line.split(":")[0]: int(line.split()[1]) for line in Path("/proc/meminfo").read_text().splitlines()}
    disk = shutil.disk_usage("/opt/cosa" if Path("/opt/cosa").exists() else "/")
    result = {
        "cpu_busy_pct": round(100 * sum(delta[i] for i in (0, 1, 2, 5, 6)) / ticks, 2) if ticks else None,
        "steal_pct": round(100 * delta[7] / ticks, 2) if ticks else None,
        "ram_available_kib": mem.get("MemAvailable"), "ram_total_kib": mem["MemTotal"],
        "swap_used_kib": mem["SwapTotal"] - mem["SwapFree"], "swap_total_kib": mem["SwapTotal"],
        "swap_in_pages_s": round((pages_in - incoming) / duration, 2),
        "swap_out_pages_s": round((pages_out - outgoing) / duration, 2),
        "disk_used_bytes": disk.used, "disk_total_bytes": disk.total,
        "load": os.getloadavg(), "uptime_s": float(Path("/proc/uptime").read_text().split()[0]),
        "systemd": {name: command("systemctl", "show", name, "-p", "ActiveState", "--value")
                    for name in UNITS},
        "containers": command("docker", "ps", "-a", "--format", "{{.Names}} {{.Status}}"),
    }
    for label, probe in (("n8n", lambda: api("/healthz").get("status") == "ok"),
                         ("ollama_model_resident", resident)):
        try:
            result[label] = probe()
        except (OSError, ValueError) as error:
            result[label] = type(error).__name__
    print(json.dumps(result, indent=2))


def measure(index):
    loaded = resident()
    started = time.monotonic()
    data = api("/api/generate", {"model": MODEL, "prompt": PROMPTS[index],
                                 "stream": False, "keep_alive": -1}, 180)
    if data.get("done") is not True:
        raise ValueError("incomplete")
    row = {"path": "direct", "case": index, "resident_before": loaded,
           "elapsed_s": round(time.monotonic() - started, 3), "cache": "unknown"}
    for key in ("load_duration", "prompt_eval_duration", "eval_duration", "total_duration"):
        if isinstance(data.get(key), int):
            row[key + "_s"] = data[key] / 1e9
    for key in ("prompt_eval", "eval"):
        count, seconds = data.get(key + "_count"), row.get(key + "_duration_s")
        if isinstance(count, int):
            row[key + "_count"] = count
            if seconds:
                row[key + "_tokens_s"] = round(count / seconds, 2)
    return row


def benchmark(rounds):
    samples = {}
    for repeat in range(rounds):
        for index in range(len(PROMPTS)):
            try:
                row = measure(index)
            except (OSError, ValueError) as error:
                print(json.dumps({"case": index, "error": type(error).__name__}))
                return 1
            print(json.dumps(dict(row, repeat=repeat + 1)), flush=True)
            samples.setdefault((index, row["resident_before"]), []).append(row["elapsed_s"])
    for (index, loaded), values in samples.items():
        print(json.dumps({"case": index, "resident_before": loaded, "n": len(values),
                          "median_s": statistics.median(values)}))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["warmup", "health", "bench"])
    parser.add_argument("--rounds", type=int, choices=range(1, 6), default=3)
    args = parser.parse_args()
    if args.action == "warmup":
        raise SystemExit(warmup())
    if args.action == "bench":
        raise SystemExit(benchmark(args.rounds))
    health()
