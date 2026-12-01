#!/usr/bin/env python3
"""Administrator CLI for a relocatable native teaching installation.

No dependency on the application venv: doctor and dependency repair work even
when the application cannot start. State is evidence of commands, not a promise
that an experiment has passed.
"""
import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import secrets
import shlex
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT/'var/deployment'
BASE_APT = '''build-essential cmake ninja-build git pkg-config python3-dev python3-venv
python3-colcon-common-extensions python3-rosdep python3-pip python3-numpy python3-scipy
python3-gi gir1.2-gst-plugins-bad-1.0 gir1.2-soup-2.4 gstreamer1.0-nice libgstreamer1.0-dev libgstreamer-plugins-base1.0-dev psmisc
python3-matplotlib python3-yaml python3-pil python3-pyqt5 python3-opencv python3-psutil python3-open3d ffmpeg
libeigen3-dev libboost-all-dev libsuitesparse-dev libblas-dev liblapack-dev libopenblas-dev
libfftw3-dev libopencv-dev libpcl-dev libyaml-cpp-dev libssl-dev zlib1g-dev bubblewrap
libsqlite3-dev qtbase5-dev libqt5svg5-dev libgtest-dev libgmock-dev libgoogle-glog-dev
libpango-1.0-0 libpangoft2-1.0-0 fonts-noto-cjk fonts-dejavu-core
nginx ros-humble-ros-base ros-humble-cv-bridge ros-humble-pcl-ros
ros-humble-rosbag2-storage-mcap ros-humble-rosbag2-storage-default-plugins
ros-humble-ament-cmake-auto ros-humble-ament-cmake-python ros-humble-ros-testing
ros-humble-diagnostic-updater ros-humble-tf2-eigen ros-humble-tf2-sensor-msgs
ros-humble-image-transport ros-humble-tensorrt-cmake-module'''.split()

def write_json(path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix(path.suffix+'.tmp')
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=2));temp.replace(path)

def output(args):
    r=subprocess.run(args,capture_output=True,text=True)
    return r.stdout.strip() if r.returncode==0 else None

