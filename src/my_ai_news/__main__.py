import argparse
import sys

from . import catalog


def main() -> int:
    parser = argparse.ArgumentParser(description="AI 官网采集")
    commands = parser.add_subparsers(dest="command", required=True)
    sources = commands.add_parser("sources", help="列出信源和接入状态")
    actions = sources.add_mutually_exclusive_group()
    actions.add_argument("--write", action="store_true", help="按配置生成官网清单")
    actions.add_argument("--check", action="store_true", help="检查清单与配置一致")
    args = parser.parse_args()
    try:
        entries = catalog.load()
        if args.check:
            if catalog.LIST.read_text(encoding="utf-8") != catalog.markdown(entries):
                parser.error("清单和配置不一致，请检查差异后运行 ./news sources --write")
            print(f"{len(entries)} 个官网来源，清单与配置一致")
        elif args.write:
            catalog.LIST.write_text(catalog.markdown(entries), encoding="utf-8")
        else:
            for s in entries:
                print(f"{s.id:24} {s.rule or '未接入':12} {s.label}")
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
