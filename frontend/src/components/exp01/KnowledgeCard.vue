<script setup lang="ts">
import { Reading } from '@element-plus/icons-vue'

defineProps<{ compact?: boolean }>()
</script>

<template>
  <aside class="knowledge-card surface-card" :class="{ compact }" aria-labelledby="knowledge-title">
    <div class="section-title">
      <div><h2 id="knowledge-title">知识点与注意事项</h2><p>实验1快速参考</p></div>
      <el-icon><Reading /></el-icon>
    </div>
    <el-collapse accordion>
      <el-collapse-item title="如何判断传感器真正有数据？" name="online">
        <p>必须实际收到有效数据，并且最近一帧未超时。ROS 设备检查实际话题消息；Hub 相机检查真实设备身份、有效帧递增、分辨率和画面质量。网页视频能播放不代表 Bag 录制已通过。</p>
      </el-collapse-item>
      <el-collapse-item title="LiDAR 有 Topic 但没点云" name="lidar">
        <p>检查网卡地址、UDP 端口占用、MSOP/DIFOP 数据、驱动型号、QoS、frame_id，以及点云是否被过滤器全部裁掉。</p>
      </el-collapse-item>
      <el-collapse-item title="采集数据为何要再次验证？" name="bag">
        <p>文件存在不代表数据有效。系统还会检查可读取性、必需 Topic、消息数量、时间跨度和抽样内容。</p>
      </el-collapse-item>
    </el-collapse>
  </aside>
</template>

<style scoped>
.knowledge-card {
  padding: 22px;
}

p {
  margin: 0;
  color: var(--ink-700);
  font-size: 12px;
  line-height: 1.7;
}

.knowledge-card.compact {
  height: 100%;
  overflow: auto;
  padding: 14px 16px;
}

.compact .section-title {
  margin-bottom: 7px;
}

.compact .section-title p {
  display: none;
}

.compact :deep(.el-collapse-item__header) {
  min-height: 42px;
  height: 42px;
  color: #245ba9;
  font-size: 12px;
}

.compact :deep(.el-collapse-item__wrap) {
  font-size: 11px;
}

.compact :deep(.el-collapse-item__content) {
  padding-bottom: 10px;
}

.compact p {
  font-size: 12px;
  line-height: 1.65;
}
</style>
