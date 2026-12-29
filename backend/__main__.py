import argparse
from pathlib import Path

from .cad import DrawingPlan, default_submit, prepare


def main():
    parser = argparse.ArgumentParser(
        description="从 DWG 和毫米制绘图计划创建工作副本。默认 macOS 用 AutoLISP，Windows 用 C#。"
    )
    parser.add_argument("dwg", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--output", type=Path, help="指定目录并导出 AutoLISP 工作副本")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--submit", action="store_true", help="提交到 Windows C# 插件队列")
    mode.add_argument("--autolisp", dest="submit", action="store_false", help="生成 AutoLISP 工作副本")
    parser.set_defaults(submit=None)
    args = parser.parse_args()
    try:
        submit = default_submit(args.output) if args.submit is None else args.submit
        plan = DrawingPlan.model_validate_json(args.plan.read_bytes())
        drawing = prepare(args.dwg, plan, output=args.output, submit=submit)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    if submit:
        print(f"C# 任务已入队。请确保 AutoCAD 已运行 DPSTART。结果见 {drawing.parent / 'status.json'}")
    else:
        print(f"AutoLISP 工作副本已生成。请在 AutoCAD 中打开副本，加载 DrawPivot.lsp 后运行 DPDRAW\n{drawing}")


if __name__ == "__main__":
    main()
