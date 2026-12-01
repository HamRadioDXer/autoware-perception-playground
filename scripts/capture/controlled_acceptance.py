#!/usr/bin/env python3
"""Isolated ROS domain acceptance. Synthetic streams are NOT camera evidence.
Run with system ROS Python, ROS_DOMAIN_ID=83, and the package overlay sourced.
"""
import argparse,array,json,os,pathlib,subprocess,threading,time,uuid
import rclpy,rosbag2_py
from rclpy.serialization import deserialize_message
from rclpy.qos import QoSProfile,ReliabilityPolicy,DurabilityPolicy
from tf2_msgs.msg import TFMessage
from geometry_msgs.msg import TransformStamped
from sensor_msgs.msg import CompressedImage
from std_msgs.msg import String
from teaching_interfaces.srv import CaptureCommand

parser=argparse.ArgumentParser();parser.add_argument('--root',type=pathlib.Path,required=True);parser.add_argument('--sample-bag',required=True);args=parser.parse_args()
if os.environ.get('ROS_DOMAIN_ID')!='83':raise SystemExit('Use isolated ROS_DOMAIN_ID=83')
root=args.root;work=root/'var/acceptance/selected-capture-controlled';work.mkdir(parents=True,exist_ok=True)
output=root/'data/experiments/capture-controlled';output.mkdir(exist_ok=True)
reader=rosbag2_py.SequentialReader();reader.open(rosbag2_py.StorageOptions(uri=args.sample_bag,storage_id='mcap'),rosbag2_py.ConverterOptions('cdr','cdr'));reader.set_filter(rosbag2_py.StorageFilter(topics=['/camera0/image_raw/compressed']))
_,data,_=reader.read_next();jpeg=deserialize_message(data,CompressedImage).data;del reader
rclpy.init();node=rclpy.create_node('selected_capture_acceptance_synthetic')
qos=QoSProfile(depth=120,reliability=ReliabilityPolicy.RELIABLE)
images=[node.create_publisher(CompressedImage,f'/camera{i}/image_raw/compressed',qos) for i in range(6)]
metrics=[node.create_publisher(String,f'/teaching/camera_recording/video{i}/frames',QoSProfile(depth=1024,reliability=ReliabilityPolicy.RELIABLE)) for i in range(6)]
static_pub=node.create_publisher(TFMessage,'/tf_static',QoSProfile(depth=1,reliability=ReliabilityPolicy.RELIABLE,durability=DurabilityPolicy.TRANSIENT_LOCAL))
transform=TransformStamped();transform.header.frame_id='map';transform.child_frame_id='test_lidar';transform.transform.rotation.w=1.;static_pub.publish(TFMessage(transforms=[transform]))
control=node.create_client(CaptureCommand,'/teaching/capture/v2/control')
state={'enabled':False,'count':1,'corrupt':False,'seq':0};stop=threading.Event()
def publish():
    next_frame=time.monotonic()
    while not stop.is_set():
        delay=next_frame-time.monotonic()
        if delay>0:stop.wait(delay)
        next_frame+=1/30
        if next_frame<time.monotonic()-.1:next_frame=time.monotonic()
        if not state['enabled']:continue
        stamp=time.time_ns();state['seq']+=1
        for i in range(state['count']):
            if not images[i].get_subscription_count():continue
            event={'stamp_ns':stamp,'sequence':state['seq'],'pts_ns':time.monotonic_ns()}
            for phase in ['source','encoded']:
                metrics[i].publish(String(data=json.dumps({**event,'phase':phase})))
            msg=CompressedImage();msg.header.stamp.sec=stamp//10**9;msg.header.stamp.nanosec=stamp%10**9;msg.header.frame_id=f'camera{i}_optical_frame';msg.format='jpeg';msg.data=jpeg[:-5] if state['corrupt'] else jpeg
            images[i].publish(msg);metrics[i].publish(String(data=json.dumps({**event,'phase':'published','bytes':len(msg.data)})))
thread=threading.Thread(target=publish);thread.start()
def launch():
    log=(work/'recorder.log').open('ab')
    return subprocess.Popen([str(root/'ros2_ws/install/teaching_bag_manager/lib/teaching_bag_manager/teaching_selected_capture_node'),'--ros-args','-p',f'job_root:={work}','-p',f'allowed_output_root:={output}','-p','status_write_delay_ms:=750'],stdout=log,stderr=log)
