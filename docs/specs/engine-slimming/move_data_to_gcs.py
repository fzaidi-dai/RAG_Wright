"""RX-5 (ADR-0150): move the contract/compliance domain data from `data/` to Google Cloud Storage.

Phases, each run on its own (`upload`, `verify` and `databases` delete nothing):
  upload     copy each SOURCES path to `PREFIX/<path under data/>` with `gcloud storage cp`, logging every file to a
             manifest CSV (`--manifest-path`) and printing X/N progress from it;
  verify     check every local file has its object in GCS at the same size; write `MANIFEST` (path, bytes, status).
             Exits non-zero unless every file is there;
  databases  for each DATABASES entry: BACKUP DATABASE inside the ArcadeDB container, stream the zip to
             `PREFIX/arcadedb/`, and check the object's size; the container copy is removed only after it matches;
  delete     remove the local SOURCES whose every file verified (re-checked against `MANIFEST`), and DROP the
             DATABASES whose backup verified. Asks for nothing; run it only after `verify` and `databases` pass.

Run from the engine root with `.env` loaded (GOOGLE_APPLICATION_CREDENTIALS, ARCADEDB_*):
  set -a; . ./.env; set +a; UV_NO_SYNC=1 uv run python docs/specs/engine-slimming/move_data_to_gcs.py <phase>
"""
from __future__ import annotations

import base64
import csv
import json
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[3]
DATA = ROOT / "data"
PREFIX = "gs://dreamai-pocs-ragwright-ingest/rulewright-reference-data"
WORK = DATA / "rx5"  # gitignored, and not one of SOURCES
MANIFEST = WORK / "manifest.tsv"
# The bucket already holds these model families as one tar per model, from the reference pack's weights fetch
# (`models/reference-pack/v1/<family>/<model>.tar`): they are checked, not uploaded again.
ALREADY_IN_GCS = {f"models/{family}": f"gs://dreamai-pocs-ragwright-ingest/models/reference-pack/v1/{family}"
                  for family in ("laya", "setfit", "setfit_clause")}
_LOOSE_MODEL_FILES = sorted(f"models/{p.name}" for p in (DATA / "models").glob("*") if p.is_file())
SOURCES = [
    "models/ce", "models/legalbert_function", "models/ab_preds", *_LOOSE_MODEL_FILES, "cuad", "acord", "edgar", "compliance", "prod1_corpus", "gate1_cache", "gate2_cache", "cache",
    "arcadedb_backup_26.7.1",
    "eval/acord_unify", "eval/contract_parity", "eval/judge_gold", "eval/jev_variance", "eval/residual_gate",
    "eval/taxonomy_gaps", "eval/golden.json", "eval/okf_gold.json", "eval/contractnli_ev0_runs.json",
    "eval/contractnli_slice.jsonl", "eval/jev_choice.log", "eval/jev_compact.log", "eval/jev_prompt_p1.log",
    "eval/jev_prompt_p2.log", "eval/jev_prompt_p3.log", "eval/jev_prompt_p3_heldout.log", "eval/jev_prompt_p4.log",
    "eval/jev_prompt_p4_heldout.log", "eval/jev_variance.log",
]
DATABASES = ["ragwright_cuad_full", "ragwright_prod1", "ragwright_prod1_async"]
CONTAINER = os.environ.get("ARCADEDB_CONTAINER", "arcadedb-ragwright")
ENV = dict(os.environ)  # gcloud checks each upload itself (CRC32C); no second hashing pass here


def log(msg: str) -> None:
    print(msg, flush=True)


def local_files(rel: str) -> list[pathlib.Path]:
    path = DATA / rel
    return [path] if path.is_file() else sorted(p for p in path.rglob("*") if p.is_file())



