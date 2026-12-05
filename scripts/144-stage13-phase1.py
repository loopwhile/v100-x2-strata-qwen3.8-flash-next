#!/usr/bin/env python3
"""Materialize and execute bounded Stage 13 Phase 1 requests on the isolated P520 ports."""
import argparse
import array
import concurrent.futures
import copy
import csv
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request

ROOT = Path.home() / "v100-x2-strata-qwen3.8-flash-next"
LAB = Path.home() / "stage13-phase1-20261205"
IMAGE = "sha256:33b61b0432e81c44a6d212ca38be46b4191a989a65c4a0141e2cbc9b116f10ec"
ENGINE = "c01770d00bd49985f008e39d722b996f0ad476545c8bd50bb96ad8a66ed52dda"
RELEASE = ROOT / "results/p520-serving/releases/s12-c1t-20261125T230758"
DRAFT = Path("/srv/models/strata-data/dflash2")
DRAFT_FILE = "qwen3.8-flash-next-dflash2.q4_0-selq4.pack"
DRAFT_SHA = "4a42b98220ea7880664002c8edda1563aecbae754b762a2e2f31b2b91ee93ecd"
PORT = {"a": 18130, "b": 18131}
CPUSET = {"a": "0-2,6-8", "b": "3-5,9-11"}
RECIPE = dict(
    OOMD_ROOM="0", AVX512BW_IQ="22", IQ_MT_MIN="1", IQ_GATHER="1", IQ256_GATHER="1",
    Q2_BITPLANE="1", MMAP_ADAPT_ASYNC="1", COLD_OVERLAP="5", HC_V100="1",
    SELECT_SIMT="1", ATTN_DAILY="1", GR_UP75="1", FUSE_WAIT="2", ROUTE_TAIL_SKIP="7",
)
GPU_FIELDS = ("timestamp", "index", "temperature.gpu", "power.draw", "power.limit",
              "utilization.gpu", "memory.used", "clocks.sm",
              "ecc.errors.uncorrected.volatile.total", "ecc.errors.uncorrected.aggregate.total")
EVENT = re.compile(r"NVRM: Xid|oom-kill|Out of memory: Killed process|Killed process.*oom", re.I)
FATAL = re.compile(r"out of memory|unspecified launch failure|illegal instruction|illegal memory access|\bSIGILL\b", re.I)
BOOT = Path("/proc/sys/kernel/random/boot_id")
NSYS = "/opt/nvidia/nsight-compute/2025.2.1/host/target-linux-x64/nsys"
PROBE = """import json, pathlib
processes = []
for p in pathlib.Path('/proc').glob('[0-9]*'):
    try:
        argv = (p / 'cmdline').read_bytes().decode().strip(chr(0)).split(chr(0))
        if argv[0] != '/opt/strata/engine/strata':
            continue
        env = dict(v.split('=', 1) for v in (p / 'environ').read_bytes().decode().split(chr(0))
                   if v.startswith('STRATA_'))
        processes.append({'argv': argv, 'env': env, 'pid': int(p.name)})
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        pass
print(json.dumps(processes))
"""


def run(*cmd, timeout=15):
    return subprocess.check_output(cmd, text=True, stderr=subprocess.STDOUT, timeout=timeout).strip()


def save(path, value):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")
    temp.replace(path)


def load(path):
    return json.loads(path.read_text())


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def metrics_kib(path, keys):
    rows = (line.split() for line in path.read_text().splitlines())
    return {fields[0].rstrip(":"): int(fields[1]) for fields in rows
            if len(fields) >= 2 and fields[0].rstrip(":") in keys}


def url(side):
    return f"http://127.0.0.1:{PORT[side]}"


def harness(root):
    sys.path.insert(0, str(root / "bench"))
    import c2_v100_contract
    return c2_v100_contract


