"""离线生成局部测试图，显式开启联网后逐张盲测并在本地评分。"""

import argparse
import json
import tomllib
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING

from backend.core.config import AISettings, ModelSettings
from backend.schemas.room_vision import VisionFinding
from backend.services.errors import ServiceError
from scripts.room_vision_samples import Case, controls, orientations, reference_cases

if TYPE_CHECKING:
    from backend.adapters.room_vision import RoomVisionReviewer

ERRORS = {
    "AI_OUTPUT": "模型返回的结构化数据无效。",
    "AI_ENDPOINT": "请使用 HTTPS，已确认的 HTTP 网关需显式加 --allow-http。",
    "AI_REQUEST": "网关调用失败，请检查网络、授权和接口支持。",
    "AI_MODEL": "网关返回的模型与指定模型不一致，本次结果无效。",
    "VISION_OUTPUT": "模型未返回有效的结构化判断，本次结果无效。",
}


def load_settings(config: Path | None) -> ModelSettings:
    """仅按显式参数读取指定提供方的配置，凭据与地址成对使用，不回写文件。"""
    if config is None:
        return AISettings().resolve()
    with config.open("rb") as stream:
        data = tomllib.load(stream)
    provider = data["model_providers"][data["model_provider"]]
    if provider["wire_api"] != "responses":
        raise ValueError("Expected a Responses provider.")
    return ModelSettings(provider="openai", model=data["model"], base_url=provider["base_url"], api_key=provider["experimental_bearer_token"])


def evaluate(cases: list[Case], reviewer: "RoomVisionReviewer") -> list[dict]:
    """拿到独立判断后再关联实例和预期答案，保留未标注样本的空评分。"""
    rows = []
    for case in cases:
        start = monotonic()
        reply = reviewer.review(case.image)
        finding = reply.value
        rows.append(
            {
                "case": case.name,
                "response_model": reply.response_model,
                "expected": case.expected,
                "match": None if case.expected is None else case.expected == finding.category,
                "seconds": round(monotonic() - start, 2),
                **finding.model_dump(),
            }
        )
    return rows


def main() -> int:
    """默认只生成合成图，提供同版原件时追加局部图，联网时任何请求失败即停止。"""
    parser = argparse.ArgumentParser(description="局部线稿视觉验证")
    parser.add_argument("--output-dir", type=Path, required=True, help="本地裁图及评分目录")
    parser.add_argument("--dwg", type=Path, help="选填，仅接受已配准的同版原件")
    parser.add_argument("--rotated", action="store_true", help="仅运行 90° 和 180° 两组方向复测")
    parser.add_argument("--live", action="store_true", help="将本次生成的匿名测试图逐张发给指定网关")
    parser.add_argument("--codex-config", type=Path, help="显式指定模型配置，省略时使用 AI_PROVIDER 及对应模型配置")
    parser.add_argument("--allow-http", action="store_true", help="允许已确认的明文 HTTP 网关")
    args = parser.parse_args()
    try:
        cases = (reference_cases(args.dwg) if args.dwg else []) + controls()
        if args.rotated:
            cases = orientations(cases)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        for case in cases:
            (args.output_dir / f"{case.name}.png").write_bytes(case.image)
        print(f"已生成 {len(cases)} 张局部测试图。", flush=True)
        if not args.live:
            return 0

        from backend.adapters.ai import open_structured_model
        from backend.adapters.room_vision import RoomVisionReviewer

        settings = load_settings(args.codex_config)
        # 只发本次内存中生成的图片，不读取输出目录中的既有文件。
        with open_structured_model(VisionFinding, settings, allow_http=args.allow_http) as model:
            rows = evaluate(cases, RoomVisionReviewer(model))
        report = {"provider": settings.provider, "model": settings.model, "results": rows}
        (args.output_dir / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        for row in rows:
            print(row["case"], row["category"], {True: "符合预期", False: "不符合预期", None: "未评分"}[row["match"]])
        return int(any(row["match"] is False for row in rows))
    except ServiceError as exc:
        print(ERRORS.get(exc.code, "图纸解析失败，请核对原件和本机转换工具。"))
    except (OSError, ValueError, KeyError, TypeError):
        print("请检查输入版本、输出路径和模型配置。")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
