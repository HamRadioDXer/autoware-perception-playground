#!/usr/bin/env python3
"""Only manages the atp-camera-* namespace. Never touches original Hub units."""
import argparse
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from deploy.camera_preview.runtime_state import live_status_path
STATE = ROOT/'var/camera-preview'
RECORDING = json.loads((ROOT/'deploy/camera_preview/cameras.json').read_text()).get('recording', {}).get('enabled', False)
BUILD = ROOT/('build/camera_hub_recording' if RECORDING else 'build/camera_hub')
CHANNELS = json.loads((ROOT/'deploy/camera_preview/cameras.json').read_text())['channels']
assert [c['id'] for c in CHANNELS] == [f'video{i}' for i in range(6)], 'Expected six explicit camera channels'
UNITS = ['atp-camera-media.service'] + [f"atp-camera-preview@{c['id']}.service" for c in CHANNELS]


def run(*cmd, **kw):
    subprocess.run(cmd, check=True, **kw)


def environment():
    result = {key: value for key, value in os.environ.items() if key in ('HOME','USER','LANG','XDG_RUNTIME_DIR','DBUS_SESSION_BUS_ADDRESS')}
    result['PATH'] = '/usr/local/cuda/bin:/usr/bin:/bin:/usr/sbin:/sbin'
    result['GST_PLUGIN_PATH'] = str(STATE/'deps/extracted/usr/lib/aarch64-linux-gnu/gstreamer-1.0')
    result['PYTHONNOUSERSITE'] = '1'
    result['ROS_LOCALHOST_ONLY'] = '1'
    return result


def install():
    STATE.mkdir(parents=True, exist_ok=True)
    key = STATE/'gateway.key'
    if not key.exists():
        fd = os.open(key, os.O_WRONLY|os.O_CREAT|os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(secrets.token_hex(32))
    unitdir = Path.home()/'.config/systemd/user'
    unitdir.mkdir(parents=True, exist_ok=True)
    for name, action in [('atp-camera-media.service','gateway'), ('atp-camera-preview@.service','capture %i')]:
        content = f'''[Unit]
Description=Teaching platform camera preview ({action})
StartLimitIntervalSec=0
[Service]
Type=simple
Environment=ROS_LOCALHOST_ONLY=1
ExecStart=/usr/bin/python3 "{ROOT}/deploy/camera_preview/control.py" {action}
Restart=on-failure
RestartSec=3
TimeoutStopSec=10
KillMode=control-group
StandardOutput=append:{STATE}/service-output.log
StandardError=inherit
[Install]
WantedBy=default.target
'''
        (unitdir/name).write_text(content)
    run('systemctl','--user','daemon-reload')


def boot_link_present(camera):
    """Read the kernel's current-boot link mask; never STREAMON an absent link.

    This is a cold-start gate, NOT a hot-plug detector. Device nodes and the
    driver's ENUMINPUT 'ok' value exist even when the sensor is disconnected.
    """
    presence = camera.get('presence')
    if not presence:
        return None if camera.get('reserved') else True
    try:
        bus, address, link = presence['i2c_bus'], presence['deserializer_address'], presence['link']
        if type(bus) is not int or not 0 <= bus < 128 or not re.fullmatch(r'[0-9a-f]{4}', address) or type(link) is not int or not 0 <= link < 4:
            return None
        boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip().replace('-','')
        result = subprocess.run(['journalctl','-b','-k','--no-pager','-o','json','-g','max96712.*ser lock_mask'],
                                capture_output=True,text=True,timeout=5,env=environment())
        if result.returncode:
            return None
        values = []
        for line in result.stdout.splitlines():
            record = json.loads(line)
            if record.get('_BOOT_ID') != boot:
                continue
            match = re.search(r'^max96712 '+re.escape(f'{bus}-{address}')+r': .*ser lock_mask = (0x[0-9a-fA-F]+|[0-9]+)\b', record.get('MESSAGE',''))
            if match:
                mask = int(match[1],16 if match[1].startswith('0x') else 10)
                if not 0 <= mask <= 15:
                    return None
                values.append(bool(mask & (1 << link)))
        return values[-1] if values else None
    except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired):
        return None