def command(job,action):
    if not control.wait_for_service(timeout_sec=10):raise RuntimeError('control unavailable')
    request=CaptureCommand.Request();request.job_id=job;request.action=action;future=control.call_async(request);rclpy.spin_until_future_complete(node,future,timeout_sec=10)
    if not future.done() or not future.result().accepted:raise RuntimeError('control rejected '+action)
process=launch();results=[]
try:
 for case in ['six-streams','latched-tf','no-data','corrupt-jpeg','queue-overflow','low-disk','cancel','disconnect','restart']:
    state.update(enabled=case!='no-data',count=6 if case=='six-streams' else 1,corrupt=case=='corrupt-jpeg');time.sleep(.2)
    job=uuid.uuid4().hex;sources=[dict(id=f'video{i}',name=f'SYNTHETIC {i}',group='camera',topic=f'/camera{i}/image_raw/compressed',msg_type='sensor_msgs/msg/CompressedImage',metadata_topic=f'/teaching/camera_recording/video{i}/frames',minimum_hz=29.7,target_hz=30) for i in range(state['count'])]
    if case=='latched-tf':sources.append(dict(id='tf_static',name='Static transform',group='transform',topic='/tf_static',msg_type='tf2_msgs/msg/TFMessage',minimum_hz=0,target_hz=None))
    req=dict(schema_version=2,job_id=job,duration_sec=10,storage_id='mcap',output_path=str(output/(case+'-'+job)),sources=sources)
    if case=='queue-overflow':req['queue_limit_bytes']=1
    if case=='low-disk':req['disk_reserve_bytes']=10**18
    path=work/'requests-v2'/f'{job}.request.json';path.parent.mkdir(exist_ok=True);path.write_text(json.dumps(req));command(job,'start');print('START',case,flush=True)
    started=time.monotonic();acted=False
    while time.monotonic()-started<240:
      result=work/'results-v2'/f'{job}.result.json'
      try:r=json.loads(result.read_text())
      except (FileNotFoundError,ValueError):time.sleep(.2);continue
      if r['status']=='RUNNING' and r.get('elapsed_sec',0)>2 and not acted:
        if case=='cancel':command(job,'cancel')
        if case=='disconnect':state['enabled']=False
        if case=='restart':process.kill();process.wait();process=launch()
        acted=True
      if r['status'] not in ['PENDING','PREPARING','RUNNING','DRAINING','VALIDATING']:break
      time.sleep(.2)
    else:raise RuntimeError('test timeout '+case)
    if case=='six-streams':
      assert r['status']=='COMPLETED',r
      for topic,row in r['validation']['topics'].items():
        assert row['fps']>=29.7 and row['sample_valid'] and row['timestamps_monotonic'] and row['max_gap_ms']<=100 and row['pipeline_errors']==0,(topic,row)
        assert row['messages']==row['encoded_frames']==row['published_frames']==row['source_frames']==row['received_messages'],row
    elif case=='latched-tf':
      assert r['status']=='COMPLETED' and r['validation']['topics']['/tf_static']['messages']==1 and r['validation']['topics']['/tf_static']['sample_valid'],r
      import yaml
      meta=yaml.safe_load((pathlib.Path(req['output_path'])/'metadata.yaml').read_text())
      info=next(x['topic_metadata'] for x in meta['rosbag2_bagfile_information']['topics_with_message_count'] if x['topic_metadata']['name']=='/tf_static')
      assert yaml.safe_load(info['offered_qos_profiles'])[0]['durability']==1,info
    elif case=='corrupt-jpeg':assert all(not x['sample_valid'] for x in r['validation']['topics'].values()),r
    elif case=='cancel':assert r['status']=='CANCELLED',r
    elif case=='restart':assert r['status']=='INTERRUPTED',r
    else:assert r['status']=='FAILED',r
    results.append({'case':case,'result':r});(work/'results.json').write_text(json.dumps({'synthetic':True,'domain_id':83,'status_fsync_delay_ms':750,'cases':results},indent=2));print('PASS',case,r['status'],flush=True);state['enabled']=False;time.sleep(.5)
finally:
 stop.set();thread.join();process.terminate();process.wait(timeout=30);node.destroy_node();rclpy.shutdown()
