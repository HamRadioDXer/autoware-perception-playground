import argparse, json, pathlib, time
import httpx

ROOT = pathlib.Path(__file__).resolve().parents[2]
p = argparse.ArgumentParser()
p.add_argument("--api", default="http://127.0.0.1:8006/api/v1")
a = p.parse_args()
client = httpx.Client(base_url=a.api, timeout=120, trust_env=False)


def call(method, path, **kwargs):
    r = client.request(method, path, **kwargs)
    if r.status_code >= 400:
        raise RuntimeError((method, path, r.status_code, r.text))
    return r.json()


token = call(
    "POST", "/auth/login", json={"username": "student01", "password": "Student01!"}
)["access_token"]
client.headers["Authorization"] = "Bearer " + token
s = call("POST", "/experiments/EXP06/sessions", json={})
sid = s["id"]
base = f"/sessions/{sid}/perception"
results = []


def wait_job(j):
    start = time.monotonic()
    while time.monotonic() - start < 600:
        o = call("GET", base)
        now = next(x for x in o["jobs"] if x["id"] == j["id"])
        if now["status"] not in ("QUEUED", "RUNNING"):
            if now["status"] != "SUCCEEDED":
                raise RuntimeError(now)
            return o
        time.sleep(1)
    raise TimeoutError("job exceeded verification limit")


for fmt in ("sqlite", "mcap"):
    directory = ROOT / f"data/verification/exp06-20260926/t4-{fmt}"
    files = sorted(directory.glob("*"))
    ds = call(
        "POST",
        base + "/datasets",
        json={
            "name": f"T4 真实点云 · {fmt} 导入验收",
            "files": [{"name": f.name, "size_bytes": f.stat().st_size} for f in files],
        },
    )
    for i, path in enumerate(files):
        with path.open("rb") as f:
            r = client.put(
                base + f"/datasets/{ds['id']}/files/{i}",
                content=iter(lambda: f.read(1024 * 1024), b""),
                headers={"Content-Type": "application/octet-stream"},
            )
            r.raise_for_status()
    o = wait_job(call("POST", base + f"/datasets/{ds['id']}/commit", json={}))
    d = next(d for d in o["datasets"] if d["id"] == ds["id"])
    o = wait_job(
        call(
            "POST",
            base + f"/datasets/{ds['id']}/stream",
            json={"stream_id": d["streams"][0]["id"]},
        )
    )
    d = next(d for d in o["datasets"] if d["id"] == ds["id"])
    print(fmt, d, flush=True)
    results.append(d)
    c = o["course"]
    params = {
        "dataset_id": ds["id"],
        **{
            a: {k: v["default"] for k, v in spec.items()}
            for a, spec in c["parameters"].items()
        },
    }
    call("PUT", base + "/parameters", json=params)
    if fmt == "mcap":
        for algo in ("cluster", "centerpoint"):
            o = wait_job(
                call(
                    "POST", base + "/runs", json={"kind": "PRACTICE", "algorithm": algo}
                )
            )
            print(algo, o["runs"][-1]["snapshot"]["metrics"], flush=True)
(ROOT / "data/verification/exp06-20260926/import-acceptance.json").write_text(
    json.dumps(
        {"session_id": sid, "datasets": results, "overview": o},
        ensure_ascii=False,
        indent=2,
    )
)
print("session", sid, "COMPLETE")
