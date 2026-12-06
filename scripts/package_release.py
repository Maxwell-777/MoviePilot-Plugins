#!/usr/bin/env python3
"""打包单个 MoviePilot v3 插件为标准 Release 资产 (.tar.gz / .zip / .sha256)。"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGINS_DIR = REPO_ROOT / "plugins.v3"
FRONTENDS_DIR = REPO_ROOT / "frontend.v3"
PACKAGE_FILE = REPO_ROOT / "package.v3.json"
EXCLUDED_NAMES = {"__pycache__", ".DS_Store"}


def _should_exclude(path: Path) -> bool:
    if any(part in EXCLUDED_NAMES for part in path.parts):
        return True
    return path.suffix in {".pyc", ".pyo"}


def _write_sha256(archive_path: Path) -> Path:
    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    sha_path = archive_path.with_name(archive_path.name + ".sha256")
    sha_path.write_text(f"{digest}  {archive_path.name}\n", encoding="utf-8")
    return sha_path


def main() -> int:
    parser = argparse.ArgumentParser(description="打包 MoviePilot v3 插件 Release 资产")
    parser.add_argument("plugin_id", help="插件类名（如 P115BatchShare）")
    parser.add_argument(
        "--out-dir",
        default=str(REPO_ROOT / ".release-dist"),
        help="输出目录（默认 .release-dist）",
    )
    parser.add_argument(
        "--build-frontend",
        action="store_true",
        help="若存在对应 frontend.v3/<id> 目录，先执行 npm run build",
    )
    args = parser.parse_args()

    pkg = json.loads(PACKAGE_FILE.read_text(encoding="utf-8"))
    plugin_id = args.plugin_id
    if plugin_id not in pkg:
        print(f"[ERROR] package.v3.json 中未找到插件: {plugin_id}", file=sys.stderr)
        return 1

    meta = pkg[plugin_id]
    version = str(meta["version"]).strip()
    dir_name = plugin_id.lower()
    src_dir = PLUGINS_DIR / dir_name
    if not src_dir.is_dir():
        print(f"[ERROR] 插件目录不存在: {src_dir}", file=sys.stderr)
        return 1

    fe_dir = FRONTENDS_DIR / dir_name
    if args.build_frontend and fe_dir.is_dir():
        subprocess.run(["npm", "run", "build"], cwd=str(fe_dir), check=True)

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    archive_base = f"{dir_name}_v{version}"
    tar_path = out_dir / f"{archive_base}.tar.gz"
    zip_path = out_dir / f"{archive_base}.zip"

    files = sorted(
        p for p in src_dir.rglob("*") if p.is_file() and not _should_exclude(p.relative_to(PLUGINS_DIR))
    )

    with tarfile.open(tar_path, "w:gz") as tf:
        for file_path in files:
            arcname = file_path.relative_to(PLUGINS_DIR).as_posix()
            tf.add(file_path, arcname=arcname)

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in files:
            arcname = file_path.relative_to(PLUGINS_DIR).as_posix()
            zf.write(file_path, arcname=arcname)

    tar_sha = _write_sha256(tar_path)
    zip_sha = _write_sha256(zip_path)

    notes = (meta.get("history") or {}).get(f"v{version}", f"{meta.get('name', plugin_id)} v{version}")
    result = {
        "plugin_id": plugin_id,
        "name": meta.get("name", plugin_id),
        "version": version,
        "tag_name": f"{plugin_id}_v{version}",
        "title": f"{meta.get('name', plugin_id)} v{version}",
        "notes": notes,
        "assets": [str(tar_path), str(tar_sha), str(zip_path), str(zip_sha)],
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
