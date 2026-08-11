"""
DataMapper — abstract base for benchmark → Harbor task directory pipelines.

Subclass and implement `iter_tasks()`. Override `setup()` to handle data
downloads or prep. Call `run()` as the standard entry point, or `map()`
directly for more control.
"""

import shutil
import stat
import threading
from abc import ABC, abstractmethod
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from .enrichment import TaskEnrichment
from .handlers.base import DatasetHandler


def _verifier_copy_lines(dest_names: list[str]) -> str:
    """Build Dockerfile COPY lines for verifier assets with top-level directory dedup."""
    copy_targets: set[str] = set()
    for dest in dest_names:
        parts = Path(dest).parts
        copy_targets.add(parts[0] if len(parts) > 1 else dest)
    return "\n".join(f"COPY {target} /verifier/{target}" for target in sorted(copy_targets))


class DataMapper(ABC):
    """
    Abstract mapper from a benchmark dataset to Harbor task directories.

    Minimal adapter implementation:
      1. Implement `iter_tasks()` to yield tasks.
      2. Optionally override `setup()` to download/prepare raw data.
      3. Call `run()` as the entry point — it handles setup, mapping, and registry.
      4. Optionally pass `enrichments` to inject extra instruction text or MCP servers per task.
    """

    def __init__(self, enrichments: list[TaskEnrichment] | None = None) -> None:
        self.enrichments: list[TaskEnrichment] = enrichments or []

    # ---------------------------------------------------------------------------
    # Public API
    # ---------------------------------------------------------------------------

    def setup(self) -> None:
        """Download or prepare raw data before mapping. No-op by default."""

    def map(self, output_dir: Path, registry_path: Path | None = None, workers: int = 1) -> int:
        """
        Write all tasks to output_dir as Harbor task directories.
        Wipes and recreates output_dir on each call.
        If registry_path is given, auto-generates a Harbor registry.json.
        workers > 1 parallelises _write_task calls (useful when enrichments make LLM calls).
        Returns the number of tasks written.
        """
        if output_dir.exists():
            shutil.rmtree(output_dir)

        tasks = list(self.iter_tasks())
        total = 0
        lock = threading.Lock()

        def _write(item: tuple) -> None:
            nonlocal total
            task_id, dir_name, handler, task_data = item
            self._write_task(output_dir / dir_name, task_id, handler, task_data)
            with lock:
                total += 1
                dataset = dir_name.split("/")[0]
                print(f"\r  ↳ {dataset} ({total}/{len(tasks)} written)", end="", flush=True)

        if workers > 1:
            with ThreadPoolExecutor(max_workers=workers) as ex:
                list(ex.map(_write, tasks))
        else:
            for item in tasks:
                _write(item)

        if total:
            print()

        if registry_path is not None:
            from harborforge.registry import generate_registry

            counts = generate_registry(output_dir, registry_path)
            n_datasets = len(counts)
            n_tasks = sum(counts.values())
            print(f"✅ {registry_path} — {n_tasks} tasks across {n_datasets} datasets")

        return total

    def run(self, output_dir: Path, registry_path: Path | None = None, workers: int = 1) -> None:
        """
        Standard entry point: setup() → map() → optional registry.
        Adapters call this from __main__.py.
        """
        self.setup()
        total = self.map(output_dir, registry_path, workers=workers)
        print(f"📊 Total tasks written: {total}")

    # ---------------------------------------------------------------------------
    # Abstract
    # ---------------------------------------------------------------------------

    @abstractmethod
    def iter_tasks(self) -> Iterator[tuple[str, str, DatasetHandler, dict[str, Any]]]:
        """
        Yield (task_id, dir_name, handler, raw_task_data) for each task.

        - task_id:   unique identifier used in task.toml name field
        - dir_name:  relative path under output_dir (e.g. 'daeval/0')
        - handler:   DatasetHandler instance for this dataset
        - raw_task_data: raw dict from the source benchmark file
        """

    # ---------------------------------------------------------------------------
    # Internal
    # ---------------------------------------------------------------------------

    def _write_task(
        self,
        task_dir: Path,
        task_id: str,
        handler: DatasetHandler,
        task_data: dict[str, Any],
    ) -> None:
        task_dir.mkdir(parents=True, exist_ok=True)

        instruction = handler.instruction(task_data)
        for enrichment in self.enrichments:
            extra = enrichment.extra_instruction(task_data)
            if extra:
                instruction += f"\n\n{extra}"
        (task_dir / "instruction.md").write_text(instruction, encoding="utf-8")

        env_dir = task_dir / "environment"
        env_dir.mkdir(exist_ok=True)

        for local_path, dest_name in handler.data_files(task_data):
            dest = env_dir / dest_name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(local_path, dest)

        (env_dir / "Dockerfile").write_text(handler.dockerfile(task_data), encoding="utf-8")

        # SEPARATE verifier: custom Dockerfile, pre-built image tag, or verifier_files assets.
        task_toml = handler.task_toml(task_id)
        verifier_df = handler.verifier_dockerfile(task_data)
        verifier_file_list = handler.verifier_files(task_data)
        image_tag = handler.verifier_image_tag(task_data)
        use_separate_verifier = (
            verifier_df is not None or image_tag is not None or bool(verifier_file_list)
        )
        if use_separate_verifier:
            task_toml += "\n[verifier.environment]\nbuild_timeout_sec = 300.0\n"

        for enrichment in self.enrichments:
            for server in enrichment.mcp_servers(task_data):
                task_toml += "\n[[environment.mcp_servers]]\n" + "".join(
                    f'{k} = "{v}"\n' for k, v in server.items()
                )

        (task_dir / "task.toml").write_text(task_toml, encoding="utf-8")

        tests_dir = task_dir / "tests"
        tests_dir.mkdir(exist_ok=True)

        dest_names: list[str] = []
        for local_path, dest_name in verifier_file_list:
            dest = tests_dir / dest_name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(local_path, dest)
            dest_names.append(dest_name)

        test_sh = tests_dir / "test.sh"
        test_sh.write_text(handler.test_sh(task_data), encoding="utf-8")
        test_sh.chmod(test_sh.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)

        if use_separate_verifier:
            if image_tag:
                base = f"FROM {image_tag}"
            elif verifier_df:
                base = verifier_df.rstrip()
            else:
                base = "FROM python:3.11-slim\n\nWORKDIR /verifier"
            copy_lines = _verifier_copy_lines(dest_names)
            extra_copies = f"\n{copy_lines}" if copy_lines else ""
            verifier_df_with_copy = (
                base
                + extra_copies
                + "\nCOPY test.sh /tests/test.sh\nRUN chmod +x /tests/test.sh\n"
            )
            (tests_dir / "Dockerfile").write_text(verifier_df_with_copy, encoding="utf-8")
