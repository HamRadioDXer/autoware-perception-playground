# Teaching sensor agent

The EXP01 monitor consumes **ROS 2 topics only**. It does not open CAN sockets,
inspect network interfaces, or probe serial devices. The default path is:

```
camera / LiDAR / IMU / GNSS drivers ── sensor_msgs topics ──┐
CAN ROS driver ── /from_can_bus (can_msgs/Frame) ───────────┤
I/O diagnostics driver ── /teaching/diagnostics/interfaces ┤
                                                        ↓
                                            teaching_sensor_agent
                                                        ↓
                        ROS status/services + atomic JSON snapshot
                                                        ↓
                                platform checks → evidence → report
                                                        ↓
                                            HTTP / WebSocket → Web
```

`teaching_io_bridge_node` is the optional hardware adapter supplied with this
package. It reads SocketCAN in receive-only mode and publishes real CAN frames;
network `if_nametoindex`/`getifaddrs` and serial `stat`/`access` probes publish a
`diagnostic_msgs/msg/DiagnosticArray`. Low-level Linux access is confined to this
separate driver. No student API can send CAN frames, change interfaces, or open a
serial port. Serial diagnostics confirm a readable character device, **not** a
successful sensor data exchange. Driver configuration is `config/io_bridge.yaml`.

If the vehicle already publishes `/from_can_bus`, set `can_enabled: false` in the
I/O driver configuration (or `ATP_IO_CAN_ENABLED=false` when starting the platform).
Use exactly one CAN publisher for that physical bus. The complete built-in adapter
can be disabled with `ATP_START_IO_BRIDGE=false` or the launch argument
`start_io_bridge:=false` when external drivers supply both topics.

## Monitoring and diagnostic contract

The monitor uses `config/sensors.yaml`; platform expectations use
`configs/topics.yaml`. These topic/type, device and threshold configurations are
checked together by `tests/acceptance/test_configuration_contract.py`.

- Cameras: `sensor_msgs/msg/Image` or `CompressedImage`; LiDAR: `PointCloud2`;
  IMU: `Imu`; GNSS: `NavSatFix`; CAN: `can_msgs/msg/Frame`.
- CAN online requires real incoming frames. A publisher or interface existing by
  itself is insufficient. Invalid DLC, ID and error frames fail data validation.
- Every interface diagnostic has the configured `status.name`, exact
  `status.hardware_id` (interface or device path), and one `values` entry with
  `key: expected`, matching the configured expected IP or `stat_only`.
- `header.stamp` must be current. Both message timestamp and local arrival age
  must be within the configured timeout (default 2000 ms). Future timestamps over
  500 ms, stale/absent messages, duplicate names, wrong identity/configuration,
  and `STALE` diagnostic levels produce `UNKNOWN`, never a passing result.
- `OK` passes; `WARN` is `WARNING`; `ERROR` fails. Unrelated diagnostic messages
  do not refresh an absent device's record.
- Before any sensor message arrives, its state is `UNKNOWN`; after an arrival
  timeout it becomes offline. Health uses steady-clock arrival timeouts.

The aggregate is published on `/teaching/diagnostics/sensors`, mirrored to
`/diagnostics`, and exposed through `/teaching/run_connectivity_check` and
`/teaching/run_time_sync_check`. The interface input uses its own topic to avoid
subscribing to the agent's aggregate output.

## Atomic backend snapshot

Each aggregate cycle writes `snapshot_path` (default
`/tmp/teaching_sensor_agent/status.json`) using a temporary file and atomic rename.
The contract has `schema: 1`, `acquisition_mode: ros2_topics`, an epoch-nanosecond
`generated_at`, and `source_kind: ros2_topic` on every sensor/interface observation.
Interface records include topic, diagnostic name, age, quality and driver detail.
The backend rejects older direct-I/O snapshots and mismatched topic sources.
Previously frozen submission/report evidence is preserved.

Timestamp comparisons use nearest neighbors only within the common overlap of
rolling header-stamp windows. CAN remains excluded from sensor hardware time-sync
scoring: the built-in bridge timestamps **driver receipt**, not hardware exposure.
GNSS `sensor_check_modes=connectivity` allows indoor `NO_FIX`/NaN coordinates while
actual messages arrive; `fix` mode requires a finite valid fix.

## Build and run

From the platform directory, in a fresh ROS shell:

```bash
source /opt/ros/humble/setup.bash
colcon build --base-paths ros2_ws/src --build-base ros2_ws/build \
  --install-base ros2_ws/install --packages-up-to teaching_sensor_agent \
  --symlink-install --cmake-args -DBUILD_TESTING=ON
source ros2_ws/install/setup.bash
ros2 launch teaching_sensor_agent sensor_agent.launch.py
```

The platform's `scripts/start_platform.sh` starts the I/O bridge before the monitor.
Stop/start both when changing configuration. `scripts/check_ros_topics.py` inspects
only the ROS graph and reports `GRAPH_READY`; that is not a health or grading pass.
Run the communication check to freeze the actual message-based evidence.

Tests include native diagnostic validity/freshness cases and an isolated ROS domain
launch test publishing CAN and interface messages. They do not establish physical
vehicle acceptance; actual CAN reception and installed sensor drivers must be tested
on the vehicle.