def materialize(out, root):
    c2 = harness(root)
    c2.STRATA = Path("/opt/strata/terminal")
    source = root / "bench/workloads/v100-performance-v1.json"
    assert sha(source) == c2.EXPECTED_MANIFEST_SHA256
    manifest = load(source)
    manifest.update(context_tokens=8180 + 384 + 8, output_tokens=384, min_output_tokens=256)
    tok, template, frontend = c2.load_tokenizer_and_template(out / "tokenizer-config.json")
    for index, side in enumerate("ab"):
        spec = copy.deepcopy(manifest["requests"][index])
        spec["final_instruction"] = (
            "Use the records above to write a detailed review of the project. Cover design, "
            "data flow, edge cases, testing and maintainability in separate sections. "
            "Write at least 400 words and use specific examples from the records."
        )
        item = c2.materialize_one(manifest, spec, tok, template, frontend)
        body = item["request"]
        marker = "\n# FINAL REQUEST\n"
        prefix, instruction = body["messages"][0]["content"].split(marker, 1)
        for count in range(40):
            body["messages"][0]["content"] = prefix + " note" * count + marker + instruction
            tokens = c2.post_template_count(body, tok, template, frontend)
            if tokens == 8192:
                break
        assert tokens == 8192, (side, tokens)
        save(out / f"payload-{side}.json", body)
        messages, tools, kwargs = frontend(body)
        ids = tok.encode(template.render(messages, tools, **kwargs), parse_special=True)
        save(out / f"tokens-{side}.json", {"count": len(ids), "ids": ids})
    assert sha(out / "payload-a.json") != sha(out / "payload-b.json")


