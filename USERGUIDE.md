# MegaCell Flow 用户指南

为组合逻辑 MegaCell 自动生成 Liberty (.lib) 模板。

仿真路径：网表 → testbench → 仿真 → 真值表 → Quine-McCluskey 最小化 → .lib

## 1. 环境依赖

| 依赖 | 说明 |
|------|------|
| Python | 3.9+（开发环境 3.13） |
| VCS | 默认仿真器（Synopsys），需 license |
| iverilog | 可选替代仿真器 |

VCS 编译与仿真两阶段均自动加 `-licqueue`：无可用 license 时排队等待，不会直接失败。

## 2. 快速开始

```bash
# 用法: ./run_sim.sh "<netlist1.v netlist2.v ...>" "<stdcell1.v stdcell2.v ...>" [top] [work_dir]

# 单个 MegaCell（可用 top 指定顶层模块名）
./run_sim.sh demo/input/megacell_simple.v \
  "demo/input/asap7sc7p5t/Verilog/asap7sc7p5t_SIMPLE_RVT_TT_201020.v demo/input/asap7sc7p5t/Verilog/asap7sc7p5t_INVBUF_RVT_TT_201020.v" \
  MegaCell_simple build/sim_test

# 多个 MegaCell: 合并为一个 testbench，一次编译运行输出全部结果（此时不可用 top）
./run_sim.sh "demo/input/megacell_simple.v demo/input/megacell_mimo.v" \
  "demo/input/asap7sc7p5t/Verilog/asap7sc7p5t_SIMPLE_RVT_TT_201020.v demo/input/asap7sc7p5t/Verilog/asap7sc7p5t_INVBUF_RVT_TT_201020.v" \
  "" build/sim_merged
```

或直接调 Python：

```bash
python3 src/megacell_flow.py sim <netlist...> --stdcell-list <file1.v> <file2.v> [选项]
```

## 3. 命令行参数

```
python3 src/megacell_flow.py sim <netlist...> --stdcell-list <file.v ...> [选项]
```

| 参数 | 必需 | 说明 |
|------|------|------|
| `netlist`（位置参数） | 是 | MegaCell 门级网表，可同时指定多个（合并为一个 testbench）。每个文件必须恰好包含一个模块 |
| `--stdcell-list` | 是 | 标准单元 Verilog 文件列表（手工指定，不自动扫描） |
| `--top` | 否 | 顶层模块名。仅单个 netlist 时可用；多 netlist 时自动检测 |
| `--work-dir` | 否 | 输出目录（默认 `build/sim`） |
| `--lib-dir` | 否 | 标准单元 Liberty 目录（可选，用于计算 cell 面积） |
| `--lib-glob` | 否 | Liberty 匹配模式（默认 `*.lib`） |

## 4. 输出产物（work_dir 下）

| 文件 | 说明 |
|------|------|
| `tb_merged.v` | 合并测试平台（所有 cell 的 `tb_<name>` 模块 + `tb_finish` watchdog） |
| `merged.simv` | 编译后的仿真可执行文件 |
| `<cell>.truth.csv` | 真值表（逐 cell） |
| `<cell>.template.lib` | Liberty 模板（function + timing_arcs + 面积） |
| `<cell>.pin_info.json` | pin 信息 + 输入 pin 无关输出分析 |
| `<cell>.sim.log` | 该 cell 的仿真输出段（header + 真值表行） |
| `dump.vcd` | 波形（iverilog 下；VCS 下为 `verilog.dump`，仅调试用，不被流程读取） |

## 5. 合并仿真原理（简要）

多个 netlist 合并为一个 testbench，一次编译、一次仿真运行：

- 每个 cell 一个 `tb_<name>` 模块，模块级作用域隔离（端口重名、实例名重复均合法）
- 各 cell 激励**错开启动时刻**（前一个 cell 的持续时间 + 余量），保证 `$display` 行不交错、输出顺序确定
- 每个 cell 先打印 `MEGACELL_BEGIN <name>` 标记行，解析端按标记切分 stdout 后逐 cell 解析
- `tb_finish` watchdog 在最后一个 cell 的最后一行之后 `$finish`，避免提前结束截断输出

## 6. 限制

- 仅组合逻辑 MegaCell
- 仅标量 I/O（不支持总线端口）
- 穷举仿真上限 20 输入位（约 100 万向量，VCS 运行时间随之增长）
- 生成的 Liberty 时序/功耗表为占位符

## 7. 常见报错

| 报错 | 原因与解决 |
|------|-----------|
| `--top 仅适用于单个 netlist` | 多个 netlist 时不能指定 `--top`；确保每个文件恰好包含一个模块 |
| `多个 netlist 定义了相同的顶层模块名` | 跨文件存在重名模块，删除重复或改名 |
| `Multiple modules found, please pass --top` | 单个 netlist 内有多个模块，用 `--top` 指定顶层 |
| `Module 'X' has no input/output ports` | 网表模块无输入或输出端口，流程不支持 |
| 无 license 时 VCS 卡住 | 正常：`-licqueue` 正在排队等待 license；如需超时改为 `-licwait <秒>` |
