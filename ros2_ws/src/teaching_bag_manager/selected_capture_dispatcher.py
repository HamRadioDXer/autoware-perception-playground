#!/usr/bin/env python3
"""Durable task dispatch via local ROS2 services; never transports sensor payloads."""
import argparse
import json
import os
import time
from pathlib import Path
import rclpy
from rclpy.node import Node
from teaching_interfaces.srv import CaptureCommand

class Dispatcher(Node):
    def __init__(self, root):
        super().__init__('teaching_capture_dispatcher')
        self.root=root
        self.client=self.create_client(CaptureCommand,'/teaching/capture/v2/control')
        self.pending=None
        self.next_try=0
        self.pending_since=0
        self.timer=self.create_timer(.25,self.tick)
    def tick(self):
        if self.pending and time.monotonic()-self.pending_since>5:
            future=self.pending;self.pending=None;self.client.remove_pending_request(future)
            self.next_try=time.monotonic()+.5
        if self.pending or time.monotonic()<self.next_try or not self.client.service_is_ready():return
        requests=self.root/'requests-v2'
        if not requests.exists():return
        for path in sorted(requests.glob('*.request.json')):
            job=path.name.removesuffix('.request.json')
            result=self.root/'results-v2'/f'{job}.result.json'
            action='start'
            if result.exists():
                try: status=json.loads(result.read_text()).get('status')
                except (ValueError,OSError):continue
                if status not in {'PENDING','PREPARING','RUNNING','DRAINING','VALIDATING'}:continue
                if (self.root/'cancel-v2'/f'{job}.json').exists():action='cancel'
                else:continue
            elif (self.root/'cancel-v2'/f'{job}.json').exists():
                result.parent.mkdir(parents=True,exist_ok=True)
                temp=result.with_suffix('.tmp');temp.write_text(json.dumps({'job_id':job,'status':'CANCELLED','error':'已取消等待中的采集'}));os.replace(temp,result);continue
            req=CaptureCommand.Request();req.job_id=job;req.action=action
            future=self.client.call_async(req);self.pending=future;self.pending_since=time.monotonic()
            def done(f,job=job,result=result,action=action):
                try:
                    response=f.result()
                    if not response.accepted and response.message!='DEVICE_BUSY' and action=='start':
                        result.parent.mkdir(parents=True,exist_ok=True)
                        temp=result.with_suffix('.tmp');temp.write_text(json.dumps({'job_id':job,'status':'FAILED','error':response.message}));os.replace(temp,result)
                except Exception as error:
                    self.get_logger().error(f'Capture service unavailable: {type(error).__name__}')
                finally:
                    if self.pending is f:self.pending=None
                    self.next_try=time.monotonic()+.5
            future.add_done_callback(done);return

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--job-root',required=True);args=parser.parse_args()
    rclpy.init();node=Dispatcher(Path(args.job_root))
    try:rclpy.spin(node)
    finally:node.destroy_node();rclpy.shutdown()
if __name__=='__main__':main()
