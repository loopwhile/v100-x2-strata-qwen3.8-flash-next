#!/usr/bin/env python3
"""Versioned G-series request layer. No container lifecycle or automatic retries."""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import math
import re
import socket
import statistics
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

import c2_v100_contract as c2

ROOT = Path(__file__).resolve().parents[1]
MANIFESTS = {v: ROOT / f"bench/workloads/v100-gates-{v}.json" for v in ("v1", "v2")}
MANIFEST = MANIFESTS["v2"]
GATES = ("G1", "G2", "G3", "G4")
EXPECTED = ((1024, 1024, 256, 1, 1), (32768, 32768, 4096, 4096, 3),
            (65536, 65536, 4096, 4096, 3), (126976, 126968, 4096, 4096, 3))


def need(condition, message):
    if not condition:
        raise ValueError(message)


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save(path, data):
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":")).encode()).hexdigest()


def file_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def manifest_path(m):
    version = {"V100-DUAL-GATES-v1": "v1", "V100-DUAL-GATES-v2": "v2"}.get(m["workload_id"])
    need(version is not None, "wrong workload")
    return MANIFESTS[version]


def contract(version="v2"):
    need(version in MANIFESTS, "unknown contract version")
    m = load(MANIFESTS[version])
    need(m["workload_id"] == f"V100-DUAL-GATES-{version}", "wrong workload")
    need(m["schema_version"] == int(version[1:]), "schema version")
    expected_context = 262144 if version == "v2" else 131072
    need(m["context_tokens"] == expected_context and m["strata_context_slack"] == 8, "context contract")
    need(m.get("vision_required", False) is (version == "v2"), "vision contract")
    need(m["sampling"] == {"temperature": 0, "top_p": 1, "seed": 520}, "sampling contract")
    legacy = load(MANIFESTS["v1"])
    for key in ("g1_instruction", "scored_instruction", "source_manifest", "source_manifest_sha256"):
        need(m[key] == legacy[key], f"changed workload {key}")
    need(m["prefix_cache"] == 0 and m["prefill_chunk_max"] == 8192 and m["kv"] == "int8", "runtime contract")
    need(tuple(m["gates"]) == GATES, "gate IDs")
    for name, expected in zip(GATES, EXPECTED):
        g = m["gates"][name]
        got = tuple(g[k] for k in ("nominal_input_tokens", "input_tokens", "max_output_tokens",
                                  "min_output_tokens", "repetitions"))
        need(got == expected and g["scored"] == (name != "G1"), f"changed {name} contract")
        need(g["input_tokens"] + g["max_output_tokens"] + m["strata_context_slack"] <= m["context_tokens"], "context overflow")
    source = ROOT / m["source_manifest"]
    need(file_sha(source) == m["source_manifest_sha256"] == c2.EXPECTED_MANIFEST_SHA256,
         "legacy seed manifest SHA mismatch")
    return m


def marker(side):
    return "P520_G1_" + side.upper() + "_OK"


def calibrate(spec, gate, manifest, tok, template, frontend):
    """Exact post-template length; fail closed if calibration cannot hit it."""
    target = gate["input_tokens"]
    config = {"output_tokens": gate["max_output_tokens"], "sampling": manifest["sampling"]}
    spec = dict(spec)
    spec["final_instruction"] = (manifest["scored_instruction"].format(project=spec["project_id"])
                                 if gate["scored"] else
                                 manifest["g1_instruction"].format(marker=marker(spec["project_id"])))

    def make(units, pad):
        text = c2.render(spec, units, diversify_identifiers=True)
        prefix, instruction = text.split("\n# FINAL REQUEST\n", 1)
        body = c2.request_body(prefix + " note" * pad + "\n# FINAL REQUEST\n" + instruction, config)
        messages, tools, kwargs = frontend(body)
        ids = tok.encode(template.render(messages, tools, **kwargs), parse_special=True)
        return body, list(ids)

    need(len(make(0, 0)[1]) <= target, "base prompt too long")
    lo, hi = 0, 1
    while len(make(hi, 0)[1]) <= target:
        lo, hi = hi, hi * 2
        need(hi <= manifest["context_tokens"], "unable to bracket prompt")
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if len(make(mid, 0)[1]) <= target:
            lo = mid
        else:
            hi = mid
    units = lo
    body, ids = make(units, 0)
    if len(ids) == target:
        return body, ids
    # ' note' normally contributes one Qwen token; count with the actual frontend,
    # rather than assuming it. Binary search then bounded local search.
    lo, hi = 0, (target - len(ids)) * 4 + 256
    while lo <= hi:
        mid = (lo + hi) // 2
        body, ids = make(units, mid)
        if len(ids) == target:
            return body, ids
        if len(ids) < target:
            lo = mid + 1
        else:
            hi = mid - 1
    for pad in range(max(0, lo - 16), lo + 17):
        body, ids = make(units, pad)
        if len(ids) == target:
            return body, ids
    raise ValueError(f"cannot calibrate {spec['project_id']} to exactly {target} tokens")


