#!/usr/bin/python3
"""Loopback-only RTP -> WebRTC forwarding. No decode, encode or camera access.
Requires system Python GI, GStreamer 1.20, Soup 2.4, libnice. Never accepts
browser JWTs: the authenticated platform proxy allocates every media peer.
"""
import argparse
import hmac
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import sys
import time
import uuid
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from deploy.camera_preview.runtime_state import live_status_path

import gi
gi.require_version('Gst', '1.0')
gi.require_version('GstWebRTC', '1.0')
gi.require_version('GstSdp', '1.0')
gi.require_version('Soup', '2.4')
from gi.repository import Gst, GstWebRTC, GstSdp, GLib, Soup

Gst.init(None)
LOG = logging.getLogger('atp-camera-media')
CHANNEL_IDS = [c['id'] for c in json.loads((Path(__file__).with_name('cameras.json')).read_text())['channels']]
assert CHANNEL_IDS == [f'video{i}' for i in range(6)]


class Camera:
    def __init__(self, index):
        self.pipeline = Gst.parse_launch(
            f'udpsrc address=127.0.0.1 port={18600+index} buffer-size=1048576 '
            'caps="application/x-rtp,media=video,encoding-name=H264,payload=96,clock-rate=90000" '
            '! rtpjitterbuffer latency=30 drop-on-latency=true ! rtph264depay '
            '! h264parse ! video/x-h264,stream-format=byte-stream,alignment=au '
            '! tee name=encoded allow-not-linked=true encoded. ! queue max-size-buffers=2 '
            'max-size-time=0 max-size-bytes=0 leaky=downstream ! fakesink sync=false async=false')
        self.tee = self.pipeline.get_by_name('encoded')
        self.pipeline.get_bus().add_signal_watch()
        self.pipeline.get_bus().connect('message::error', self.error)
        self.pipeline.set_state(Gst.State.PLAYING)
        self.peers = set()

    def error(self, bus, message):
        error, debug = message.parse_error()
        LOG.error('RTP pipeline: %s', error.message)
        for peer in list(self.peers):
            peer.fail('RTP_ERROR', '媒体接收失败')


