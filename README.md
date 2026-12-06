# 钟表游丝校准台 · cc-watchhair-lab

其他垂类 · 钟表游丝校准台（从零新建，禁同皮换骨）。

- 端口：**14300**
- 栈：tornado
- 导航壳：timeline / 主题 gunmetal
- 主链：机芯入台 → 游丝选配 → 摆轮装校 → 等时性测 → 位差测 → 温度补偿 → 走时走字 → 出厂检定签
- 登录：`dispatcher` / `watchhair`；`observer` / `watchhair`
- 禁同骨：切向/粗磨/克拉/品位证/回测批/风控尺
- 15 切口：`题库/watchhair_15切口规划_20261204.md`

```powershell
cd claude-workspace/scripts
python _smoke_lab_access.py --dir ..\cc-watchhair-lab --keep-up
```