class Trial:
    def __init__(self, args, c2):
        self.args = args
        self.c2 = c2
        self.paths = LAB / args.id
        self.paths.mkdir()
        self.owned = {}
        self.procs = {}
        self.start = int(time.time())
        self.boot = BOOT.read_text().strip()
        self.ecc = None
        self.env = {f"STRATA_{key}": val for key, val in RECIPE.items()}
        self.env["STRATA_ROUTE_TAIL_SKIP"] = str(args.route)
        self.env.update(STRATA_PREFILL_TIMING="1", STRATA_DECODE_TIMING="1", STRATA_IO_STATS="1",
                        STRATA_PF_ALLOC_TRACE="1", STRATA_SPLIT_TIMING="1")
        if args.verify_profile:
            self.env["STRATA_VERIFY_PROFILE"] = "1"
        self.state = {"id": args.id, "boot": self.boot, "start_epoch": self.start,
                      "pid": os.getpid(), "pid_start": Path("/proc/self/stat").read_text().split()[21],
                      "deadline_s": 1000, "phase": "prepared", "verdict": None,
                      "containers": {}, "engine": args.engine, "quant": args.quant,
                      "repo_head": run("git", "-C", str(ROOT), "rev-parse", "HEAD")}
        self.update("prepared")

    def update(self, phase, **values):
        self.state.update(phase=phase, **values)
        save(self.paths / "progress.json", self.state)

    def tick(self):
        assert BOOT.read_text().strip() == self.boot
        result = run("nvidia-smi", f"--query-gpu={','.join(GPU_FIELDS)}", "--format=csv,noheader,nounits")
        rows = list(csv.reader(result.splitlines(), skipinitialspace=True))
        assert [int(row[1]) for row in rows] == [0, 1], result
        ecc = [tuple(map(int, row[8:])) for row in rows]
        if self.ecc is None:
            self.ecc = ecc
        assert ecc == self.ecc, rows
        for row in rows:
            assert int(row[2]) < 80 and float(row[4]) == 150 and int(row[7]) <= 1245, row
        journal = run("journalctl", "-q", "-k", "-b", "--since", f"@{self.start}", "--no-pager")
        assert not EVENT.search(journal), journal
        mem = metrics_kib(Path("/proc/meminfo"), {"MemAvailable", "Cached", "SwapFree", "SwapTotal"})
        vmstat = dict(line.split() for line in Path("/proc/vmstat").read_text().splitlines())
        proc = {}
        for side, pid in self.procs.items():
            p = Path(f"/proc/{pid}")
            try:
                stat = (p / "stat").read_text().rsplit(")", 1)[1].split()
                io = metrics_kib(p / "io", {"read_bytes", "rchar"})
                proc[side] = {"pid": pid, "majflt": int(stat[9]), **io, **metrics_kib(
                    p / "smaps_rollup", {"Pss", "Rss", "Pss_Anon", "Pss_File", "Swap"})}
            except (FileNotFoundError, ProcessLookupError):
                continue
            except PermissionError:
                proc[side] = {"pid": pid, **metrics_kib(p / "status", {"VmRSS", "VmSwap"})}
        with (self.paths / "telemetry.jsonl").open("a") as fd:
            fd.write(json.dumps({"epoch": time.time(), "gpu": rows, "mem_kib": mem, "process": proc,
                                 "vmstat": {k: int(vmstat[k]) for k in ("pgmajfault", "pswpin", "pswpout")},
                                 "psi_memory": Path("/proc/pressure/memory").read_text()}) + "\n")
        assert mem["MemAvailable"] >= 2 * 1024 * 1024, mem
        for side in self.owned:
            log = self.paths / side / "engine.log"
            if log.exists():
                with log.open("rb") as stream:
                    stream.seek(max(0, log.stat().st_size - 65536))
                    recent = stream.read().decode(errors="replace")
                assert not FATAL.search(recent), f"GPU/ISA failure in {log}"

    def preflight(self):
        assert socket.gethostname() == "p520-llm"
        assert not run("docker", "ps", "-q"), "Running containers"
        assert not run("nvidia-smi", "--query-compute-apps=pid", "--format=csv,noheader,nounits")
        clock = run("journalctl", "-q", "-b", "-u", "v100-clock-lock", "--no-pager")
        assert run("systemctl", "is-active", "v100-clock-lock") == "active"
        assert clock.count("gpuClkMin 135, gpuClkMax 1245") == 2
        listeners = run("ss", "-H", "-lnt")
        for port in (8080, 8081, *PORT.values()):
            assert not any(line.split()[3].endswith(f":{port}") for line in listeners.splitlines()), port
        assert sha(DRAFT / DRAFT_FILE) == DRAFT_SHA
        self.residency("before")
        self.tick()

    def residency(self, when):
        quant = "IQ3_XXS" if self.args.quant == "xxs" else "IQ3_S"
        model_root = "/srv/models/strata-iq3xxs" if self.args.quant == "xxs" else "/srv/models/strata-iq3s"
        shards = sorted((Path(model_root) / quant).glob("*.gguf"))
        assert len(shards) == 2
        cached = run("fincore", "--bytes", "--output", "RES,PAGES,SIZE,FILE", *(str(p) for p in shards))
        (self.paths / f"residency-{when}.txt").write_text(cached + "\n")

    def process_snapshot(self, side, when):
        leg = self.paths / side
        pid = load(leg / "engine.json")["pid"]
        text = run("docker", "exec", self.owned[side], "cat", f"/proc/{pid}/smaps_rollup",
                   f"/proc/{pid}/io", f"/proc/{pid}/stat")
        (leg / f"process-{when}.txt").write_text(text + "\n")

    def launch(self, side):
        args = self.args
        leg = self.paths / side
        leg.mkdir()
        model = f"qwen3.8-flash-next-iq3_{args.quant}_{args.id.replace('-', '_')}_{side}"
        config = load(RELEASE / f"agent-{side}.json")
        cfg_quant = "IQ3_XXS" if args.quant == "xxs" else "IQ3_S"
        mount = "/iq3xxs" if args.quant == "xxs" else "/iq3s"
        target = f"/stage10-data/packs/{cfg_quant.lower()}-native"
        config["args"] = [
            arg.replace("/iq3xxs", mount).replace("IQ3_XXS", cfg_quant).replace(
                "/stage10-data/packs/iq3_xxs-native", target) for arg in config["args"]
        ]
        config["tokenizer"] = f"{mount}/pack/{cfg_quant.lower()}-native/tokenizer"
        config.update(model_name=model, aliases=[], port=PORT[side], log="/trial-logs/engine.log")
        for key in ("args", "user_args"):
            config[key] += ["--prompt-cache", "0"]
        save(leg / "config.json", config)
        env = self.env | {"STRATA_DISPATCH_REPORT": "/trial-logs/dispatch.json",
                          "STRATA_SPEC_TRACE": "/trial-logs/spec-trace.log"}
        actual_dir = f"/srv/models/strata-{mount.lstrip('/')}"
        mounts = [f"{actual_dir}:{mount}:ro",
                  f"{actual_dir}/pack/{cfg_quant.lower()}-native:{target}:ro",
                  f"{DRAFT}:/stage10-data/dflash2:ro",
                  "/srv/models/strata-data/mtp:/shared-mtp:ro",
                  f"{leg}:/trial-logs", f"{leg}/config.json:/opt/strata/config.json:ro"]
        if args.engine == "b":
            assert (LAB / "receipts/build.exit").read_text().strip() == "0"
            expected_sha = sha(LAB / "build/strata")
            mounts.append(f"{LAB}/build/strata:/opt/strata/engine/strata:ro")
        else:
            expected_sha = ENGINE
        if args.activity:
            mounts.append(f"{LAB}/tools/stage13-cupti.so:/tmp/stage13-cupti.so:ro")
            env.update(LD_PRELOAD="/tmp/stage13-cupti.so", STRATA_PHASE1_ACTIVITY="/trial-logs/activity.tsv")
        cmd = ["docker", "run", "-d", "--pull", "never", "--restart", "no",
               "--name", f"{args.id}-{side}", "--label", f"lab.stage13.run={args.id}",
               "--network", "host", "--gpus", f"device={'ab'.index(side)}",
               "--cpuset-cpus", CPUSET[side]]
        for src in mounts:
            cmd += ["-v", src]
        for key, val in env.items():
            cmd += ["-e", f"{key}={val}"]
        py = "/opt/strata/.venv/bin/python"
        if args.nsys:
            cmd += ["--entrypoint", NSYS, IMAGE, "launch", "--session-new=s13", "--trace=cuda",
                    "--cuda-graph-trace=node", "--wait=all", py]
        else:
            cmd += ["--entrypoint", py, IMAGE]
        cmd += ["/opt/strata/terminal/serve/server.py", "--engine", "strata",
                "--config", "/opt/strata/config.json", "--host", "127.0.0.1", "--port", str(PORT[side])]
        save(leg / "command.json", cmd)
        cid = run(*cmd, timeout=45)
        self.owned[side] = cid
        self.update("loading", containers=self.owned)
        tick = time.monotonic()
        while time.monotonic() - tick < 300:
            self.tick()
            assert run("docker", "inspect", "-f", "{{.State.Running}}", cid) == "true"
            try:
                health = self.c2.get_json(url(side) + "/health", timeout=2)
                if health.get("loaded") and health.get("status") == "ok":
                    break
            except OSError:
                pass
            time.sleep(1)
        else:
            raise TimeoutError(f"{side} readiness")
        assert health.get("max_context") == 131072 and health.get("model") == model, health
        save(leg / "health-before.json", health)
        assert run("docker", "exec", cid, "sha256sum", "/opt/strata/engine/strata").split()[0] == expected_sha
        proc, = json.loads(run("docker", "exec", cid, "python3", "-c", PROBE))
        save(leg / "engine.json", proc | {"sha256": expected_sha})
        argv = proc["argv"]
        expected = dict(zip(("--max-context", "--prefill", "--prompt-cache", "--kv", "--kv-resident",
                            "--spec", "--draft-conf", "--draft", "--draft-fallback", "--draft-model"),
                            ("131072", "auto:8192", "0", "int8", "32768", "8", "0.7", "dflash2", "none",
                             "/stage10-data/dflash2/" + DRAFT_FILE)))
        assert "--mtp" not in argv and "--mmap-experts" in argv, argv
        assert all(argv.count(k) == 1 and argv[argv.index(k) + 1] == v for k, v in expected.items()), argv
        assert all(proc["env"].get(k) == v for k, v in env.items() if k.startswith("STRATA_")), proc
        self.process_snapshot(side, "ready")
        for row in run("docker", "top", cid, "-eo", "pid,comm").splitlines()[1:]:
            pid, name = row.split(maxsplit=1)
            if name == "strata":
                self.procs[side] = int(pid)
        return model

    def request(self, side, model, barrier):
        payload_path = LAB / "inputs" / f"payload-{side}.json"
        payload = load(payload_path)
        payload["model"] = model
        leg = self.paths / side
        save(leg / "payload.json", payload)
        data = self.c2.stream_complete(url(side), payload, barrier, time.perf_counter())
        save(leg / "request.json", data)
        metrics, last = self.c2.newest_request(url(side))
        save(leg / "metrics.json", metrics)
        health = self.c2.get_json(url(side) + "/health")
        save(leg / "health-after.json", health)
        self.process_snapshot(side, "after")
        usage = data["usage"]
        timings = data["timings"]
        assert usage.get("prompt_tokens") == 8192 and 256 <= usage.get("completion_tokens", 0) <= 384, usage
        assert timings.get("cache_n") == usage.get("prompt_tokens_details", {}).get("cached_tokens") == 0, data
        assert last.get("drafts_offered", 0) > 0 and health.get("loaded") and bool(data["text"]), last
        assert "\ufffd" not in data["text"] and data["finish_reason"] in {"length", "stop"}
        log = (leg / "engine.log").read_text(errors="replace")
        assert re.search(r"strata dflash2: \d+-token draft head", log), "DFlash2 head missing"
        assert "no MTP layer is loaded (--draft-fallback none)" in log, "Fallback status missing"
        return data

    def quality(self, side, model):
        expected = {"alpha": "VOLTA-7913", "beta": "TITAN-4428", "gamma": "STRATA-9051"}
        prompt = (
            "Read these log entries: A = VOLTA-7913, B = TITAN-4428, C = STRATA-9051. "
            "Return only a JSON object with three keys. Set alpha to the full code after A =, "
            "beta to the full code after B =, and gamma to the full code after C =. Copy every "
            "hyphen and digit. The letters A, B, and C are labels, and must not be the values."
        )
        body = {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 96,
                "seed": 520, "temperature": 0, "top_p": 1, "reasoning_effort": "none"}
        request = urllib.request.Request(url(side) + "/v1/chat/completions", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=45) as response:
            data = json.load(response)
        text = data["choices"][0]["message"]["content"].strip()
        result = {"response": data, "expected": expected, "pass": False}
        try:
            result["pass"] = json.loads(re.sub(r"^\x60\x60\x60(?:json)?\s*|\s*\x60\x60\x60$", "", text)) == expected
        except ValueError:
            pass
        save(self.paths / side / "quality.json", result | {"prompt": prompt})
        return result["pass"]

    def execute(self):
        self.preflight()
        if self.args.micro:
            self.micro()
            return
        sides = "ab" if self.args.dual else "a"
        models = {side: self.launch(side) for side in sides}
        if self.args.quality_only:
            passed = self.quality("a", models["a"])
            self.update("results_saved", verdict="PASS_QUALITY_SMOKE" if passed else "FAIL_QUALITY_SMOKE")
            return
        if self.args.nsys:
            start = run("docker", "exec", self.owned["a"], NSYS, "start", "--session=s13", "--sample=none",
                        "--cpuctxsw=none", "--output=/trial-logs/timeline", timeout=30)
            (self.paths / "nsys-start.log").write_text(start + "\n")
        self.update("running")
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=len(sides))
        try:
            barrier = threading.Barrier(len(sides))
            jobs = {side: pool.submit(self.request, side, models[side], barrier) for side in sides}
            while not all(job.done() for job in jobs.values()):
                self.tick()
                for job in jobs.values():
                    if job.done():
                        job.result()
                time.sleep(1)
            results = {s: job.result() for s, job in jobs.items()}
            if len(sides) == 2:
                overlap = min(r["end_abs"] for r in results.values()) - max(r["first_abs"] for r in results.values())
                assert overlap > 0, "No concurrent decode"
            else:
                overlap = 0
            save(self.paths / "summary.json", {"results": results, "overlap_s": overlap})
            self.update("results_saved", verdict="PASS_SHORT")
        finally:
            if self.args.nsys:
                profile = run("docker", "exec", self.owned["a"], NSYS, "stop", "--session=s13", timeout=90)
                (self.paths / "nsys-stop.log").write_text(profile + "\n")
            pool.shutdown(wait=False)
        if self.args.quality or (self.args.activity and self.args.quant == "s"):
            checks = []
            for side, model in models.items():
                self.tick()
                checks.append(self.quality(side, model))
            if not all(checks):
                self.update("results_saved", verdict="PASS_SHORT_QUALITY_FAIL")

    def micro(self):
        cases = [
            ("file-source", {}, ["file_expert_source_test", "--rotation-gpu"]),
            ("gr-write", {}, ["gr_write_norm_parity"]),
        ]
        for width in (1, 6):
            for arm in (0, 1):
                label = f"hc-t{width}-{arm}"
                cases.append((label, {"STRATA_HC_V100": str(arm), "STRATA_BENCH_DUMP": "/evidence/out.f32"},
                              ["hc_graph_bench", str(width), str(width)]))
        for label, env, cmd in cases:
            leg = self.paths / label
            leg.mkdir()
            docker = ["docker", "run", "-d", "--pull", "never", "--restart", "no", "--name",
                      f"{self.args.id}-{label}", "--label", f"lab.stage13.run={self.args.id}", "--gpus",
                      "device=0", "--network", "none", "--cpuset-cpus", CPUSET["a"], "--user",
                      f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp",
                      "-v", f"{LAB}:/stage13:ro", "-v", f"{leg}:/evidence", "--workdir", "/evidence"]
            for key, value in env.items():
                docker += ["-e", f"{key}={value}"]
            docker += ["--entrypoint", "/usr/bin/timeout", IMAGE, "180", f"/stage13/build/{cmd[0]}", *cmd[1:]]
            save(leg / "command.json", docker)
            cid = run(*docker, timeout=45)
            self.owned[label] = cid
            self.update("running", containers=self.owned)
            while run("docker", "inspect", "-f", "{{.State.Running}}", cid) == "true":
                self.tick()
                time.sleep(0.5)
            self.tick()
            text = run("docker", "logs", cid)
            (leg / "output.log").write_text(text + "\n")
            assert run("docker", "inspect", "-f", "{{.State.ExitCode}}", cid) == "0", text
            assert not re.search(r"cudaError|illegal memory|capture failed|out of memory", text, re.I), text

        parity = {}
        for width in (1, 6):
            vectors = []
            for arm in (0, 1):
                vector = array.array("f")
                vector.frombytes((self.paths / f"hc-t{width}-{arm}" / "out.f32").read_bytes())
                vectors.append(vector)
            off, on = vectors
            assert len(off) == len(on) and len(off) > 0
            error_sq = sum((a - b) ** 2 for a, b in zip(off, on))
            rel_rms = math.sqrt(error_sq / sum(a * a for a in off))
            max_abs = max(abs(a - b) for a, b in zip(off, on))
            assert math.isfinite(rel_rms) and rel_rms <= 2e-6 and max_abs <= 1e-3, (width, rel_rms, max_abs)
            parity[width] = {"relative_rms": rel_rms, "max_abs": max_abs, "values": len(off)}
        save(self.paths / "hc-parity.json", parity)
        self.update("results_saved", verdict="PASS_MICRO")

    def cleanup(self):
        for side, cid in self.owned.items():
            leg = self.paths / side
            owner = run("docker", "inspect", "-f", '{{index .Config.Labels "lab.stage13.run"}}', cid)
            assert owner == self.args.id, (cid, owner)
            if run("docker", "inspect", "-f", "{{.State.Running}}", cid) == "true":
                run("docker", "stop", "-t", "25", cid, timeout=45)
            (leg / "docker.log").write_text(run("docker", "logs", cid, timeout=30) + "\n")
            (leg / "container-final.txt").write_text(run("docker", "inspect", "-f",
                "{{.Id}} {{.Image}} {{.State.Status}} {{.State.ExitCode}} {{.State.OOMKilled}}", cid) + "\n")
        if self.owned:
            self.residency("after")
        self.tick()


