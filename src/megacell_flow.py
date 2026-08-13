#!/usr/bin/env python3
"""MegaCell Flow — 仿真路径从网表到 Liberty 模板.

仿真路径:  网表 → testbench → iverilog 仿真 → 真值表 → 最小化 → .lib

子命令:
    sim        仿真路径（多个 netlist 合并为一个 testbench，一次仿真输出全部结果）
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from parsers.verilog_parser import (
    ModuleInfo, Port,
    ordered_ports, parse_instances, parse_modules,
    scalar_ports, select_module, vector_width,
)
from engines.simulator import run_simulations
from engines.truth_table import (
    MARKER_PREFIX,
    parse_truth_table, split_sim_segments, write_truth_table_csv, TruthTable,
)
from engines.logic_minimizer import functions_from_truth_table, timing_sense, unaffected_outputs
from engines.cell_library import build_cell_library, lookup_cell_area
from generators.liberty_writer import generate_lib_template


# ====================================================================
# 共享辅助
# ====================================================================

def _parse_top(netlist: Path, top: str | None) -> tuple[ModuleInfo, list[Port], list[Port], list[str]]:
    """解析网表，返回 module / inputs / outputs / cell_names."""
    text = netlist.read_text()
    module = select_module(parse_modules(text), top)
    ports = ordered_ports(module)
    inputs = scalar_ports([p for p in ports if p.direction == "input"], "Input")
    outputs = scalar_ports([p for p in ports if p.direction == "output"], "Output")
    cell_names = parse_instances(text, module.name)
    if vector_width(inputs) > 20:
        raise ValueError("输入位宽超过 20，拒绝穷举。")
    return module, inputs, outputs, cell_names


def _write_outputs(work_dir: Path, cell_name: str, inputs: list[str],
                   outputs: list[str], functions: dict[str, str],
                   table: TruthTable | None, cell_area: float) -> Path:
    """写入 .truth.csv 和 .template.lib，返回 lib 路径."""
    work_dir.mkdir(parents=True, exist_ok=True)
    if table is not None:
        write_truth_table_csv(table, work_dir / f"{cell_name}.truth.csv")

    # 构建 timing_arcs: output → {input → sense}
    timing_arcs: dict[str, dict[str, str]] = {}
    if table is not None:
        for out_name in outputs:
            timing_arcs[out_name] = {}
            for in_name in inputs:
                sense = timing_sense(table, out_name, in_name)
                if sense is not None:
                    timing_arcs[out_name][in_name] = sense

    out = work_dir / f"{cell_name}.template.lib"
    out.write_text(generate_lib_template(
        cell_name=cell_name,
        inputs=inputs,
        outputs=outputs,
        functions=functions,
        timing_arcs=timing_arcs,
        cell_area=cell_area,
    ))
    return out


def _write_pin_info(work_dir: Path, cell_name: str, inputs: list[str],
                    outputs: list[str], functions: dict[str, str],
                    table: TruthTable) -> tuple[Path, dict]:
    """Write pin_info.json and return (path, pin_info_dict)."""
    work_dir.mkdir(parents=True, exist_ok=True)

    # Timing sense for each output pin's input dependencies
    timing_arcs: dict[str, dict[str, str]] = {}
    for out_name in outputs:
        timing_arcs[out_name] = {}
        for in_name in inputs:
            sense = timing_sense(table, out_name, in_name)
            if sense is not None:
                timing_arcs[out_name][in_name] = sense

    # Unaffected outputs per input
    unaffected = unaffected_outputs(table)

    pin_info = {
        "cell": cell_name,
        "input_pins": inputs,
        "output_pins": [
            {
                "name": out_name,
                "function": functions.get(out_name, ""),
                "timing_sense": timing_arcs.get(out_name, {}),
            }
            for out_name in outputs
        ],
        "input_unaffected_outputs": unaffected,
    }

    out_path = work_dir / f"{cell_name}.pin_info.json"
    out_path.write_text(json.dumps(pin_info, indent=2) + "\n")
    return out_path, pin_info


# ====================================================================
# 子命令: sim
# ====================================================================

def cmd_sim(args: argparse.Namespace) -> None:
    if args.top is not None and len(args.netlist) > 1:
        raise SystemExit(
            "错误: --top 仅适用于单个 netlist；多个 netlist 时每个文件必须恰好包含一个模块。"
        )

    # 1. 逐个解析 netlist（多文件时自动检测顶层，单文件可用 --top）
    cells = [
        _parse_top(netlist, args.top if len(args.netlist) == 1 else None)
        for netlist in args.netlist
    ]

    # 2. 跨文件顶层模块名重复检查（否则 iverilog 报错晦涩、产物互相覆盖）
    dupes = sorted(
        name for name, count in Counter(cell[0].name for cell in cells).items() if count > 1
    )
    if dupes:
        raise SystemExit(f"错误: 多个 netlist 定义了相同的顶层模块名: {', '.join(dupes)}")

    # 3. 合并仿真: 一个 testbench，一次编译运行，一次输出全部结果（默认 VCS）
    sim_out = run_simulations(
        modules=[cell[0] for cell in cells], netlists=args.netlist,
        stdcell_verilog=args.stdcell_list, work_dir=args.work_dir,
    )

    # 4. 面积库只构建一次（可选）
    lib_paths = sorted(args.lib_dir.glob(args.lib_glob)) if args.lib_dir else []
    lib = build_cell_library(lib_paths) if lib_paths else None

    segments = split_sim_segments(sim_out)

    # 5. 逐 cell: 真值表 → 最小化 → 输出
    for i, (module, inputs, outputs, cell_names) in enumerate(cells):
        segment = segments.get(module.name)
        if segment is None:
            raise ValueError(f"仿真输出缺少 '{MARKER_PREFIX}{module.name}' 分段。")

        (args.work_dir / f"{module.name}.sim.log").write_text(segment + "\n")

        table = parse_truth_table(segment, inputs, outputs)
        functions = functions_from_truth_table(table)
        cell_area = sum(lookup_cell_area(lib, c) for c in cell_names) if lib else 0.0

        in_names = [p.name for p in inputs]
        out_names = [p.name for p in outputs]
        out = _write_outputs(args.work_dir, module.name, in_names, out_names,
                             functions, table, cell_area)

        if i > 0:
            print()
        print(f"Top        : {module.name}")
        print(f"输入位宽   : {vector_width(inputs)}")
        print(f"真值表     : {args.work_dir / f'{module.name}.truth.csv'}")
        print(f"Liberty    : {out}")
        for name, func in functions.items():
            print(f"  {name} = {func}")

        # 6. Pin info JSON + 输入-输出独立性分析
        pin_info_path, pin_info = _write_pin_info(
            args.work_dir, module.name, in_names, out_names, functions, table)
        print(f"\nPin Info   : {pin_info_path}")
        print(f"输入 pin 不影响输出 pin 的关系:")
        for in_name, out_list in pin_info["input_unaffected_outputs"].items():
            if out_list:
                print(f"  {in_name} 不影响: {', '.join(out_list)}")
            else:
                print(f"  {in_name} 影响所有输出")


# ====================================================================
# 主入口
# ====================================================================

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    # ---- sim ----------------------------------------------------------
    p_sim = sub.add_parser("sim", help="仿真路径: 网表 → iverilog → 真值表 → .lib")
    p_sim.add_argument("netlist", type=Path, nargs="+",
                       help="MegaCell 门级网表 (.v)，可同时指定多个（合并为一个 testbench）")
    p_sim.add_argument("--stdcell-list", type=Path, nargs="+", required=True,
                       help="标准单元 Verilog 文件列表")
    p_sim.add_argument("--lib-dir", type=Path, default=None,
                       help="标准单元 Liberty 目录（可选，用于计算面积）")
    p_sim.add_argument("--lib-glob", default="*.lib", help="Liberty 匹配模式")
    p_sim.add_argument("--top", help="顶层模块名（自动检测）")
    p_sim.add_argument("--work-dir", type=Path, default=Path("build/sim"),
                       help="输出目录（默认 build/sim）")

    args = parser.parse_args()

    if args.command == "sim":
        cmd_sim(args)


if __name__ == "__main__":
    main()