def prepare(a, m):
    c2.STRATA = a.strata_root
    tok, template, frontend = c2.load_tokenizer_and_template(a.config)
    tpath = Path(load(a.config)["tokenizer"])
    tokenizer_hashes = {name: file_sha(tpath / name) for name in
                        ("vocab.json", "merges.txt", "token_type.json", "chat_template.jinja")}
    seed = load(ROOT / m["source_manifest"])
    a.out.mkdir(parents=True, exist_ok=False)
    meta = {"workload_id": m["workload_id"], "manifest_sha256": file_sha(manifest_path(m)),
            "gate": a.gate, "tokenizer_hashes": tokenizer_hashes, "items": {}}
    for side, spec in zip("ab", seed["requests"]):
        body, ids = calibrate(spec, m["gates"][a.gate], m, tok, template, frontend)
        save(a.out / f"payload-{side}.json", body)
        save(a.out / f"tokens-{side}.json", ids)
        meta["items"][side] = {"payload_sha256": digest(body), "token_ids_sha256": digest(ids),
                               "prompt_tokens": len(ids)}
    need(meta["items"]["a"]["token_ids_sha256"] != meta["items"]["b"]["token_ids_sha256"],
         "identical prompts")
    save(a.out / "workload.json", meta)
    print(json.dumps(meta, indent=2))


def command(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT, timeout=30).strip()


PROBE = """import json,pathlib
out=[]
for p in pathlib.Path('/proc').glob('[0-9]*'):
    try:
        argv=p.joinpath('cmdline').read_bytes().decode().strip(chr(0)).split(chr(0))
        if argv and pathlib.Path(argv[0]).name=='strata' and '--max-context' in argv:
            env=dict(v.split('=',1) for v in p.joinpath('environ').read_bytes().decode().split(chr(0))
                     if v.startswith('STRATA_') and '=' in v)
            out.append({'pid':int(p.name),'argv':argv,'env':env})
    except (FileNotFoundError,ProcessLookupError,PermissionError):
        pass
print(json.dumps(out))
"""


def validate_engine_args(argv, m):
    for k, v in {"--max-context": str(m["context_tokens"]), "--prefill": "auto:8192", "--prompt-cache": "0",
                 "--kv": "int8", "--draft": "dflash2", "--draft-fallback": "none"}.items():
        need(argv.count(k) == 1 and argv.index(k) + 1 < len(argv) and argv[argv.index(k) + 1] == v,
             f"missing/effective flag {k}={v}")
    if m.get("vision_required"):
        need(argv.count("--vision") == 1, "vision flag required")
    need("--layer-split" not in argv and "--mtp" not in argv, "wrong topology or draft")


