"""A photograph preserves raw pixels and cannot silently resize or rectify."""
from types import SimpleNamespace
import cv2
import numpy as np
import pytest
from app.lidar_camera_snapshot import save_raw_photo

@pytest.mark.parametrize('extension', ['.jpg', '.png'])
def test_compressed_photo_keeps_original_payload(tmp_path, extension):
    pixels=np.random.default_rng(42).integers(0,255,(48,64,3),dtype=np.uint8)
    ok,encoded=cv2.imencode(extension,pixels); assert ok
    message=SimpleNamespace(data=encoded.tobytes(),format='jpeg' if extension=='.jpg' else 'png')
    path,image,encoding=save_raw_photo(message,'sensor_msgs/msg/CompressedImage',tmp_path,[64,48])
    assert path.read_bytes()==message.data
    assert encoding=='original_compressed_payload'
    np.testing.assert_array_equal(image,cv2.imdecode(encoded,cv2.IMREAD_COLOR))
    with pytest.raises(ValueError,match='分辨率'):
        save_raw_photo(message,'sensor_msgs/msg/CompressedImage',tmp_path,[1920,1080])

def test_bad_photo_creates_no_calibration_material(tmp_path):
    message=SimpleNamespace(data=b'broken JPEG',format='jpeg')
    with pytest.raises(ValueError):
        save_raw_photo(message,'sensor_msgs/msg/CompressedImage',tmp_path,[1920,1080])
    assert list(tmp_path.iterdir())==[]