class Peer:
    def __init__(self, server, ws):
        self.server, self.ws = server, ws
        self.camera = self.bin = self.rtc = self.pad = None
        self.ice_agent = self.nice_agent = None
        self.signal_handlers = []
        self.closed = False
        self.offering = False
        self.need_keyframe = True
        self.answered = False
        self.ice = []
        self.created = self.last_seen = time.monotonic()
        self.signal_handlers.append((ws, ws.connect('message', self.message)))
        self.signal_handlers.append((ws, ws.connect('closed', lambda *_: self.close())))

    def send(self, data):
        if not self.closed and self.ws.get_state() == Soup.WebsocketState.OPEN:
            self.ws.send_text(json.dumps(data))
        return False

    def fail(self, code, message):
        if self.closed:
            return False
        self.send({'type': 'error', 'code': code, 'message': message})
        self.ws.close(1011, code)
        self.close()

    def message(self, ws, kind, raw):
        try:
            data = json.loads(bytes(raw.get_data()))
            if not isinstance(data, dict):
                raise ValueError('object required')
            self.last_seen = time.monotonic()
            if self.camera is None:
                if data.get('type') != 'open' or not hmac.compare_digest(str(data.get('key', '')), self.server.key):
                    return self.fail('UNAUTHORIZED', '内部连接鉴权失败')
                index = data.get('camera')
                if type(index) is not int or index not in range(len(self.server.cameras)):
                    raise ValueError('camera')
                uuid.UUID(data.get('peer_id', ''))
                camera = self.server.cameras[index]
                if len(camera.peers) >= self.server.viewer_limit:
                    return self.fail('VIEWER_LIMIT', f'本路观看人数已达 {self.server.viewer_limit} 人，请稍后重试')
                self.start(camera)
            elif data.get('type') == 'answer':
                if self.answered:
                    raise ValueError('duplicate answer')
                res, sdp = GstSdp.SDPMessage.new()
                if GstSdp.sdp_message_parse_buffer(data['sdp'].encode(), sdp) != GstSdp.SDPResult.OK:
                    raise ValueError('invalid SDP')
                desc = GstWebRTC.WebRTCSessionDescription.new(GstWebRTC.WebRTCSDPType.ANSWER, sdp)
                promise = Gst.Promise.new_with_change_func(self.remote_set, None, None)
                self.rtc.emit('set-remote-description', desc, promise)
            elif data.get('type') == 'ice':
                candidate, line = data['candidate'], data['sdpMLineIndex']
                if not isinstance(candidate, str) or len(candidate) > 4096 or type(line) is not int or line not in range(8):
                    raise ValueError('invalid ICE')
                if self.answered:
                    self.rtc.emit('add-ice-candidate', line, candidate)
                else:
                    self.ice.append((line, candidate))
                    if len(self.ice) > 64:
                        raise ValueError('too many ICE candidates')
            elif data.get('type') == 'ping':
                self.send({'type': 'heartbeat'})
            else:
                raise ValueError('unknown message')
        except Exception as exc:
            LOG.warning('Peer protocol error: %s', type(exc).__name__)
            self.fail('PROTOCOL_ERROR', '视频连接协议错误，请重新连接')

    def remote_set(self, promise, *_):
        GLib.idle_add(self.remote_ready)

    def remote_ready(self):
        if self.closed:
            return False
        self.answered = True
        for line, candidate in self.ice:
            self.rtc.emit('add-ice-candidate', line, candidate)
        self.ice.clear()
        return False

    def start(self, camera):
        self.camera = camera
        camera.peers.add(self)
        # Bounded encoded queue; after any overrun discard deltas until an IDR.
        # SPS/PPS are inserted at every IDR by the single upstream encoder.
        self.bin = Gst.parse_bin_from_description(
            'queue name=bounded max-size-buffers=15 max-size-bytes=0 max-size-time=500000000 leaky=downstream '
            '! rtph264pay name=pay pt=96 config-interval=-1 aggregate-mode=zero-latency mtu=1200 '
            '! application/x-rtp,media=video,encoding-name=H264,payload=96,clock-rate=90000 '
            '! webrtcbin name=rtc bundle-policy=max-bundle', True)
        self.rtc = self.bin.get_by_name('rtc')
        # Teaching LAN only: no router port mappings or TCP ICE fallback.
        # Keep GI wrappers alive for the lifetime of the WebRTC element.
        self.ice_agent = self.rtc.get_property('ice-agent')
        # GStreamer 1.20 exposes this GstObject with a floating reference;
        # PyGObject sinks it into the wrapper. Preserve the element's reference
        # as well, otherwise closing the wrapper can leave webrtcbin dangling.
        if self.ice_agent.__grefcount__ == 1:
            self.ice_agent._ref()
        self.nice_agent = self.ice_agent.get_property('agent')
        self.nice_agent.set_property('upnp', False)
        self.ice_agent.set_property('ice-tcp', False)
        queue = self.bin.get_by_name('bounded')
        self.signal_handlers.append((queue, queue.connect('overrun', lambda *_: setattr(self, 'need_keyframe', True))))
        queue.get_static_pad('src').add_probe(Gst.PadProbeType.BUFFER, self.keyframe_gate)
        for name, callback in [('on-negotiation-needed', self.negotiate), ('on-ice-candidate', self.candidate), ('notify::connection-state', self.connection_state)]:
            self.signal_handlers.append((self.rtc, self.rtc.connect(name, callback)))
        camera.pipeline.add(self.bin)
        self.pad = camera.tee.get_request_pad('src_%u')
        if self.pad.link(self.bin.get_static_pad('sink')) != Gst.PadLinkReturn.OK:
            raise RuntimeError('RTP link failed')
        self.bin.sync_state_with_parent()

    def keyframe_gate(self, pad, info):
        buffer = info.get_buffer()
        if self.need_keyframe:
            if buffer.has_flags(Gst.BufferFlags.DELTA_UNIT):
                return Gst.PadProbeReturn.DROP
            self.need_keyframe = False
        return Gst.PadProbeReturn.OK

    def candidate(self, rtc, line, candidate):
        GLib.idle_add(self.send, {'type': 'ice', 'sdpMLineIndex': line, 'candidate': candidate})

    def connection_state(self, rtc, _):
        state = rtc.get_property('connection-state').value_nick
        GLib.idle_add(self.send, {'type': 'connection', 'state': state})
        if state == 'failed':
            GLib.idle_add(self.fail, 'ICE_FAILED', '媒体 UDP 连接失败，请检查教学局域网防火墙')

    def negotiate(self, rtc):
        if self.offering or self.closed:
            return
        self.offering = True
        transceiver = rtc.emit('get-transceiver', 0)
        if transceiver:
            transceiver.set_property('direction', GstWebRTC.WebRTCRTPTransceiverDirection.SENDONLY)
            # GStreamer 1.20 defaults this off. RTX repairs LAN packet loss
            # without waiting for the periodic IDR or adding an encoder.
            transceiver.set_property('do-nack', True)
        rtc.emit('create-offer', None, Gst.Promise.new_with_change_func(self.offer_created, None, None))

    def offer_created(self, promise, *_):
        try:
            reply = promise.get_reply()
            offer = reply.get_value('offer')
            text = offer.sdp.as_text()
            GLib.idle_add(self.publish_offer, text)
        except Exception:
            GLib.idle_add(self.fail, 'SDP_FAILED', '无法创建视频连接')

    def publish_offer(self, text):
        if self.closed:
            return False
        _, sdp = GstSdp.SDPMessage.new()
        GstSdp.sdp_message_parse_buffer(text.encode(), sdp)
        offer = GstWebRTC.WebRTCSessionDescription.new(GstWebRTC.WebRTCSDPType.OFFER, sdp)
        promise = Gst.Promise.new()
        self.rtc.emit('set-local-description', offer, promise)
        promise.interrupt()
        self.send({'type': 'offer', 'sdp': text})
        return False

    def close(self):
        if self.closed:
            return
        self.closed = True
        for obj, handler in self.signal_handlers:
            obj.disconnect(handler)
        self.signal_handlers.clear()
        self.server.peers.discard(self)
        if self.camera:
            self.camera.peers.discard(self)
        if self.pad:
            self.pad.unlink(self.bin.get_static_pad('sink'))
            self.camera.tee.release_request_pad(self.pad)
        self.nice_agent = self.ice_agent = None
        if self.bin:
            self.bin.set_state(Gst.State.NULL)
            self.camera.pipeline.remove(self.bin)
        self.ice.clear()
        self.bin = self.rtc = self.pad = self.camera = None
        self.ws = None


