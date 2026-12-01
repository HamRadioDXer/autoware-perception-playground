# EXP10 浏览器验收

`meteor.spec.ts` 使用明确标记的 UI fixture，检查三种宽度、已提交会话只读、课程模型切换、首次个人模型导入及阈值同帧 A/B 对比。它不生成可计分的实验材料，不测试原生推理正确性。

```sh
npx playwright test e2e/meteor.spec.ts
```

`meteor-real.spec.ts` 读取已保存的原生结果，检查真实相机图片、深度档位图与 `depth_mean` 二进制、语义分割、交通灯概率、OCC、逐帧读取及六个浏览器并发观看。默认跳过；需要显式提供材料目录，其下包含 `frames/0000/frame.json`、`frames/0001/frame.json` 和所引用的文件。

```sh
METEOR_NATIVE_FIXTURE=/absolute/path/to/saved/native npx playwright test e2e/meteor-real.spec.ts
```

HTTP/session 包装是隔离 fixture。原生图片和几何数据保持原样，仅将材料路径包装为带认证的测试 API。任何非读取 API 都会被记录，并导致“六个观看端”测试失败；测试不会发起 Orin 推理或启用课程入口。它不能代替真实服务上的六浏览器网络、GPU/DLA、温度和吞吐压力测试。

2026-11-23 开发验收使用 Orin 教学副本 `var/meteor/tests/full147-final/baseline/frames/0000`、`0001`：

- 1920、1366、768 三种宽度：六路顺序、原图与深度/分割、OCC、真实灯色、深度指针读数、同一播放时间轴通过，无横向溢出。
- 六个独立浏览器上下文，各切换 12 次帧：无浏览器异常，无变更 API；每个观看端最多 50 个活跃图片 URL，即两帧缓存，反复切换后不增长。
- 默认 BEV 使用包含未知障碍物投影点的原版完整合成图，可切换到分层探索；桌面 BEV 增加画布高度、20 m 刻度、缩放按钮和全屏；结果截图人工检查。
- 截图和六观看端记录保存于本地 `tmp/meteor-acceptance/`；这些是开发验收材料，不是学生实验结果或线上运行性能承诺。

前端其他校验：`npm run typecheck`、`npm run build`、`npx vitest run tests/meteor-display.spec.ts`。专项覆盖缺失灯色与有效 none 的区别、OCC 坐标方向、深度小端浮点网格、损坏材料拒绝、完整帧原子提交、URL 清理和凭证同源约束。
