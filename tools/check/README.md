# 回归入口
#
# 每改完一处就跑一次 quick（秒级），防止改东坏西。
# 子命令见 --help。

---

## 什么时候跑什么

| 场景 | 跑什么 |
| --- | --- |
| 改完代码，想确认没写错 | `./tools/check/check.sh quick` |
| 改完 wiki 文档 | `./tools/check/check.sh docs` |
| 有意改了接口 | `./tools/baseline/run.sh update` 刷新快照，再跑 `./tools/check/check.sh all` |
| 提交前 | `./tools/check/check.sh all` |
| 部署到板子之后 | `./tools/deploy/deploy.sh status` + 界面看一眼 |

## 关于单元测试

`unit` 跑 `server/tests/`（pytest）。该目录不存在时只提示一句并以 0 退出，不阻塞流程。

## 两种使用者

`check.sh` 只认自己的脚本，不知道谁在调用它：

| 谁 | 怎么调 | 拿到什么 |
| --- | --- | --- |
| 人 / `pre-commit` | `./tools/check/check.sh <子命令>` | 人读的分段输出，有问题返回 1 |
| 编码规范技能 | `audit.py --root . --checks tools/check/check.sh` | `check.sh --json` 给的合并 findings，跑通即 0 |

后者用的就是同一个入口的 `--json` 分支，内部逐条跑 `lib/*.py` 再合并——**规则只有一份，不存在两套判据**。

## 目录

```
tools/check/
├── check.sh          入口：子命令 + --json
└── lib/              入口的专属辅助，一条检查一个文件
    ├── _cli.py       参数解析与输出格式（`_` 开头：不是检查）
    ├── _report.py    --json 的聚合器（`_` 开头：不是检查）
    ├── layers.py     依赖方向
    ├── tool_entry.py 工具目录必须有入口
    ├── deps.py       依赖就地声明
    ├── no_vague_names.py  文件名说明职责
    └── docs_links.py 文档编号与引用
```