def inspect_pair(a, m=None):
    need(socket.gethostname() == "p520-llm", "run only on P520")
    need(a.execute, "explicit --execute is required")
    m = m if m is not None else contract()
    need(a.port_a != a.port_b and all(1024 <= p <= 65535 and p not in (8080, 8081, 18080, 18081)
                                      for p in (a.port_a, a.port_b)), "isolated ports required")
    containers = (a.container_a, a.container_b)
    need(len(set(containers)) == 2, "distinct containers")
    need(all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", n) and
             not n.startswith("p520-llm-") for n in containers), "no serving/rollback containers")
    need(re.fullmatch(r"sha256:[0-9a-f]{64}", a.image_sha) and
         re.fullmatch(r"[0-9a-f]{64}", a.engine_sha), "pin full image and engine hashes")
    need(command("systemctl", "is-active", "v100-clock-lock") == "active", "clock service inactive")
    clock = command("journalctl", "-q", "-b", "-u", "v100-clock-lock", "--no-pager")
    need(clock.count("gpuClkMin 135, gpuClkMax 1245") >= 2, "clock journal mismatch")
    gpu = command("nvidia-smi", "--query-gpu=index,power.limit,clocks.sm,ecc.errors.uncorrected.volatile.total,ecc.errors.uncorrected.aggregate.total",
                  "--format=csv,noheader,nounits")
    rows = [row.split(",") for row in gpu.splitlines()]
    need(len(rows) == 2 and all(float(row[1]) == 150 and 0 < float(row[2]) <= 1245
                                and int(row[3]) == int(row[4]) == 0 for row in rows), "GPU policy/ECC")
    info = json.loads(command("docker", "inspect", *containers))
    need(len(info) == 2 and set(command("docker", "ps", "-q", "--no-trunc").splitlines()) ==
         {d["Id"] for d in info}, "exclusive experiment containers required")
    receipts = {}
    for i, side in enumerate("ab"):
        d = info[i]
        hc = d["HostConfig"]
        need(d["State"]["Running"] and d["Image"] == a.image_sha, "wrong image or not running")
        need(hc["NetworkMode"] == "host" and hc["CpusetCpus"] == ("0-2,6-8", "3-5,9-11")[i],
             "wrong network/cpuset")
        devices = hc.get("DeviceRequests") or []
        need(any(dev.get("DeviceIDs") == [str(i)] for dev in devices), "wrong physical GPU")
        proc = json.loads(command("docker", "exec", containers[i], "python3", "-c", PROBE))
        need(len(proc) == 1, "expected one engine process")
        argv = proc[0]["argv"]
        validate_engine_args(argv, m)
        actual = command("docker", "exec", containers[i], "sha256sum", argv[0]).split()[0]
        need(actual == a.engine_sha, "engine SHA mismatch")
        receipts[side] = {"container_id": d["Id"], "started_at": d["State"]["StartedAt"],
                          "image_sha": d["Image"], "engine_sha": actual,
                          "cpuset": hc["CpusetCpus"], "gpu": i, **proc[0]}
    need(receipts["a"]["env"] == receipts["b"]["env"] or
         a.asymmetric_env_reviewed, "different STRATA env; review intentionally side-specific paths")
    return receipts


def health(base, model, m=None):
    m = m if m is not None else contract()
    h = c2.get_json(base + "/health")
    need(h.get("status") == "ok" and h.get("loaded") is True and h.get("model") == model
         and h.get("max_context") == m["context_tokens"], f"health/model/context mismatch {base}")
    if m.get("vision_required"):
        need(h.get("images") is True, f"vision health mismatch {base}")
    return h


def stream(base, body, barrier, origin):
    barrier.wait(timeout=60)
    submitted = time.perf_counter()
    req = urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Accept": "text/event-stream"})
    first, finish, usage, timings, done = None, None, None, None, False
    pieces = []
    with urllib.request.urlopen(req, timeout=1800) as response:
        for raw in response:
            line = raw.decode("utf-8").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                done = True
                break
            chunk = json.loads(payload)
            need(not chunk.get("error"), f"stream error: {chunk.get('error')}")
            usage = chunk.get("usage") or usage
            timings = chunk.get("timings") or timings
            for choice in chunk.get("choices") or []:
                finish = choice.get("finish_reason") or finish
                delta = choice.get("delta") or {}
                piece = (delta.get("content") or "") + (delta.get("reasoning_content") or "")
                if piece:
                    if first is None:
                        first = time.perf_counter()
                    pieces.append(piece)
    end = time.perf_counter()
    return {"submitted_s": submitted - origin, "first_abs": first, "end_abs": end,
            "ttft_s": first - submitted if first is not None else None, "wall_s": end - submitted,
            "finish_reason": finish, "done": done, "usage": usage or {}, "timings": timings or {},
            "text": "".join(pieces)}


def verdict(gate_id, gate, side, result, last):
    u, t = result["usage"], result["timings"]
    output = u.get("completion_tokens")
    ok = (result["done"] and result["finish_reason"] in ("length", "stop") and
          u.get("prompt_tokens") == gate["input_tokens"] and isinstance(output, int) and
          gate["min_output_tokens"] <= output <= gate["max_output_tokens"] and
          t.get("cache_n") == 0 and u.get("prompt_tokens_details", {}).get("cached_tokens") == 0 and
          last.get("drafts_offered", 0) > 0 and bool(result["text"].strip()) and
          "\ufffd" not in result["text"] and result["ttft_s"] is not None)
    if gate_id == "G1":
        ok = ok and result["text"].strip() == marker(side)
    else:
        ok = ok and all(isinstance(t.get(k), (int, float)) and math.isfinite(t[k]) and t[k] > 0
                        for k in ("prompt_per_second", "predicted_per_second"))
    return bool(ok)