def capture(channel):
    config = json.loads((ROOT/'deploy/camera_preview/cameras.json').read_text())
    camera = next((c for c in config['channels'] if c['id'] == channel), None)
    if camera is None or channel not in [f'video{i}' for i in range(6)]:
        raise SystemExit('Unknown camera')
    i = int(channel[5:])
    if config['source'] != {'width':1920,'height':1080,'fps':30} or config['preview'] != {'width':1280,'height':720,'fps':30,'bitrate':2000000}:
        raise SystemExit('Unsupported preview profile; update the pipeline and UI together')
    pinned = camera['expected_device_name']
    reserved = camera.get('reserved', False)
    retry_seconds = max(3, min(60, int(camera.get('retry_seconds', 5))))
    status, error = live_status_path(STATE, f'{channel}.json'), STATE/f'{channel}.error.json'
    STATE.mkdir(parents=True, exist_ok=True)
    identity = {'pid':os.getpid(), 'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                'start_ticks':Path('/proc/self/stat').read_text().rsplit(')',1)[1].split()[19]}
    stopping = False
    child = None
    ever_received = False
    consecutive_failures = 0
    retry_delay = retry_seconds
    blocked_after_failure = False

    def publish(state, detail):
        temp = error.with_suffix('.tmp')
        temp.write_text(json.dumps({**identity, 'state':state, 'message':detail[-1200:],
                                   'requires_boot_link':bool(camera.get('presence')), 'blocked_after_failure':blocked_after_failure,
                                   'retry_seconds':retry_delay, 'updated_monotonic_ns':time.monotonic_ns()}))
        temp.replace(error)

    def stop(*_):
        nonlocal stopping
        stopping = True
        if child and child.poll() is None:
            child.terminate()

    def pause():
        deadline = time.monotonic()+retry_delay
        refreshed = time.monotonic()
        while not stopping and time.monotonic()<deadline:
            time.sleep(.25)
            # Keep the waiting state fresh during long driver backoff.
            if time.monotonic()-refreshed >= 5:
                try:
                    last = json.loads(error.read_text())
                    publish(last['state'], last.get('message','等待下次自动探测'))
                except (OSError, ValueError, KeyError):
                    pass
                refreshed = time.monotonic()

    def terminate_child():
        if child.poll() is not None:
            return
        child.terminate()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()
            # Never start another owner while a kernel-blocked child still exists.
            child.wait()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    status.unlink(missing_ok=True)
    while not stopping:
        if blocked_after_failure:
            publish('capture_error','本路采集失败，已暂停反复重试；检查相机安装和驱动后重启服务')
            pause(); continue
        linked = boot_link_present(camera)
        if linked is not True:
            publish('waiting_camera','本次开机未检测到相机链路；请安装相机后重启教学机' if linked is False else '尚无本次开机的相机链路证据，未启动采集')
            pause(); continue
        device = Path(f'/dev/{channel}')
        try:
            actual_name = Path(f'/sys/class/video4linux/{channel}/name').read_text().strip()
        except OSError:
            actual_name = None
        if not device.exists() or actual_name is None:
            publish('waiting_camera' if reserved else 'no_frames', '设备尚未枚举，等待相机接入')
            pause(); continue
        if actual_name != pinned:
            publish('capture_error', '设备身份与配置不一致，不自动打开其他摄像头')
            pause(); continue
        if subprocess.run(['fuser',str(device)], capture_output=True).returncode == 0:
            publish('device_busy', '设备被其他程序占用；不会终止其他采集者')
            pause(); continue
        status.unlink(missing_ok=True)
        publish('waiting_camera' if reserved and not ever_received else 'no_frames', '正在等待相机有效帧')
        command = [str(BUILD/'camera_hub'),'--device',str(device),'--shm-name',f'/atp_preview_{channel}',
                   '--expected-device-name',pinned,'--frame-format','uyvy','--plugin',str(BUILD/'libcamera_metadata_consumer.so'),
                   '--preview-rtp-port',str(18600+i),'--preview-status',str(status)]
        if RECORDING:
            command += ['--ros-recording-channel',channel]
            command = ['/bin/bash','--noprofile','--norc','-c',
                       'source /opt/ros/humble/setup.bash; exec "$@"','_',*command]
        log = STATE/f'{channel}.log' 
        timed_out = False
        with log.open('w') as out:
            child = subprocess.Popen(command, stdout=out, stderr=subprocess.STDOUT, env=environment())
            started = time.monotonic()
            received_this_attempt = False
            while child.poll() is None and not stopping:
                try:
                    raw = json.loads(status.read_text())
                    fresh = raw.get('pid') == child.pid and raw.get('valid_frames',0)>0 and 0 <= (time.monotonic_ns()-raw['valid_monotonic_ns'])/1e9 < 3
                except (OSError, ValueError, KeyError, TypeError):
                    fresh = False
                if fresh:
                    ever_received = received_this_attempt = True
                    error.unlink(missing_ok=True)
                if (not received_this_attempt and time.monotonic()-started > 12) or (received_this_attempt and not fresh):
                    with (STATE/f'{channel}.restarts.jsonl').open('a') as history:
                        history.write(json.dumps({'at_monotonic_ns':time.monotonic_ns(), 'pid':child.pid,
                                                  'reason':'valid_frame_watchdog', 'last_snapshot':raw if 'raw' in locals() else {}})+'\n')
                    timed_out = True
                    terminate_child(); break
                time.sleep(.5)
            if stopping:
                terminate_child()
            code = child.wait()
        detail = log.read_text(errors='replace')[-4000:]
        state = 'device_busy' if 'already owned' in detail.lower() else 'capture_error'
        if 'encoder' in detail.lower() or 'nvv4l2h264' in detail.lower():
            state = 'encode_error'
        elif timed_out or 'No camera frames' in detail:
            state = 'no_frames'
        if reserved and not ever_received and state in ('capture_error','no_frames'):
            state = 'waiting_camera'
        if reserved and not stopping:
            blocked_after_failure = True
        consecutive_failures = 0 if received_this_attempt else consecutive_failures+1
        retry_delay = min(300, retry_seconds * 2**min(max(0,consecutive_failures-1),4))
        publish('stopped' if stopping else state, detail or '无有效图像；检查相机供电及驱动，服务会自动重试')
        if not stopping:
            pause()
    publish('stopped','教学平台已停止本通道采集')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['install','check','build','start','stop','status','logs','capture','gateway'])
    parser.add_argument('channel', nargs='?')
    args = parser.parse_args()
    if args.action == 'install':
        install()
    elif args.action == 'build':
        command=['cmake','-S',str(ROOT/'vendor/camera_hub'),'-B',str(BUILD),'-DBUILD_TESTING=ON','-DCAMERA_HUB_BUILD_PREVIEW=OFF','-DCMAKE_BUILD_TYPE=Release',f'-DCAMERA_HUB_ROS_RECORDING={"ON" if RECORDING else "OFF"}']
        if RECORDING:
            run('/bin/bash','--noprofile','--norc','-c','source /opt/ros/humble/setup.bash; exec "$@"','_',*command,env=environment())
        else:
            run(*command,env=environment())
        run('cmake','--build',str(BUILD),'-j2',env=environment())
        run('ctest','--test-dir',str(BUILD),'--output-on-failure',env=environment())
    elif args.action == 'check':
        for plugin in ('nvv4l2camerasrc','nvvidconv','nvv4l2h264enc','webrtcbin','nicesrc','nicesink') + (('nvjpegenc',) if RECORDING else ()):
            run('gst-inspect-1.0',plugin,env=environment(),stdout=subprocess.DEVNULL)
        print('Camera preview dependencies OK')
    elif args.action == 'gateway':
        env = environment()
        os.execve('/usr/bin/python3',['/usr/bin/python3',str(ROOT/'deploy/camera_preview/gateway.py'),'--key-file',str(STATE/'gateway.key'),'--status',str(STATE/'gateway.json')],env)
    elif args.action == 'capture':
        capture(args.channel)
    elif args.action == 'logs':
        for path in [STATE/'gateway.log', STATE/'service-output.log', *[STATE/f'video{i}.log' for i in range(6)]]:
            if path.is_file():
                print(f'\n{path}', flush=True)
                print('\n'.join(path.read_text(errors='replace').splitlines()[-40:]), flush=True)
        run('journalctl','--user','--no-pager','-n','80',*[arg for unit in UNITS for arg in ('-u',unit)])
    else:
        if args.action == 'start':
            install()
        run('systemctl','--user',args.action,*UNITS)

if __name__ == '__main__':
    main()
