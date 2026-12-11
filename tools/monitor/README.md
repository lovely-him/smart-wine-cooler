# 内存监控

每分钟采一行，回答一个问题：**这块板子跑久了内存有没有往上爬。**

## 装上

```bash
tools/deploy/deploy.sh install-monitor    # 同步脚本 + 装 timer
tools/deploy/deploy.sh monitor            # 看报告（默认回看 24 小时）
tools/deploy/deploy.sh monitor --hours 6
tools/deploy/deploy.sh uninstall-monitor  # 卸载（数据保留）
```

装完不用管它，想拔线、开关门、多开几个前端页面都随意。看数据时跑一次 `monitor` 即可。

## 采什么

| 字段 | 含义 |
|---|---|
| `rss_mb` / `vmdata_mb` | 进程常驻 / 堆虚拟大小 |
| `threads` | 线程数 |
| `arena_n` / `arena_mb` | glibc 线程 arena 个数与总量（64 MB 对齐的大匿名映射） |
| `biganon_n` | 所有 ≥8 MB 的匿名映射个数 |
| `disk_free_mb` / `images` | 数据目录剩余与图片张数 |
| `obs_total` / `last_obs_at` | 累计观察次数与最近一次完成时间 |
| `restarts` | systemd 记录的重启次数 |

`last_obs_at` 用来把内存跳变和具体某次观察对上。

## 怎么判

规则写死在 `lib/report.py`：

| 条件 | 判定 | 退出码 |
|---|---|---|
| 重启次数增加 | 发生过重启 | 1 |
| 拟合斜率 ≥ 5 MB/小时 | 增长中 | 1 |
| 其余 | 稳定 | 0 |

`arena` 个数变化单独列出——它按线程数收敛，不按使用次数收敛，涨到某个数就不再涨是正常现象。

## 数据文件

`<仓库根>/monitor/mem.csv`，超过 5 MB 时按 30 天窗口裁剪，所以总量不会失控。

## 单独用

在板子上直接跑：

```bash
cd /home/kickpi/aicam
tools/monitor/monitor.sh sample
tools/monitor/monitor.sh report --hours 48
```
