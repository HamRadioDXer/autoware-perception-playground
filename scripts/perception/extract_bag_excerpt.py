"""Administrator-only reproducible real-Bag smoke excerpt; never a student API path."""

import argparse, pathlib, sqlite3, sys

p = argparse.ArgumentParser()
p.add_argument("source", type=pathlib.Path)
p.add_argument("output", type=pathlib.Path)
p.add_argument("--frames", type=int, default=12)
a = p.parse_args()
if a.output.exists():
    raise SystemExit("Refusing to overwrite an existing excerpt")
a.output.parent.mkdir(parents=True, exist_ok=True)
src = sqlite3.connect("file:" + str(a.source.resolve()) + "?mode=ro", uri=True)
dst = sqlite3.connect(a.output)
for name in ("topics", "messages"):
    sql = src.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()[0]
    dst.execute(sql)
cols = [r[1] for r in src.execute("pragma table_info(topics)")]
topics = list(
    src.execute(
        "SELECT * FROM topics WHERE type IN ('sensor_msgs/msg/PointCloud2','tf2_msgs/msg/TFMessage')"
    )
)
ids = {r[1]: r[0] for r in topics}
for row in topics:
    dst.execute("INSERT INTO topics VALUES (" + ",".join("?" for _ in row) + ")", row)
point_id = ids["/ouster/points"]
frames = list(
    src.execute(
        "select * from messages where topic_id=? order by timestamp limit ?",
        (point_id, a.frames),
    )
)
last = max(r[2] for r in frames)
for row in frames:
    dst.execute("INSERT INTO messages VALUES (" + ",".join("?" for _ in row) + ")", row)
for topic in ("/tf_static", "/tf"):
    if topic not in ids:
        continue
    query = "select * from messages where topic_id=?" + (
        " and timestamp<=?" if topic == "/tf" else ""
    )
    params = (ids[topic], last) if topic == "/tf" else (ids[topic],)
    for row in src.execute(query, params):
        dst.execute(
            "INSERT INTO messages VALUES (" + ",".join("?" for _ in row) + ")", row
        )
dst.execute("CREATE INDEX timestamp_idx ON messages(timestamp)")
dst.commit()
print(
    "copied",
    len(frames),
    "real point messages, TF ids",
    ids,
    "bytes",
    a.output.stat().st_size,
)
dst.close()
src.close()