def run(a, m):
    gate = m["gates"][a.gate]
    meta = load(a.prepared / "workload.json")
    need(meta["workload_id"] == m["workload_id"] and meta["manifest_sha256"] == file_sha(manifest_path(m)) and
         meta["gate"] == a.gate, "payload contract")
    bodies = {}
    for side in "ab":
        body = load(a.prepared / f"payload-{side}.json")
        ids = load(a.prepared / f"tokens-{side}.json")
        item = meta["items"][side]
        need(digest(body) == item["payload_sha256"] and digest(ids) == item["token_ids_sha256"] and
             len(ids) == item["prompt_tokens"] == gate["input_tokens"] and
             body["max_tokens"] == gate["max_output_tokens"], "payload or token hash/count mismatch")
        bodies[side] = body
    need(meta["items"]["a"]["token_ids_sha256"] != meta["items"]["b"]["token_ids_sha256"], "same prompts")
    a.out.mkdir(parents=True, exist_ok=False)
    try:
        receipts = inspect_pair(a, m)
        save(a.out / "engine-receipts.json", receipts)
        save(a.out / "workload.json", meta)
        bases = {"a": f"http://127.0.0.1:{a.port_a}", "b": f"http://127.0.0.1:{a.port_b}"}
        models = {"a": a.model_a, "b": a.model_b}
        need(models["a"] != models["b"] and all(a.quant.lower() in name.lower() for name in models.values()),
             "canonical model names must match quant")
        for side in "ab":
            before = health(bases[side], models[side], m)
            metrics = c2.get_json(bases[side] + "/metrics")
            need(not metrics.get("requests"), "fresh process with no prior requests required")
            save(a.out / f"before-{side}.json", {"health": before, "metrics": metrics})
            bodies[side]["model"] = models[side]
            save(a.out / f"payload-{side}.json", bodies[side])
        stop = threading.Event()
        samples = []

        def sample():
            while not stop.is_set():
                row = {"t": time.perf_counter()}
                for side in "ab":
                    try:
                        row[side] = c2.get_json(bases[side] + "/status", timeout=2)
                    except Exception as exc:
                        row[side] = {"error": repr(exc)}
                samples.append(row)
                stop.wait(0.2)

        watcher = threading.Thread(target=sample, daemon=True)
        watcher.start()
        barrier, origin = threading.Barrier(2), time.perf_counter()
        results, errors = {}, {}
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                futures = {side: pool.submit(stream, bases[side], bodies[side], barrier, origin)
                           for side in "ab"}
                for side, future in futures.items():
                    try:
                        results[side] = future.result()
                        save(a.out / f"response-{side}.json", results[side])
                    except Exception as exc:
                        errors[side] = repr(exc)
        finally:
            stop.set()
            watcher.join(timeout=5)
            save(a.out / "status-samples.json", samples)
        need(not errors, f"request errors {errors}")
        overlap_start = max((res["first_abs"] or res["end_abs"]) for res in results.values())
        overlap_end = min(res["end_abs"] for res in results.values())
        overlap = max(0.0, overlap_end - overlap_start)
        answering = sum(overlap_start <= row["t"] <= overlap_end and
                        all(row.get(s, {}).get("phase") == "answering" for s in "ab")
                        for row in samples)
        summary = {"workload_id": m["workload_id"], "manifest_sha256": file_sha(manifest_path(m)),
                   "gate": a.gate, "recipe": a.recipe, "quant": a.quant,
                   "image_sha": a.image_sha, "engine_sha": a.engine_sha, "prepared": meta,
                   "batch_id": a.out.name, "processes": {s: [receipts[s]["container_id"], receipts[s]["started_at"]]
                                                       for s in "ab"},
                   "decode_overlap_s": overlap, "both_answering_samples": answering,
                   "submission_skew_s": abs(results["a"]["submitted_s"] - results["b"]["submitted_s"]),
                   "agents": {}}
        for side in "ab":
            result = results[side]
            metrics, last = c2.newest_request(bases[side])
            post = health(bases[side], models[side], m)
            save(a.out / f"after-{side}.json", {"metrics": metrics, "health": post})
            summary["agents"][side] = {"pass": verdict(a.gate, gate, side, result, last),
                                      "prompt_tokens": result["usage"].get("prompt_tokens"),
                                      "output_tokens": result["usage"].get("completion_tokens"),
                                      "finish_reason": result["finish_reason"], "ttft_s": result["ttft_s"],
                                      "wall_s": result["wall_s"],
                                      "prefill_tok_s": result["timings"].get("prompt_per_second"),
                                      "decode_tok_s": result["timings"].get("predicted_per_second"),
                                      "last_request": last}
        passed = all(x["pass"] for x in summary["agents"].values())
        if gate["scored"]:
            passed = passed and overlap > 0 and answering > 0
        summary["verdict"] = "MECHANICAL_PASS_NOT_OFFICIAL" if passed else "INVALID"
        save(a.out / "summary.json", summary)
        print(json.dumps(summary, indent=2))
        return 0 if passed else 2
    except Exception as exc:
        save(a.out / "failure.json", {"verdict": "INVALID", "error": repr(exc)})
        raise