class Gateway:
    def __init__(self, key, status, port):
        self.key, self.status = key, Path(status)
        self.live_status = live_status_path(self.status.parent, self.status.name)
        self.viewer_limit=6
        self.identity = {"pid": os.getpid(), "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(), "start_ticks": Path("/proc/self/stat").read_text().rsplit(")",1)[1].split()[19]}
        self.peers = set()
        self.cameras = [Camera(i) for i in range(len(CHANNEL_IDS))]
        self.capture_identities = [None for _ in CHANNEL_IDS]
        self.http = Soup.Server()
        self.http.add_websocket_handler('/media', None, None, self.connected, None)
        self.http.listen_local(port, Soup.ServerListenOptions.IPV4_ONLY)
        GLib.timeout_add_seconds(1, self.tick)

    def connected(self, server, ws, path, client, *_):
        if len(self.peers) >= len(self.cameras) * 6 + 8:
            ws.close(1013, 'capacity')
            return
        ws.set_max_incoming_payload_size(65536)
        self.peers.add(Peer(self, ws))

    def tick(self):
        now = time.monotonic()
        # Operator-only stress override, read from the owned runtime directory.
        # Production default remains six; no browser/API can set this value.
        try:
            override=json.loads((self.status.parent/'viewer-limit-test.json').read_text())
            self.viewer_limit=7 if override.get('expires_at',0)>time.time() else 6
        except (OSError,ValueError,TypeError):self.viewer_limit=6
        # A restarted sender has a new RTP clock/sequence. Reset only its relay;
        # an old jitterbuffer can otherwise retain the prior stream indefinitely.
        for index, channel in enumerate(CHANNEL_IDS):
            try:
                data=json.loads((self.status.parent/f'{channel}.json').read_text())
                identity=(data['boot_id'],data['pid'],data['start_ticks'])
            except (OSError,ValueError,KeyError):
                continue
            previous=self.capture_identities[index]
            self.capture_identities[index]=identity
            if previous is not None and previous!=identity:
                old=self.cameras[index]
                for peer in list(old.peers):peer.fail('SOURCE_RESTART','相机采集已重启，正在重新连接')
                old.pipeline.get_bus().remove_signal_watch()
                old.pipeline.set_state(Gst.State.NULL)
                self.cameras[index]=Camera(index)
        for peer in list(self.peers):
            if now-peer.last_seen > (20 if peer.camera else 5):
                peer.fail('TIMEOUT', '观看连接已超时')
        data = {**self.identity, 'updated_monotonic_ns': time.monotonic_ns(), 'viewers': [len(c.peers) for c in self.cameras]}
        temp = self.live_status.with_suffix('.tmp')
        temp.write_text(json.dumps(data))
        temp.replace(self.live_status)
        return True


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--key-file', required=True)
    parser.add_argument('--status', required=True)
    parser.add_argument('--port', type=int, default=18610)
    args = parser.parse_args()
    key = Path(args.key_file).read_text().strip()
    if len(key) < 32:
        raise SystemExit('Invalid gateway key')
    logging.basicConfig(level=logging.INFO, handlers=[
        logging.StreamHandler(),
        RotatingFileHandler(Path(args.status).parent/'gateway.log', maxBytes=4*1024*1024, backupCount=2),
    ])
    if not Gst.ElementFactory.find('nicesrc'):
        raise SystemExit('Missing gstreamer1.0-nice (ICE transport)')
    gateway = Gateway(key, args.status, args.port)
    GLib.MainLoop().run()