def upload() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    total = sum(len(local_files(rel)) for rel in SOURCES)
    log(f"[upload] start N={total} files in {len(SOURCES)} sources -> {PREFIX}")
    done = [0]
    for i, rel in enumerate(SOURCES, 1):
        log_path = WORK / f"upload_{rel.replace('/', '_')}.csv"
        log_path.unlink(missing_ok=True)
        dest = f"{PREFIX}/{rel}" if (DATA / rel).is_file() else f"{PREFIX}/{rel.rsplit('/', 1)[0]}/" if "/" in rel else f"{PREFIX}/"
        stop = threading.Event()

        def watch(base=done[0], path=log_path):
            while not stop.wait(30):
                rows = max(0, sum(1 for _ in path.open()) - 1) if path.exists() else 0
                log(f"[upload] {base + rows}/{total} ({rel})")

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        cmd = ["gcloud", "storage", "cp", "-r", "--no-clobber", f"--manifest-path={log_path}", str(DATA / rel), dest]
        result = subprocess.run(cmd, env=ENV, capture_output=True, text=True)
        stop.set()
        done[0] += len(local_files(rel))
        status = "ok" if result.returncode == 0 else f"FAILED rc={result.returncode}: {result.stderr.strip()[-400:]}"
        log(f"[upload] {done[0]}/{total} source {i}/{len(SOURCES)} {rel}: {status}")
        if result.returncode:
            sys.exit(1)
    log(f"[upload] done {done[0]}/{total}")


def remote_objects() -> dict[str, tuple[int, str]]:
    out = subprocess.run(["gcloud", "storage", "objects", "list", f"{PREFIX}/**", "--format=json"],
                         env=ENV, capture_output=True, text=True, check=True).stdout
    prefix = PREFIX.removeprefix("gs://").split("/", 1)[1] + "/"
    return {o["name"].removeprefix(prefix): int(o["size"]) for o in json.loads(out)}


def _tar_sizes(prefix: str) -> dict[str, int]:
    out = subprocess.run(["gcloud", "storage", "objects", "list", f"{prefix}/*.tar", "--format=value(name,size)"],
                         env=ENV, capture_output=True, text=True, check=True).stdout
    return {pathlib.PurePosixPath(n).stem: int(sz) for n, sz in (line.split("\t") for line in out.splitlines())}