def summarize(a, m):
    rows = [load(p) for p in a.summaries]
    gate = m["gates"][a.gate]
    need(len(rows) == gate["repetitions"], "wrong number of valid batches")
    first = rows[0]
    keys = ("workload_id", "manifest_sha256", "gate", "recipe", "quant", "image_sha", "engine_sha", "prepared")
    need(all(row["verdict"] == "MECHANICAL_PASS_NOT_OFFICIAL" and row["gate"] == a.gate and
             row["workload_id"] == m["workload_id"] and row["manifest_sha256"] == file_sha(manifest_path(m)) and
             all(row[key] == first[key] for key in keys) for row in rows), "mismatched or invalid batches")
    need(len({row["batch_id"] for row in rows}) == len(rows), "duplicate batch")
    for side in "ab":
        need(len({tuple(row["processes"][side]) for row in rows}) == len(rows), "process reuse")
    out = {"gate": a.gate, "recipe": first["recipe"], "quant": first["quant"],
           "batch_ids": [row["batch_id"] for row in rows], "verdict": "MECHANICAL_ONLY_REVIEW_SAFETY_AND_QUALITY"}
    if gate["scored"]:
        out["medians"] = {side: {key: statistics.median(row["agents"][side][key] for row in rows)
                                 for key in ("prefill_tok_s", "decode_tok_s", "ttft_s", "wall_s")}
                          for side in "ab"}
    print(json.dumps(out, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract", choices=("v1", "v2"), default="v2", help="serving envelope version; v2 is current")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("plan", help="validate and print offline matrix")
    p = sub.add_parser("prepare")
    p.add_argument("--gate", choices=GATES, required=True)
    p.add_argument("--config", type=Path, required=True)
    p.add_argument("--strata-root", type=Path, default=Path("/opt/strata/terminal"))
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("run")
    p.add_argument("--gate", choices=GATES, required=True)
    p.add_argument("--prepared", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--recipe", required=True)
    p.add_argument("--quant", choices=("IQ3_XXS", "IQ3_S"), required=True)
    p.add_argument("--image-sha", required=True)
    p.add_argument("--engine-sha", required=True)
    p.add_argument("--execute", action="store_true", help="authorized isolated run, external safety supervision required")
    p.add_argument("--asymmetric-env-reviewed", action="store_true")
    for side in "ab":
        p.add_argument(f"--port-{side}", type=int, required=True)
        p.add_argument(f"--container-{side}", required=True)
        p.add_argument(f"--model-{side}", required=True)
    p = sub.add_parser("summarize")
    p.add_argument("--gate", choices=GATES, required=True)
    p.add_argument("summaries", nargs="+", type=Path)
    a = parser.parse_args()
    m = contract(a.contract)
    if a.action == "plan":
        print(json.dumps({"workload_id": m["workload_id"], "manifest_sha256": file_sha(manifest_path(m)),
                          "context_tokens": m["context_tokens"], "vision_required": m.get("vision_required", False),
                          "gates": m["gates"], "batches_per_recipe": sum(g["repetitions"] for g in m["gates"].values()),
                          "gpu_execution": False}, indent=2))
    elif a.action == "prepare":
        prepare(a, m)
    elif a.action == "run":
        return run(a, m)
    else:
        summarize(a, m)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
