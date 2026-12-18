"""Project Memory OS 中文/英文命令行快速检索工具。

用法示例：
  python scripts/search_assets.py 品牌海报
  python scripts/search_assets.py 矢量图标 --limit 5
  python scripts/search_assets.py --tag 高复用
  python scripts/search_assets.py --project 三维展示场景
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.container import MemoryOSRuntime  # noqa: E402
from app.core.models import SearchQuery  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="检索 Project Memory OS 本地资产库")
    parser.add_argument("query", nargs="?", default=None, help="自然语言或关键词（支持中英文）")
    parser.add_argument("--project", type=str, default=None, help="按项目名称筛选")
    parser.add_argument("--tag", action="append", default=[], help="按标签筛选（可重复传入多个）")
    parser.add_argument("--filename", type=str, default=None, help="按文件名或路径关键词筛选")
    parser.add_argument("--limit", type=int, default=15, help="返回条数上限（默认 15）")
    args = parser.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    with MemoryOSRuntime.from_root(PROJECT_ROOT) as runtime:
        res = runtime.search.search(
            SearchQuery(
                text=args.query,
                project_name=args.project,
                tags=args.tag,
                filename=args.filename,
                limit=args.limit,
            )
        )
        print(f"共命中 {res.total_count} 条资产（展示前 {len(res.items)} 条）：\n")
        for idx, item in enumerate(res.items, 1):
            proj_name = item.project.name if item.project else "未归属项目"
            status_mark = "有效" if item.source_path_exists else "断链"
            print(f"{idx:2d}. [{item.asset_type.value}] {item.asset_name}")
            print(f"    专题: {proj_name} | 评分: {item.reusability_info.score:.0f} | 路径状态: {status_mark}")
            print(f"    说明: {item.description}")
            print(f"    路径: {item.source_location}")
            if item.tags:
                print(f"    标签: {', '.join(item.tags[:8])}")
            print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
