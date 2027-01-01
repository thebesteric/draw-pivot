"""复用固定版本的实图指纹及 SVG 路径采样，离线裁图无需加载 PDF 工具。"""

from backend.adapters.cad.path_sampling import bezier, sample

__all__ = ["DWG", "bezier", "sample"]

DWG = "4c5eb17280618482815bfb4afef5163816cf303c70b3b2b3f3a2596538b0884f"