def env_clean():
    env={k:v for k,v in os.environ.items() if k in {
        'HOME','USER','LOGNAME','LANG','LC_ALL','TERM','SSH_AUTH_SOCK',
        'DISPLAY','XAUTHORITY','XDG_RUNTIME_DIR','DBUS_SESSION_BUS_ADDRESS',
        'http_proxy','https_proxy','no_proxy','HTTP_PROXY','HTTPS_PROXY','NO_PROXY'}}
    env.update(PATH='/usr/local/cuda/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin',
        PYTHONNOUSERSITE='1',ENABLE_AGNOCAST='0',OMP_NUM_THREADS='2',OPENBLAS_NUM_THREADS='2',PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    nodes=sorted((Path.home()/'.nvm/versions/node').glob('v22.*/bin'),reverse=True)
    if nodes:env['PATH']=str(nodes[0])+':'+env['PATH']
    if (ROOT/'var/pip-wheels').is_dir():env['PIP_FIND_LINKS']=str(ROOT/'var/pip-wheels')
    # An explicit local cache is opt-in; ordinary first installs can use PyPI.
    if os.environ.get('ATP_PIP_OFFLINE')=='1':env['PIP_NO_INDEX']='1'
    return env

def run(label, command, *, cwd=ROOT, env=None):
    STATE.mkdir(parents=True,exist_ok=True)
    lock=(STATE/(label+'.lock')).open('w')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close();raise RuntimeError(f'{label} is already running')
    started=time.monotonic()
    state={'stage':label,'command':command,'started_at':dt.datetime.now(dt.timezone.utc).isoformat(),'status':'running','pid':os.getpid(),
           'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip()}
    write_json(STATE/(label+'.json'),state)
    print(f'[{label}] {shlex.join(command)}',flush=True)
    monitor=None;telemetry=None
    try:
        if shutil.which('tegrastats'):
            telemetry=(STATE/(label+'.tegrastats.log')).open('a')
            monitor=subprocess.Popen(['tegrastats','--interval','1000'],stdout=telemetry,stderr=subprocess.STDOUT,env=env_clean())
        with (STATE/(label+'.log')).open('a') as log:
            log.write('\n=== '+state['started_at']+' '+label+' ===\n');log.flush()
            result=subprocess.run(command,cwd=cwd,env=env or env_clean(),stdout=log,stderr=subprocess.STDOUT)
        if result.returncode:raise RuntimeError(f'{label} failed ({result.returncode}); see {STATE/(label+".log")}')
    except BaseException as e:
        state.update(status='failed',error=str(e),finished_at=dt.datetime.now(dt.timezone.utc).isoformat(),elapsed_sec=round(time.monotonic()-started,3));write_json(STATE/(label+'.json'),state);raise
    finally:
        if monitor:
            monitor.terminate()
            try:monitor.wait(timeout=5)
            except subprocess.TimeoutExpired:monitor.kill();monitor.wait()
        if telemetry:telemetry.close()
        lock.close()
    state.update(status='succeeded',finished_at=dt.datetime.now(dt.timezone.utc).isoformat(),elapsed_sec=round(time.monotonic()-started,3))
    write_json(STATE/(label+'.json'),state)

def shell(label, code, **kwargs):
    run(label,['/bin/bash','--noprofile','--norc','-e','-o','pipefail','-c',code],**kwargs)

def doctor():
    l4t=Path('/etc/nv_tegra_release')
    result={'architecture':platform.machine(),'python':platform.python_version(),
        'os':Path('/etc/os-release').read_text(),'l4t':l4t.read_text() if l4t.exists() else None,
        'disk_free_bytes':shutil.disk_usage(ROOT).free,'meminfo':Path('/proc/meminfo').read_text(),
        'ros_humble':Path('/opt/ros/humble/setup.bash').is_file(),
        'cuda':output(['/usr/local/cuda/bin/nvcc','--version']) if Path('/usr/local/cuda/bin/nvcc').exists() else None,
        'tensorrt':output(['dpkg-query','-W','-f=${Version}','libnvinfer10']),
        'gpu':output(['nvidia-smi','--query-gpu=name,driver_version','--format=csv,noheader']) if shutil.which('nvidia-smi') else None,
        'sudo_noninteractive':subprocess.run(['sudo','-n','true'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0}
    result['profile_supported']=result['architecture']=='aarch64' and bool(result['l4t'] and 'REVISION: 4.4' in result['l4t']) and result['ros_humble'] and bool(result['tensorrt'] and result['tensorrt'].startswith('10.3.'))
    write_json(STATE/'doctor.json',result)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return result

def deps(args):
    packages=set(BASE_APT)
    # rosdep checks the bundled source closure, including implicit ROS packages.
    paths=[ROOT/p for p in ['vendor_ros_ws/src','ros2_ws/src','perception_ws/src','fusion_ws/src','vendor/kalibr','vendor/fast_calib'] if (ROOT/p).exists()]
    ros_command=['rosdep','install','--simulate','--ignore-src','--rosdistro','humble','-r',
                 '--dependency-types','build','--dependency-types','buildtool',
                 '--dependency-types','build_export','--dependency-types','buildtool_export',
                 '--dependency-types','exec','--from-paths',*map(str,paths)]
    r=subprocess.run(ros_command,capture_output=True,text=True,env=env_clean())
    (STATE).mkdir(parents=True,exist_ok=True)
    (STATE/'rosdep-plan.log').write_text(r.stdout+'\n'+r.stderr)
    for line in r.stdout.splitlines():
        words=shlex.split(line.strip().lstrip('#').strip())
        if 'apt-get' in words and 'install' in words:
            packages.update(w for w in words[words.index('install')+1:] if not w.startswith('-'))
    installed={}
    for p in sorted(packages):
        installed[p]=output(['dpkg-query','-W','-f=${db:Status-Status}',p])=='installed'
    missing=[p for p in sorted(packages) if not installed[p]]
    script=STATE/'install-system-deps.sh'
    script.write_text('#!/usr/bin/env bash\nset -euo pipefail\n'+
        '# Review the simulated changes; existing JetPack and drivers must remain intact.\n'+
        ('sudo apt-get update\nsudo apt-get install --no-upgrade --no-remove '+shlex.join(missing)+'\n' if missing else 'echo "System dependencies already installed"\n'))
    script.chmod(0o755)
    simulation=subprocess.run(['apt-get','-s','install','--no-upgrade','--no-remove',*missing],capture_output=True,text=True) if missing else None
    if simulation:(STATE/'apt-plan.log').write_text(simulation.stdout+simulation.stderr)
    report={'missing':missing,'rosdep_returncode':r.returncode,'script':str(script),
            'apt_simulation_ok':not simulation or simulation.returncode==0}
    write_json(STATE/'dependencies.json',report);print(json.dumps(report,indent=2))
    if args.install:
        if not report['apt_simulation_ok']:raise RuntimeError('Dependency plan has conflicts; inspect apt-plan.log before installation')
        subprocess.run(['bash',str(script)],check=True)

def initialize(args):
    for p in ['data','var','models','vendor_ros_ws/src','var/runtime','var/wheels']:(ROOT/p).mkdir(parents=True,exist_ok=True)
    file=ROOT/'.env'
    if file.exists():print('Existing configuration preserved');return
    values={'ATP_BUNDLE_ROOT':str(ROOT),'APP_ENVIRONMENT':'production',
        'APP_JWT_SECRET':secrets.token_urlsafe(48),'APP_DATABASE_URL':'sqlite:///'+str(ROOT/'data/platform.db'),
        'APP_DATA_ROOT':str(ROOT/'data'),'APP_CONFIG_ROOT':str(ROOT/'configs'),
        'APP_AGENT_SNAPSHOT_PATH':str(ROOT/'var/sensors/status.json'),
        'APP_BAG_JOB_ROOT':str(ROOT/'var/bag-jobs'),'APP_PREVIEW_ROOT':str(ROOT/'var/previews'),
        'APP_PERCEPTION_AUTOWARE_ROOT':str(ROOT/'vendor_ros_ws'),
        'APP_PERCEPTION_MODEL_ROOT':str(ROOT/'models/centerpoint'),
        'APP_KALIBR_WORKSPACE':str(ROOT/'vendor/kalibr'),'APP_FAST_CALIB_WORKSPACE':str(ROOT/'vendor/fast_calib'),
        'APP_VISION_PYTHON':str(ROOT/'.venv-vision/bin/python'),'APP_VISION_MODEL_ROOT':str(ROOT/'models/yolo'),
        'APP_VISION_UFLD_ROOT':str(ROOT/'vendor/ufld'),'APP_BACKEND_PYTHON':str(ROOT/'.venv/bin/python'),
        'APP_CORS_ORIGINS':'http://'+args.host+':8080','ATP_RUNTIME_DIR':str(ROOT/'var/runtime'),
        'ATP_START_FRONTEND':'false','ATP_START_IO_BRIDGE':'false','APP_WORKBENCH_LAUNCH_ENABLED':'true',
        'APP_DEMO_BOOTSTRAP':'true' if args.demo else 'false',
        'APP_BOOTSTRAP_ADMIN_USERNAME':'admin','APP_BOOTSTRAP_ADMIN_PASSWORD':secrets.token_urlsafe(18)}
    fd=os.open(file,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    with os.fdopen(fd,'w') as f:f.write('\n'.join(k+'='+shlex.quote(v) for k,v in values.items())+'\n')
    print('Configuration created. Initial admin password is stored in the owner-only .env file.')

def ros_build(name,path,args,underlays):
    # An unexpected power loss can leave zero-byte generated ROS headers with
    # fresh timestamps. Rebuilding only the interrupted package regenerates
    # them; never remove source or the vehicle's existing workspaces.
    workspace=ROOT/path
    recovered=[];empty_objects=[]
    for package in (workspace/'build').glob('*'):
        # GNU ld accepts a zero-byte object as an empty linker script. After
        # power loss this can produce a shared library with unresolved symbols
        # even though the resumed build reports success.
        damaged={p for p in package.rglob('*.o') if p.is_file() and p.stat().st_size==0}
        damaged.update(p.with_suffix('') for p in package.rglob('*.o.d') if p.is_file() and p.stat().st_size==0)
        for obj in damaged:
            empty_objects.append(str(obj.relative_to(workspace)))
            obj.unlink(missing_ok=True)
            obj.with_suffix(obj.suffix+'.d').unlink(missing_ok=True)
        broken=any(f.is_file() and f.stat().st_size==0
                   for generated in package.glob('rosidl_*') if generated.is_dir()
                   for f in generated.rglob('*') if f.suffix in {'.h','.hpp','.c','.cpp'})
        if broken:
            recovered.append(package.name)
            shutil.rmtree(package)
            installed=workspace/'install'/package.name
            if installed.is_dir():shutil.rmtree(installed)
    if recovered or empty_objects:
        write_json(STATE/(name+'-recovered-generated-files.json'),
                   {'regenerated_packages':recovered,'removed_empty_objects':sorted(empty_objects)})
    setups=['/opt/ros/humble/setup.bash',*[str(ROOT/p/'install/setup.bash') for p in underlays]]
    for p in setups:
        if not Path(p).is_file():raise RuntimeError(f'Missing prerequisite: {p}')
    code='\n'.join('source '+shlex.quote(p) for p in setups)
    code+='\nexport MAKEFLAGS='+shlex.quote(f'-j{args.jobs}')+'\n'
    code+='colcon build --executor sequential --cmake-args -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF -DCMAKE_CUDA_ARCHITECTURES=87 -DCMAKE_FIND_USE_PACKAGE_REGISTRY=OFF -DCMAKE_FIND_USE_SYSTEM_PACKAGE_REGISTRY=OFF'
    if name=='kalibr':
        code+='\nsource install/setup.bash\nexport PYTHONPATH='+shlex.quote(str(ROOT/'var/native-python'))+':"${PYTHONPATH:-}"\n'
        code+='/usr/bin/python3 -c "import numpy_eigen, sm, aslam_cv, aslam_backend, aslam_cv_backend, kalibr_errorterms, kalibr_camera_calibration; print(\'Kalibr native and solver Python modules loaded\')"'
    shell(name,code,cwd=ROOT/path)

def build(args):
    if shutil.disk_usage(ROOT).free<8*1024**3:raise RuntimeError('At least 8 GiB free space required before building')
    available=int(next(line.split()[1] for line in Path('/proc/meminfo').read_text().splitlines() if line.startswith('MemAvailable:')))*1024
    if available<3*1024**3:raise RuntimeError('At least 3 GiB available memory required; close other workloads before building')
    stages=['backend','frontend','vendor','ros','perception','fusion','kalibr','fast-calib','ufld','vision','camera-preview'] if args.component=='all' else [args.component]
    for stage in stages:
        if stage=='backend':
            run('backend-venv',['/usr/bin/python3','-m','venv',str(ROOT/'.venv')])
            lock=ROOT/'deploy/bundle/backend.constraints.txt'
            run('backend-deps',[str(ROOT/'.venv/bin/pip'),'install',*(['-c',str(lock)] if lock.exists() else []),'-e',str(ROOT/'backend')+'[pdf,dev]'])
        elif stage=='frontend':
            run('frontend-deps',['npm','ci'],cwd=ROOT/'frontend');run('frontend-build',['npm','run','build'],cwd=ROOT/'frontend')
        elif stage in {'vendor','ros','perception','fusion','kalibr','fast-calib'}:
            if stage=='kalibr':
                run('kalibr-python-deps',[str(ROOT/'.venv/bin/pip'),'install','--target',str(ROOT/'var/native-python'),'--no-deps','-r',str(ROOT/'deploy/bundle/kalibr.requirements.txt')])
            paths={'vendor':'vendor_ros_ws','ros':'ros2_ws','perception':'perception_ws','fusion':'fusion_ws','kalibr':'vendor/kalibr','fast-calib':'vendor/fast_calib'}
            overlays=[] if stage in {'vendor','kalibr','ros'} else ['vendor_ros_ws']
            if stage=='fusion':overlays+=['perception_ws']
            ros_build(stage,paths[stage],args,overlays)
        elif stage=='ufld':
            run('ufld-configure',['cmake','-S',str(ROOT/'vendor/ufld'),'-B',str(ROOT/'vendor/ufld/native_build'),'-DCMAKE_BUILD_TYPE=Release','-DCMAKE_CUDA_ARCHITECTURES=87','-DBUILD_TESTING=ON'])
            run('ufld-build',['cmake','--build',str(ROOT/'vendor/ufld/native_build'),'-j',str(args.jobs)])
        elif stage=='camera-preview':
            run('camera-preview-build',['/usr/bin/python3',str(ROOT/'deploy/camera_preview/control.py'),'build'])
        elif stage=='vision':
            shell('vision-build','bash '+shlex.quote(str(ROOT/'deploy/bundle/build_vision.sh'))+' --'+args.vision_install)
        elif stage=='meteor':
            run('meteor-build',['bash',str(ROOT/'scripts/build_meteor_native.sh')],env={**env_clean(),'METEOR_BUILD_JOBS':str(args.jobs)})
        else:raise ValueError(stage)

def load_env():
    if not (ROOT/'.env').exists():raise RuntimeError('Run ./manage.sh init first')
    return 'set -a\nsource '+shlex.quote(str(ROOT/'.env'))+'\nset +a\n'

def native_prelude():
    prelude=load_env()+'source /opt/ros/humble/setup.bash\n'
    for part in ['vendor_ros_ws','perception_ws','fusion_ws','ros2_ws','vendor/kalibr','vendor/fast_calib']:
        setup=ROOT/part/'install/setup.bash'
        if setup.exists():prelude+='source '+shlex.quote(str(setup))+'\n'
    python_paths=[ROOT/'.venv/lib/python3.10/site-packages',ROOT/'var/native-python',ROOT/'backend',Path('/usr/lib/python3/dist-packages'),ROOT/'vendor/kalibr/aslam_offline_calibration/kalibr/python']
    return prelude+'export PYTHONPATH='+shlex.quote(':'.join(map(str,python_paths)))+':"${PYTHONPATH:-}"\n'

def references(args):
    prelude=native_prelude()
    python=shlex.quote(str(ROOT/'.venv/bin/python'))
    for code in args.experiments:
        release=ROOT/('data/perception/exp03/release.json' if code=='EXP03' else
                      'data/perception/preset/release.json' if code=='EXP06' else 'data/perception/fusion/preset/release.json')
        if release.exists():raise RuntimeError(f'{code} already has a release; preserve it and use a new deployment for new references')
        if code=='EXP03':shell('reference-exp03',prelude+python+' -m app.pointcloud_release')
        elif code=='EXP06':
            shell('reference-exp06',prelude+python+' scripts/perception/benchmark_course.py')
            shell('reference-exp06-repeat',prelude+python+' scripts/perception/benchmark_course.py --repeat')
        else:shell('reference-exp08',prelude+python+' scripts/run_exp08_reference.py --publish')

def engines(args):
    model=ROOT/'vendor/ufld/models/culane_res18.onnx'
    engine=model.with_name('culane_res18_fp16_optimized.engine')
    free=shutil.disk_usage(ROOT).free
    if free<4*1024**3:raise RuntimeError('At least 4 GiB free disk required for engine generation')
    available=int(next(line.split()[1] for line in Path('/proc/meminfo').read_text().splitlines() if line.startswith('MemAvailable:')))*1024
    if available<8*1024**3:raise RuntimeError('At least 8 GiB available memory required for engine generation')
    temporary=engine.with_suffix('.engine.partial')
    resource=Path('/tmp')/f'autonomous-teaching-exp06-native-{os.getuid()}.lock'
    with resource.open('a+') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError('Another teaching GPU task is running; retry engine generation after it finishes')
        temporary.unlink(missing_ok=True)
        run('ufld-engine',['/usr/bin/python3',str(ROOT/'deploy/bundle/guarded_process.py'),
            '--metrics',str(STATE/'ufld-engine-guard.jsonl'),'--',
            str(ROOT/'vendor/ufld/native_build/ufldv2_build_engine'),
            '--onnx',str(model),'--engine',str(temporary),'--fp16','--workspace-mib','512',
            '--builder-optimization-level',str(args.optimization_level),
            '--max-threads','2','--max-aux-streams','0'])
        if not temporary.exists() or temporary.stat().st_size<1024:raise RuntimeError('Builder did not produce a valid engine file')
        temporary.replace(engine)
    from assets import sha
    write_json(STATE/'ufld-engine-material.json',{'model_sha256':sha(model),'engine_sha256':sha(engine),
        'architecture':platform.machine(),'optimization_level':args.optimization_level,
        'workspace_mib':512,'max_threads':2,'max_aux_streams':0,
        'tensorrt':output(['dpkg-query','-W','-f=${Version}','libnvinfer10'])})

def start():
    if not (ROOT/'frontend/dist/index.html').exists():raise RuntimeError('Build frontend first')
    shell('migrate',load_env()+shlex.quote(str(ROOT/'.venv/bin/alembic'))+' upgrade head',cwd=ROOT/'backend')
    shell('services-start',load_env()+'bash '+shlex.quote(str(ROOT/'scripts/start_platform.sh')))
    nginx=shutil.which('nginx') or '/usr/sbin/nginx'
    prefix=ROOT/'var/nginx';prefix.mkdir(parents=True,exist_ok=True)
    template=(ROOT/'deploy/nginx/teaching-platform.conf').read_text()
    template=template.replace('listen 80;', 'listen 8080;').replace('/opt/autonomous_teaching_platform/frontend/dist',str(ROOT/'frontend/dist'))
    conf='worker_processes 1;\npid '+str(prefix/'nginx.pid')+';\nerror_log '+str(prefix/'error.log')+';\nevents { worker_connections 512; }\nhttp {\ninclude /etc/nginx/mime.types;\naccess_log '+str(prefix/'access.log')+';\nclient_body_temp_path '+str(prefix/'body')+';\nproxy_temp_path '+str(prefix/'proxy')+';\n'+template+'\n}\n'
    (prefix/'nginx.conf').write_text(conf)
    run('nginx-check',[nginx,'-t','-p',str(prefix),'-c',str(prefix/'nginx.conf')])
    pidfile=prefix/'nginx.pid'
    pid=pidfile.read_text().strip() if pidfile.exists() else ''
    process=Path('/proc')/pid/'cmdline' if pid.isdigit() else None
    running=bool(process and process.exists() and str(prefix).encode() in process.read_bytes())
    if running:run('nginx-reload',[nginx,'-p',str(prefix),'-c',str(prefix/'nginx.conf'),'-s','reload'])
    else:
        pidfile.unlink(missing_ok=True)
        run('nginx-start',[nginx,'-p',str(prefix),'-c',str(prefix/'nginx.conf')])
    print('Web entry: http://<Orin address>:8080')

def verify(args):
    prelude=native_prelude()
    prelude+='export RUN_EXP02_ROS=1 RUN_SENSOR_CONFIG_ROS2=1\n'
    shell('backend-tests',prelude+shlex.quote(str(ROOT/'.venv/bin/python'))+' -m pytest backend/tests -q -o addopts= --disable-warnings -rs')
    run('frontend-tests',['npm','test','--','--reporter=dot'],cwd=ROOT/'frontend')
    run('frontend-types',['npm','run','typecheck'],cwd=ROOT/'frontend')
    if args.native:
        shell('native-acceptance',prelude+shlex.quote(str(ROOT/'.venv/bin/python'))+' scripts/accept_exp08_native.py')
        shell('independence',prelude+'/usr/bin/python3 deploy/bundle/independence.py')

def accept_perception(args):
    output=args.output_root.resolve()
    for experiment in args.experiments:
        command=[str(ROOT/'.venv/bin/python'),str(ROOT/'deploy/bundle/accept_perception.py'),
                 experiment,'--output',str(output/experiment.lower())]
        shell('accept-'+experiment.lower()+'-http',native_prelude()+shlex.join(command))

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('doctor')
    q=sub.add_parser('deps');q.add_argument('--install',action='store_true')
    q=sub.add_parser('init');q.add_argument('--host',default='192.168.3.196');q.add_argument('--demo',action='store_true')
    q=sub.add_parser('build');q.add_argument('--component',choices=['all','backend','frontend','vendor','ros','perception','fusion','kalibr','fast-calib','ufld','vision','camera-preview','meteor'],default='all');q.add_argument('--jobs',type=int,default=2)
    q.add_argument('--vision-install',choices=['prebuilt','source'],default='prebuilt')
    sub.add_parser('start');sub.add_parser('stop');sub.add_parser('status')
    q=sub.add_parser('logs');q.add_argument('stage',nargs='?',default='services-start')
    q=sub.add_parser('camera-preview');q.add_argument('action',choices=['check','build','install','start','stop','status','logs'])
    q=sub.add_parser('verify');q.add_argument('--native',action='store_true')
    q=sub.add_parser('accept-perception',help='Real EXP06/08 HTTP lifecycle with isolated QA databases')
    q.add_argument('experiments',nargs='+',choices=['EXP06','EXP08'])
    q.add_argument('--output-root',type=Path,default=ROOT/'var/acceptance'/dt.datetime.now().strftime('perception-%Y%m%d-%H%M%S'))
    q=sub.add_parser('engines');q.add_argument('--optimization-level',type=int,choices=range(6),default=0)
    q=sub.add_parser('references');q.add_argument('experiments',nargs='+',choices=['EXP03','EXP06','EXP08'])
    q=sub.add_parser('install-assets');q.add_argument('archives',nargs='+',type=Path)
    q=sub.add_parser('meteor',help='EXP10 independent material installation and sandbox checks')
    q.add_argument('action',choices=['install-materials','probe-sandbox','verify-source','status'])
    q.add_argument('--source-root',type=Path,default=Path('/home/jetson/meteor'))
    q.add_argument('--inspect-result',type=Path)
    args=p.parse_args()
    if args.command=='doctor':doctor()
    elif args.command=='camera-preview':run('camera-preview-'+args.action,['/usr/bin/python3',str(ROOT/'deploy/camera_preview/control.py'),args.action])
    elif args.command=='deps':deps(args)
    elif args.command=='init':initialize(args)
    elif args.command=='build':
        if not 1<=args.jobs<=8:p.error('jobs must be 1–8')
        build(args)
    elif args.command=='start':start()
    elif args.command=='stop':
        shell('services-stop',load_env()+'bash '+shlex.quote(str(ROOT/'scripts/stop_platform.sh')))
        conf=ROOT/'var/nginx/nginx.conf'
        if conf.exists():run('nginx-stop',[shutil.which('nginx') or '/usr/sbin/nginx','-p',str(conf.parent),'-c',str(conf),'-s','quit'])
    elif args.command=='status':
        for path in sorted(STATE.glob('*.json')):
            try:
                value=json.loads(path.read_text())
                if not isinstance(value,dict):raise ValueError('Expected an object')
            except (OSError,ValueError) as error:
                # Power loss may leave an empty state file. Preserve it for
                # diagnosis and continue showing the other stages.
                print(path.stem,'unknown: unreadable state; inspect',path,'('+str(error)+')')
                continue
            changed_boot=value.get('boot_id') and value['boot_id']!=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
            if value.get('status')=='running' and (changed_boot or not value.get('pid') or not Path('/proc/'+str(value['pid'])).exists()):
                value.update(status='interrupted',error='Stage process is no longer present; resume the component build')
                write_json(path,value)
            print(path.stem,value.get('status','inspection'))
    elif args.command=='logs':
        path=STATE/(args.stage+'.log')
        if not path.resolve().is_relative_to(STATE.resolve()):p.error('Invalid stage')
        print(path.read_text()[-15000:])
    elif args.command=='verify':verify(args)
    elif args.command=='accept-perception':accept_perception(args)
    elif args.command=='engines':engines(args)
    elif args.command=='references':references(args)
    elif args.command=='meteor':
        if args.action=='install-materials':
            command=['/usr/bin/python3',str(ROOT/'scripts/install_meteor_materials.py'),'--source-root',str(args.source_root)]
            if args.inspect_result:command+=['--inspect-result',str(args.inspect_result)]
            run('meteor-install-materials',command)
        elif args.action=='probe-sandbox':
            run('meteor-probe-sandbox',['/usr/bin/python3',str(ROOT/'scripts/probe_meteor_sandbox.py')])
        elif args.action=='verify-source':
            run('meteor-verify-source',['/usr/bin/python3',str(ROOT/'scripts/verify_meteor_source.py')])
        else:
            for relative in ('models/meteor/course/model_manifest.json','data/meteor/course/course_manifest.json','var/meteor/sandbox-ready.json'):
                path=ROOT/relative
                print(relative, 'installed' if path.is_file() else 'missing')
            print('Native tasks run through the shared perception worker; no separate METEOR service is started.')
    elif args.command=='install-assets':
        for archive in args.archives:
            run('install-'+archive.name.replace('.tar.gz',''),['/usr/bin/python3',str(ROOT/'deploy/bundle/assets.py'),'install',str(archive.resolve()),'--root',str(ROOT)])

if __name__=='__main__':
    try:main()
    except (RuntimeError,subprocess.CalledProcessError,FileNotFoundError) as e:
        print(str(e),file=sys.stderr);sys.exit(1)
