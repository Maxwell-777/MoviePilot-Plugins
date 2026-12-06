#!/usr/bin/env python3
"""MoviePilot v3 多插件仓库规范校验工具。"""

from __future__ import annotations

import json
import py_compile
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGINS_DIR = REPO_ROOT / "plugins.v3"
FRONTENDS_DIR = REPO_ROOT / "frontend.v3"
PACKAGE_FILE = REPO_ROOT / "package.v3.json"

FORBIDDEN_CSS_SELECTOR = re.compile(r"(^|[\s>+~,(])\.(v|mdi)-")
SECRET_PATTERNS = [
    ("local_path", re.compile(r"(/Users/[^/\s\"']+|/home/[^/\s\"']+|[A-Z]:\\Users\\[^\\\s\"']+)")),
    ("token", re.compile(r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,})")),
    ("real_115_cookie", re.compile(r"UID=\d{6,}_[A-Za-z0-9]+;.*SEID=[A-Za-z0-9]{16,}")),
]


def main() -> int:
    errors: list[str] = []

    if not PACKAGE_FILE.is_file():
        print("[ERROR] 缺少 package.v3.json", file=sys.stderr)
        return 1

    try:
        pkg = json.loads(PACKAGE_FILE.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[ERROR] package.v3.json 解析失败: {exc}", file=sys.stderr)
        return 1

    declared_dirs = {pid.lower(): pid for pid in pkg}
    actual_dirs = {
        p.name
        for p in PLUGINS_DIR.iterdir()
        if p.is_dir() and not p.name.startswith((".", "__"))
    }

    for missing in sorted(set(declared_dirs) - actual_dirs):
        errors.append(f"package.v3.json 声明了 {declared_dirs[missing]}，但缺少目录 plugins.v3/{missing}/")
    for extra in sorted(actual_dirs - set(declared_dirs)):
        errors.append(f"plugins.v3/{extra}/ 未在 package.v3.json 中登记")

    print(f"Checking {len(declared_dirs)} plugin(s) in package.v3.json:")
    for dir_name, plugin_id in sorted(declared_dirs.items()):
        meta = pkg[plugin_id]
        plugin_dir = PLUGINS_DIR / dir_name
        has_fe = (FRONTENDS_DIR / dir_name).is_dir()
        version = str(meta.get("version") or "").strip()
        mode = "vue" if has_fe else "vuetify"
        rel_flag = "release" if meta.get("release") else "branch"
        print(f"  - {plugin_id} v{version} ({mode}, {rel_flag})")

        for required in ("__init__.py", "pyproject.toml", "README.md"):
            if not (plugin_dir / required).is_file():
                errors.append(f"{plugin_id}: 缺少必要文件 plugins.v3/{dir_name}/{required}")

        init_file = plugin_dir / "__init__.py"
        if init_file.is_file():
            init_text = init_file.read_text(encoding="utf-8")
            if not re.search(rf"class\s+{re.escape(plugin_id)}\s*\(", init_text):
                errors.append(f"{plugin_id}: __init__.py 中未定义主类 {plugin_id}")
            m = re.search(r"plugin_version\s*=\s*['\"]([^'\"]+)['\"]", init_text)
            code_ver = m.group(1).strip() if m else ""
            if code_ver != version:
                errors.append(
                    f"{plugin_id}: plugin_version ({code_ver}) 与 package.v3.json ({version}) 不一致"
                )

        history = meta.get("history")
        if not isinstance(history, dict) or not history:
            errors.append(f"{plugin_id}: package.v3.json 缺少 history")
        else:
            top_ver = next(iter(history.keys()))
            if top_ver != f"v{version}":
                errors.append(f"{plugin_id}: history 顶层版本 ({top_ver}) 与 version (v{version}) 不一致")

        for py_file in sorted(plugin_dir.rglob("*.py")):
            try:
                py_compile.compile(str(py_file), doraise=True)
            except py_compile.PyCompileError as exc:
                errors.append(f"语法编译失败 {py_file.relative_to(REPO_ROOT)}: {exc}")

        if has_fe:
            if meta.get("release") is not True:
                errors.append(f"{plugin_id}: 含 Vue 前端但 package.v3.json 未设置 release: true")
            assets_dir = plugin_dir / "dist" / "assets"
            if not (assets_dir / "remoteEntry.js").is_file():
                errors.append(f"{plugin_id}: 缺少前端编译产物 {assets_dir.relative_to(REPO_ROOT)}/remoteEntry.js")
            else:
                for css_file in assets_dir.glob("*.css"):
                    if FORBIDDEN_CSS_SELECTOR.search(css_file.read_text(encoding="utf-8")):
                        errors.append(f"{plugin_id}: {css_file.name} 包含未隔离的 .v-/.mdi- 规则")

    # 敏感信息与本机路径防线扫描
    scan_roots = [PLUGINS_DIR, FRONTENDS_DIR, PACKAGE_FILE, REPO_ROOT / "README.md"]
    text_exts = {".py", ".vue", ".js", ".ts", ".json", ".toml", ".md", ".css", ".html", ".yml", ".yaml"}
    for root in scan_roots:
        if not root.exists():
            continue
        files = [root] if root.is_file() else [
            p for p in root.rglob("*")
            if p.is_file()
            and p.suffix.lower() in text_exts
            and "node_modules" not in p.parts
            and "__pycache__" not in p.parts
        ]
        for file_path in files:
            text = file_path.read_text(encoding="utf-8", errors="ignore")
            for label, pat in SECRET_PATTERNS:
                if pat.search(text):
                    errors.append(f"隐私/安全检查失败 ({label}): {file_path.relative_to(REPO_ROOT)}")

    if errors:
        print("\nValidation FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  ✗ {err}", file=sys.stderr)
        return 1

    print("Validation PASSED: all plugins, metadata, syntax, CSS isolation, and privacy checks OK.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