def verify() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    remote = remote_objects()
    files = [p for rel in SOURCES for p in local_files(rel)]
    log(f"[verify] start N={len(files)} local files against {len(remote)} objects, plus {len(ALREADY_IN_GCS)} families")
    bad = 0
    with MANIFEST.open("w", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(["path", "bytes", "location", "status"])
        for i, p in enumerate(files, 1):
            rel = str(p.relative_to(DATA))
            size, got = p.stat().st_size, remote.get(rel)
            status = "ok" if got == size else "missing" if got is None else f"size {got}"
            bad += status != "ok"
            w.writerow([rel, size, f"{PREFIX}/{rel}", status])
            if i % 2000 == 0 or i == len(files):
                log(f"[verify] {i}/{len(files)} bad={bad}")
        for family, prefix in ALREADY_IN_GCS.items():  # a model folder against its tar: sizes within 1%
            tars = _tar_sizes(prefix)
            for model in sorted(d for d in (DATA / family).iterdir() if d.is_dir()):
                size = sum(x.stat().st_size for x in model.rglob("*") if x.is_file())
                got = tars.get(model.name)
                status = "ok" if got and abs(got - size) <= 0.01 * got else "missing" if got is None else f"size {got}"
                bad += status != "ok"
                w.writerow([f"{family}/{model.name}/", size, f"{prefix}/{model.name}.tar", status])
    log(f"[verify] done: {len(files) - bad} ok, {bad} not ok -> {MANIFEST}")
    sys.exit(1 if bad else 0)


def _arcadedb(db: str, command: str) -> dict:
    req = urllib.request.Request(f"http://localhost:2480/api/v1/command/{db}", method="POST",
                                 data=json.dumps({"command": command, "language": "sql"}).encode(),
                                 headers={"Content-Type": "application/json"})
    auth = f"{os.environ['ARCADEDB_USER']}:{os.environ['ARCADEDB_PASSWORD']}".encode()
    req.add_header("Authorization", "Basic " + base64.b64encode(auth).decode())
    with urllib.request.urlopen(req, timeout=3600) as resp:  # noqa: S310 - the local ArcadeDB
        return json.load(resp)


def _arcadedb_server(command: str) -> dict:
    req = urllib.request.Request("http://localhost:2480/api/v1/server", method="POST",
                                 data=json.dumps({"command": command}).encode(),
                                 headers={"Content-Type": "application/json"})
    auth = f"{os.environ['ARCADEDB_USER']}:{os.environ['ARCADEDB_PASSWORD']}".encode()
    req.add_header("Authorization", "Basic " + base64.b64encode(auth).decode())
    with urllib.request.urlopen(req, timeout=600) as resp:  # noqa: S310 - the local ArcadeDB
        return json.load(resp)


def databases() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    rows = []
    log(f"[db] start N={len(DATABASES)}")
    for i, db in enumerate(DATABASES, 1):
        zip_name = _arcadedb(db, "BACKUP DATABASE")["result"][0]["backupFile"]
        src = f"/home/arcadedb/backups/{db}/{zip_name}"
        size = int(subprocess.run(["docker", "exec", CONTAINER, "stat", "-c", "%s", src], capture_output=True,
                                  text=True, check=True).stdout)
        dest = f"{PREFIX}/arcadedb/{db}/{zip_name}"
        cat = subprocess.Popen(["docker", "exec", CONTAINER, "cat", src], stdout=subprocess.PIPE)
        subprocess.run(["gcloud", "storage", "cp", "-", dest], stdin=cat.stdout, env=ENV, check=True)
        cat.wait()
        ok = remote_objects().get(f"arcadedb/{db}/{zip_name}") == size
        if ok:
            subprocess.run(["docker", "exec", CONTAINER, "rm", "-f", src], check=True)
        rows.append([db, zip_name, size, "ok" if ok else "size mismatch"])
        log(f"[db] {i}/{len(DATABASES)} {db} -> {dest}: {'ok' if ok else 'MISMATCH'}")
    with (WORK / "databases.tsv").open("w", newline="") as f:
        csv.writer(f, delimiter="\t", lineterminator="\n").writerows([["database", "zip", "bytes", "status"], *rows])
    sys.exit(0 if all(r[3] == "ok" for r in rows) else 1)


def delete() -> None:
    with MANIFEST.open() as f:
        status = {r["path"]: r["status"] for r in csv.DictReader(f, delimiter="\t")}
    with (WORK / "databases.tsv").open() as f:
        dbs = {r["database"]: r["status"] for r in csv.DictReader(f, delimiter="\t")}
    for rel in SOURCES:
        files = [str(p.relative_to(DATA)) for p in local_files(rel)]
        if not files or any(status.get(x) != "ok" for x in files):
            log(f"[delete] KEEP {rel}: not every file verified")
            continue
        target = DATA / rel
        shutil.rmtree(target) if target.is_dir() else target.unlink()
        log(f"[delete] removed data/{rel} ({len(files)} files)")
    for family in ALREADY_IN_GCS:  # verified model folders: their tar in the bucket is the copy
        models = sorted(d for d in (DATA / family).iterdir() if d.is_dir())
        if not models or any(status.get(f"{family}/{m.name}/") != "ok" for m in models):
            log(f"[delete] KEEP data/{family}: not every model verified")
            continue
        shutil.rmtree(DATA / family)
        log(f"[delete] removed data/{family} ({len(models)} models; copies in {ALREADY_IN_GCS[family]})")
    for db in DATABASES:
        if dbs.get(db) != "ok":
            log(f"[delete] KEEP database {db}: its backup did not verify")
            continue
        _arcadedb_server(f"drop database {db}")
        log(f"[delete] dropped database {db}")


if __name__ == "__main__":
    {"upload": upload, "verify": verify, "databases": databases, "delete": delete}[sys.argv[1]]()