def interrupt(signum, _frame):
    raise InterruptedError(f"signal {signum}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--materialize", type=Path)
    p.add_argument("--repo", type=Path, default=ROOT)
    p.add_argument("--id")
    p.add_argument("--engine", choices=("a", "b"))
    p.add_argument("--quant", choices=("xxs", "s"))
    p.add_argument("--route", type=int, choices=(0, 7), default=7)
    p.add_argument("--dual", action="store_true")
    p.add_argument("--verify-profile", action="store_true")
    p.add_argument("--nsys", action="store_true")
    p.add_argument("--quality", action="store_true")
    p.add_argument("--quality-only", action="store_true")
    p.add_argument("--micro", action="store_true")
    p.add_argument("--activity", action="store_true")
    a = p.parse_args()
    if a.materialize:
        materialize(a.materialize, a.repo)
        return
    if not (a.id and re.fullmatch(r"s13-[a-z0-9-]+", a.id) and a.engine and a.quant):
        p.error("Supply a unique Stage 13 ID, engine and quant")
    if (a.nsys or a.activity or a.quality_only or a.micro) and a.dual:
        p.error("Timeline collection is restricted to a solo diagnostic")
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGALRM):
        signal.signal(sig, interrupt)
    signal.alarm(1000)
    with (ROOT / "results/.stage13-experiment.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        trial = Trial(a, harness(a.repo))
        try:
            trial.execute()
        except BaseException as exc:
            trial.update("interrupted", verdict="INCONCLUSIVE", error=repr(exc))
            raise
        finally:
            try:
                trial.cleanup()
            except BaseException as exc:
                trial.update("interrupted", verdict="INCONCLUSIVE", cleanup_error=repr(exc))
                raise


if __name__ == "__main__":
    main()
