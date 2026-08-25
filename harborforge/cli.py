"""Command-line interface for harborforge. Installed as the `harborforge` script."""

import argparse
from pathlib import Path

from . import __version__
from .registry import generate_registry


def _registry_command(args: argparse.Namespace) -> None:
    counts = generate_registry(args.tasks_dir, args.registry_path)
    n_tasks = sum(counts.values())
    print(f"{args.registry_path} — {n_tasks} tasks across {len(counts)} datasets")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harborforge")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    subparsers = parser.add_subparsers(dest="command")

    registry_parser = subparsers.add_parser(
        "registry", help="Generate a Harbor registry.json from a directory of task directories"
    )
    registry_parser.add_argument(
        "tasks_dir", type=Path, help="Directory of Harbor task directories"
    )
    registry_parser.add_argument("registry_path", type=Path, help="Path to write registry.json")
    registry_parser.set_defaults(func=_registry_command)

    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 1

    args.func(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
