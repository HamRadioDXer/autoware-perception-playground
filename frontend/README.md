# 自动驾驶实验教学考核平台前端

Vue 3 + TypeScript + Vite + Element Plus + Pinia 实现。当前开放实验 1“传感器安装启动试验”，实验 2–10 以不可进入的课程占位显示；教师端包含班级总览、学生冻结证据详情、成绩复核、版本化报告和 CSV 导出。

## 本地运行

```bash
npm install
cp .env.example .env.local
npm run dev
```

默认通过 Vite 代理连接 `http://127.0.0.1:8000`。也可以在 `.env.local` 配置：

```dotenv
VITE_API_BASE_URL=/api/v1
VITE_WS_BASE_URL=ws://127.0.0.1:8000
VITE_DEV_API_TARGET=http://127.0.0.1:8000
VITE_DEV_WS_TARGET=ws://127.0.0.1:8000
```

## 质量检查

```bash
npm run typecheck
npm test
npm run build
```

## 数据边界

- JWT 自动附加到 REST 请求；会话 WebSocket 断线后指数退避重连，并保留 REST 轮询作为采集进度兜底。
- 页面不根据前端勾选自行判定实验完成，步骤、评分、设备健康和提交条件均来自后端。
- 设备状态缺失或快照过期显示 `UNKNOWN`；相机只使用后端提供的真实 `preview_url`，没有 URL 时显示明确占位，不生成模拟画面。
- 学生只能选择配置允许的 10/15/20/30 秒采集时长，数据集名遵循 `^exp01_[A-Za-z0-9_-]{1,48}$`，并只能提交后端给出的 Topic 集，不能输入任意 Topic、命令或文件路径。
- `SUBMITTED`、`GRADED`、`REPORT_READY` 会话在学生端全部只读；教师改分必须填写原因，并由服务端保留审计和报告版本。
