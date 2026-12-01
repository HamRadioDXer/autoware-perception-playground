# Teaching bag manager

This node records an operator-configured, immutable topic set directly through `rosbag2_cpp` to
MCAP. Neither the ROS service nor the backend file contract can inject a topic, storage plugin,
shell command, or output path outside the configured root.

The backend bridge uses `job_root/requests/<job_id>.request.json` and
`job_root/results/<job_id>.result.json` (default `job_root=/tmp/teaching_bag_manager`). Requests
must use `schema_version: 1`, `storage_id: mcap`, `read_only: true`, an allowed integral duration,
the exact complete fixed-topic set, a matching safe `job_id`, and an output path strictly below
`allowed_output_root`. Results are atomically replaced while `RUNNING` and at completion. A final
result reports wall duration plus reader-derived bag duration, readability, message count and a
deserialized sample-valid flag for every topic.

On startup, an old request with no terminal result (or a stale `PENDING`/`RUNNING` result) is
closed as `FAILED` with `RECOVERY_REQUIRED`; this prevents backend captures from remaining pending
after a manager crash. Existing rosbag capture state files are likewise marked `INTERRUPTED`.

The default allowlist contains six cameras, concatenated LiDAR, IMU, GNSS, classic SocketCAN,
`/tf`, and `/tf_static`. Change deployment paths through parameters, not request JSON.
