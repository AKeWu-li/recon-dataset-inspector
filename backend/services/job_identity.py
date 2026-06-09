import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict, List

from backend.config import PIPELINE_VERSION, RECOVERY_BATCH_SIZE
from backend.utils.path_utils import resolve_project_path


IMAGE_SUFFIXES = {
    ".bmp",
    ".jpeg",
    ".jpg",
    ".png",
    ".tif",
    ".tiff",
    ".webp",
}


def normalize_job_path(path_str: str) -> str:
    path = resolve_project_path(path_str)
    return os.path.normcase(str(path.resolve()))


def collect_image_manifest(input_path_str: str) -> List[Dict[str, Any]]:
    input_path = resolve_project_path(input_path_str)

    if not input_path.exists() or not input_path.is_dir():
        return []

    entries = []

    for item in input_path.iterdir():
        if not item.is_file():
            continue

        if item.suffix.lower() not in IMAGE_SUFFIXES:
            continue

        stat = item.stat()
        relative_path = item.relative_to(input_path).as_posix()

        entries.append(
            {
                "relative_path": relative_path,
                "size": stat.st_size,
                "mtime_ns": stat.st_mtime_ns,
            }
        )

    return sorted(
        entries,
        key=lambda entry: entry["relative_path"].casefold(),
    )


def build_fingerprint_payload(
    input_path: str,
    output_path: str,
    blur_threshold: float,
    batch_size: int = RECOVERY_BATCH_SIZE,
    pipeline_version: str = PIPELINE_VERSION,
) -> Dict[str, Any]:
    return {
        "pipeline_version": pipeline_version,
        "normalized_input_path": normalize_job_path(input_path),
        "normalized_output_path": normalize_job_path(output_path),
        "blur_threshold": blur_threshold,
        "batch_size": batch_size,
        "image_manifest": collect_image_manifest(input_path),
    }


def compute_input_fingerprint(payload: Dict[str, Any]) -> str:
    canonical_json = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    )

    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
