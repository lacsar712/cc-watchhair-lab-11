# watchhair-11 · void2 作废切口运维脚本

任务卡要求的三件就位脚本 + 一个端到端总验脚本，均为**纯 Python 标准库**
（`urllib`/`sqlite3`/`threading`），系统 `python3` 即可运行，无需安装 tornado/pytest。

## 前置：启动服务

```bash
# 方式一：本机 venv（仓库自带依赖在 /tmp/whvenv 时）
cd /workspace/backend
WATCHHAIR_DATA=/dev/shm/wh-void2-live \
WATCHHAIR_PORT=14321 \
PYTHONPATH=/workspace/backend \
LAB_FRONTEND=/workspace/frontend \
TMPDIR=/dev/shm \
/tmp/whvenv/bin/python -m main

# 方式二：docker compose（仓库默认 宿主机 14310 → 容器 14300）
docker compose up -d
# 脚本加 --base-url http://127.0.0.1:14310
```

默认账号：`dispatcher/watchhair`（可写）、`observer/watchhair`（只读）。

> 沙箱/overlay 上 sqlite 每次 commit 的 fsync 约 0.5s；把 `WATCHHAIR_DATA` 与
> pytest 的 `TMPDIR` 指到 tmpfs（`/dev/shm`）可使整套测试 ~1s、并发脚本瞬时完成。
> 普通磁盘环境无需此规避。

## 脚本清单（建议按序执行）

| 顺序 | 脚本 | 作用 | 退出码 |
|---|---|---|---|
| 1 | `void2_walk_five_pages.py` | 按 **出厂检定签→游丝选配→走时走字→温度补偿→位差测** 走五页 HTML + 静态资源 + 八工序 API + 检定闸 + void2 三席读口 + 鉴权边界，共 62 项判定 | 全过=0 |
| 2 | `void2_e2e_check.py` | 真实 HTTP 端到端：甲案缺件 400 整笔撤回 / 甲案齐套三写 / 乙案残归档+名额仍锁 / 乙案冻结→升正→读集切换+幂等 / 并发 [200,409] / observer 403，共 37 项 | 全过=0 |
| 3 | `void_dual_request.py` | **作废复核并发双请求脚本**：自造八环链，Barrier 同步两路齐套作废同一签，断言恰 1×200 + 1×409 `VOID_CONFLICT`，并事后联查附页/名额/温补/对账，共 15 项 | 契约成立=0 |
| 4 | `void2_crosscheck.py` | **复核原因凭证跨表双写联查账实**：只读打开 sqlite，七表 R1–R7 核对（签态/复核边/原因码/名额锁/脏签扫描/残作废守卫/计数唯一） | 账实对平=0 |

## 常用命令

```bash
cd /workspace

# 五页走查
python3 scripts/void2_walk_five_pages.py --base-url http://127.0.0.1:14321

# 端到端总验（自带唯一 tag，可反复跑）
python3 scripts/void2_e2e_check.py --base-url http://127.0.0.1:14321

# 并发双端（tag 可用 --tag 指定；也可用 WATCHHAIR_BASE_URL 环境变量）
python3 scripts/void_dual_request.py --base-url http://127.0.0.1:14321 \
    --tag DUAL-DEMO-001

# 跨表联查（默认取 $WATCHHAIR_DATA/watchhair.sqlite3，否则 /data/watchhair.sqlite3）
python3 scripts/void2_crosscheck.py --db /dev/shm/wh-void2-live/watchhair.sqlite3
```

所有脚本均支持 `--base-url` / `--db` / `--username` / `--password` 参数；
失败时退出码非 0，可直接接入 CI 或巡检。

## 测试（TDD 红→绿）

```bash
cd /workspace
TMPDIR=/dev/shm /tmp/whvenv/bin/python -m pytest \
    tests/test_wh_void2_alpha.py tests/test_wh_void2_beta.py tests/test_wh_void2_race.py -q
# 19 passed（甲案 10 + 乙案 4 + 并发 4，另含夹具/conftest）
TMPDIR=/dev/shm /tmp/whvenv/bin/python -m pytest tests/ -q
# 21 passed（void2 19 + 基线主链/种子 2）
```

## 2026-12-07 本机取证结果（服务 14321 / tmpfs 全新库）

```
01_walk.log       [RESULT] 走查 62 项通过 / 0 项失败
02_e2e.log        [RESULT] E2E 通过 37 项 / 失败 0 项
03_dual.log       [RESULT] 双端并发契约成立：1×200 落账 / 1×409 冲突，三灯齐绿
04_crosscheck.log [RESULT] 账实对平：4 笔正式作废五对五全部一致；残归档 1 笔未触名额；locked=1 returned=4
```
