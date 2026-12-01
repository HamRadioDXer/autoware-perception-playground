"""Typed ROS payload regressions. Run with the isolated ROS Python environment."""
import copy
import numpy as np
import pytest
pytest.importorskip('sensor_msgs.msg',reason='requires ROS Humble Python')
from sensor_msgs.msg import PointCloud2,PointField
from app.lidar_camera_runtime import cloud_message

def cloud(big=False):
    order='>' if big else '<'
    dtype=np.dtype({'names':['x','y','z','intensity','ring'],'formats':[order+'f4']*3+[order+'u2',order+'u2'],'offsets':[0,4,8,12,14],'itemsize':20})
    data=np.zeros(4,dtype=dtype)
    data['x']=[1,2,3,4];data['y']=.1;data['z']=2;data['intensity']=[12,34,56,78];data['ring']=3
    # Organized cloud with padding at the end of each row.
    raw=data[:2].tobytes()+b'padding!'+data[2:].tobytes()+b'padding!'
    fields=[PointField(name=k,offset=o,datatype=t,count=1) for k,o,t in [('x',0,7),('y',4,7),('z',8,7),('intensity',12,4),('ring',14,4)]]
    return PointCloud2(height=2,width=2,fields=fields,is_bigendian=big,point_step=20,row_step=48,data=raw,is_dense=True)

@pytest.mark.parametrize('big',[False,True])
def test_integer_intensity_endian_ring_and_organized_padding(big):
    normalized,digest,n=cloud_message(cloud(big),'sensor_msgs/msg/PointCloud2')
    assert n==4 and normalized.point_step==18
    dtype=np.dtype({'names':['x','y','z','intensity','ring'],'formats':['<f4']*4+['<u2'],'offsets':[0,4,8,12,16],'itemsize':18})
    points=np.frombuffer(normalized.data,dtype=dtype)
    assert points['intensity'].tolist()==[12,34,56,78]
    assert points['ring'].tolist()==[3]*4
    assert points['x'].tolist()==[1,2,3,4]
    same=cloud(big);same.header.stamp.sec=999
    assert cloud_message(same,'sensor_msgs/msg/PointCloud2')[1]==digest

@pytest.mark.parametrize('bad',['truncated','offset','ring'])
def test_damaged_pointcloud_is_explicitly_rejected(bad):
    message=cloud()
    if bad=='truncated':message.data=message.data[:-9]
    elif bad=='offset':message.fields[0].offset=18
    else:message.fields[-1].datatype=0
    with pytest.raises(ValueError):cloud_message(message,'sensor_msgs/msg/PointCloud2')
