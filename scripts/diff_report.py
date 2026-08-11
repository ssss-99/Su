#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
增量更新报告脚本 — 只更新有变化的部分。

用法:
  python diff_report.py --company "XX公司" --mode check   # 检查哪些字段有变化
  python diff_report.py --company "XX公司" --mode update  # 只更新变化的section
"""

import argparse
import json
import hashlib
import sys
from pathlib import Path
from datetime import datetime
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def hash_section(data: dict) -> str:
    """对数据节取哈希，用于检测变化"""
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False)
    return hashlib.md5(raw.encode()).hexdigest()[:8]


class IncrementalUpdater:
    """增量更新管理器"""

    def __init__(self, company_name: str, output_dir: str = "output"):
        self.company_name = company_name
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.output_dir / f"{company_name}_state.json"

    def load_previous_state(self) -> dict[str, Any]:
        """加载上次运行的状态"""
        if self.state_file.exists():
            with open(self.state_file, "r", encoding="utf-8") as f:
                return json.load(f)
        return {"previous_hashes": {}, "previous_data": {}, "last_run": None}

    def save_state(self, hashes: dict, data: dict):
        """保存当前状态"""
        state = {
            "previous_hashes": hashes,
            "previous_data": data,
            "last_run": datetime.now().isoformat(),
        }
        with open(self.state_file, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)

    def detect_changes(self, current_data: dict) -> dict[str, list[str]]:
        """检测哪些 section 发生了变化"""
        prev = self.load_previous_state()
        prev_hashes = prev.get("previous_hashes", {})

        changes = {"added": [], "modified": [], "removed": [], "unchanged": []}

        # 按 section 比较
        sections = [
            "company_basic_info",
            "shareholders",
            "risk_status",
            "execution_info",
            "auction_info",
            "bankruptcy_info",
            "debt_info",
            "deregistration_analysis",
        ]

        for section in sections:
            curr_data = current_data.get(section, {})
            curr_hash = hash_section(curr_data) if curr_data else None
            prev_hash = prev_hashes.get(section)

            if curr_hash and not prev_hash:
                changes["added"].append(section)
            elif curr_hash and prev_hash and curr_hash != prev_hash:
                changes["modified"].append(section)
            elif not curr_hash and prev_hash:
                changes["removed"].append(section)
            elif curr_hash and prev_hash and curr_hash == prev_hash:
                changes["unchanged"].append(section)

        return changes

    def update_state(self, current_data: dict):
        """更新状态文件"""
        hashes = {}
        for section, data in current_data.items():
            if data:
                hashes[section] = hash_section(data)
        self.save_state(hashes, current_data)

    def print_diff_summary(self, changes: dict):
        """打印差异摘要"""
        print("\n" + "=" * 60)
        print(f"增量更新检查 — {self.company_name}")
        print(f"上次运行: {self.load_previous_state().get('last_run', '无记录')}")
        print("=" * 60)

        if changes["added"]:
            print(f"\n🆕 新增 section ({len(changes['added'])}):")
            for s in changes["added"]:
                print(f"   + {s}")

        if changes["modified"]:
            print(f"\n📝 已修改 section ({len(changes['modified'])}):")
            for s in changes["modified"]:
                print(f"   ~ {s}")

        if changes["removed"]:
            print(f"\n🗑️  已移除 section ({len(changes['removed'])}):")
            for s in changes["removed"]:
                print(f"   - {s}")

        if changes["unchanged"]:
            print(f"\n✅ 未变化 section ({len(changes['unchanged'])}):")
            for s in changes["unchanged"]:
                print(f"   = {s}")

        if not any([changes["added"], changes["modified"], changes["removed"]]):
            print("\n✅ 所有 section 均无变化，无需更新。")

        print("=" * 60)

        # 建议
        if changes["added"] or changes["modified"]:
            regenerate_sections = changes["added"] + changes["modified"]
            print(f"\n💡 建议重新生成以下 section: {', '.join(regenerate_sections)}")
            print(f"   运行: python diff_report.py --company \"{self.company_name}\" --mode update")


# ═══════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(description="增量更新报告")
    parser.add_argument("--company", required=True, help="公司名称")
    parser.add_argument("--mode", choices=["check", "update"], default="check",
                        help="check=检测变化, update=更新状态")
    parser.add_argument("--data", help="JSON 数据文件路径")

    args = parser.parse_args()

    updater = IncrementalUpdater(args.company)

    if args.mode == "check":
        if args.data:
            with open(args.data, "r", encoding="utf-8") as f:
                current_data = json.load(f)
            changes = updater.detect_changes(current_data)
            updater.print_diff_summary(changes)
        else:
            prev = updater.load_previous_state()
            print(f"上次运行: {prev.get('last_run', '无记录')}")
            print(f"已追踪 section: {list(prev.get('previous_hashes', {}).keys())}")
            print("\n使用 --data 参数指定当前数据文件来比较变化。")

    elif args.mode == "update":
        if args.data:
            with open(args.data, "r", encoding="utf-8") as f:
                current_data = json.load(f)
            changes = updater.detect_changes(current_data)
            updater.print_diff_summary(changes)
            if changes["added"] or changes["modified"]:
                updater.update_state(current_data)
                print("\n✅ 状态已更新。")
        else:
            print("请使用 --data 指定数据文件。")


if __name__ == "__main__":
    main()
