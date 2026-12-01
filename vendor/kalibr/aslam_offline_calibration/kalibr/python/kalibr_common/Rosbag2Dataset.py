from dataclasses import dataclass
import os
import threading

import rosbag2_py
from rosidl_runtime_py.utilities import get_message
from rclpy.serialization import deserialize_message, serialize_message


def normalize_type_name(type_name):
    return type_name.replace('/msg/', '/')


def ros2_type_name(msg):
    module_parts = msg.__class__.__module__.split('.')
    if len(module_parts) >= 2 and module_parts[1] == 'msg':
        return '{}/msg/{}'.format(module_parts[0], msg.__class__.__name__)
    return msg.__class__.__module__.replace('.', '/') + '/' + msg.__class__.__name__


def stamp_to_nsec(stamp):
    sec = getattr(stamp, 'sec', getattr(stamp, 'secs', 0))
    nanosec = getattr(stamp, 'nanosec', getattr(stamp, 'nsecs', 0))
    return int(sec) * 1000000000 + int(nanosec)


def stamp_to_sec(stamp):
    return stamp_to_nsec(stamp) / 1.0e9


def stamp_parts(stamp):
    sec = getattr(stamp, 'sec', getattr(stamp, 'secs', 0))
    nanosec = getattr(stamp, 'nanosec', getattr(stamp, 'nsecs', 0))
    return int(sec), int(nanosec)


class TimeCompat(object):
    def __init__(self, nanoseconds):
        self.secs = int(nanoseconds // 1000000000)
        self.nsecs = int(nanoseconds % 1000000000)
        self.sec = self.secs
        self.nanosec = self.nsecs

    def to_sec(self):
        return self.secs + self.nsecs / 1.0e9


@dataclass
class BagIndexEntry:
    position: int


@dataclass
class BagRecord:
    topic: str
    data: object
    stamp: TimeCompat
    msg_type: str


_DATASET_CACHE = {}
_DATASET_CACHE_LOCK = threading.Lock()


def _cache_key(uri, storage_id):
    return (os.path.abspath(os.path.expanduser(uri)), storage_id)


def get_cached_rosbag2_dataset(uri, storage_id='sqlite3'):
    key = _cache_key(uri, storage_id)
    with _DATASET_CACHE_LOCK:
        dataset = _DATASET_CACHE.get(key)
        if dataset is None:
            dataset = Rosbag2Dataset(uri, storage_id=storage_id)
            _DATASET_CACHE[key] = dataset
        return dataset


def clear_rosbag2_dataset_cache():
    with _DATASET_CACHE_LOCK:
        _DATASET_CACHE.clear()


class Rosbag2Dataset(object):
    def __init__(self, uri, storage_id='sqlite3'):
        self.uri = uri
        self.storage_id = storage_id
        self.records = []
        self.records_by_topic = {}
        self.types_by_message_id = {}

        reader = rosbag2_py.SequentialReader()
        storage_options = rosbag2_py.StorageOptions(uri=uri, storage_id=storage_id)
        converter_options = rosbag2_py.ConverterOptions('', '')
        reader.open(storage_options, converter_options)

        topic_types = {
            topic_metadata.name: topic_metadata.type
            for topic_metadata in reader.get_all_topics_and_types()
        }
        message_classes = {}

        while reader.has_next():
            topic, serialized, timestamp_nsec = reader.read_next()
            type_name = topic_types[topic]
            if type_name not in message_classes:
                message_classes[type_name] = get_message(type_name)
            msg = deserialize_message(serialized, message_classes[type_name])
            normalized_type = normalize_type_name(type_name)
            record = BagRecord(topic, msg, TimeCompat(timestamp_nsec), normalized_type)
            self.types_by_message_id[id(msg)] = normalized_type
            self.records_by_topic.setdefault(topic, []).append(BagIndexEntry(len(self.records)))
            self.records.append(record)

    def _get_connections(self, topics=None):
        if topics is None:
            return list(self.records_by_topic.keys())
        if isinstance(topics, str):
            topics = [topics]
        return [topic for topic in topics if topic in self.records_by_topic]

    def _get_indexes(self, connections):
        for topic in connections:
            yield self.records_by_topic[topic]

    def _read_message(self, position):
        record = self.records[position]
        return record.topic, record.data, record.stamp

    def message_type(self, msg):
        return self.types_by_message_id.get(id(msg), normalize_type_name(ros2_type_name(msg)))


class Rosbag2Writer(object):
    def __init__(self, uri, storage_id='sqlite3'):
        self.uri = uri
        self.writer = rosbag2_py.SequentialWriter()
        storage_options = rosbag2_py.StorageOptions(uri=uri, storage_id=storage_id)
        converter_options = rosbag2_py.ConverterOptions('cdr', 'cdr')
        self.writer.open(storage_options, converter_options)
        self.created_topics = set()

    def create_topic(self, name, type_name):
        if name in self.created_topics:
            return
        self.writer.create_topic(rosbag2_py.TopicMetadata(
            name=name,
            type=type_name,
            serialization_format='cdr'))
        self.created_topics.add(name)

    def write(self, topic, msg, timestamp):
        type_name = ros2_type_name(msg)
        self.create_topic(topic, type_name)
        self.writer.write(topic, serialize_message(msg), stamp_to_nsec(timestamp))

    def close(self):
        pass
