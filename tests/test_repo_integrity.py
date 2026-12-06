from __future__ import annotations

import ast
import json
import re
import unittest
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


def _extract_plugin_version(init_text: str) -> str:
    match = re.search(r"plugin_version\s*=\s*['\"]([^'\"]+)['\"]", init_text)
    return match.group(1).strip() if match else ""


class TestRepoIntegrity(unittest.TestCase):
    def test_package_v3_and_plugins_directories_match(self) -> None:
        self.assertTrue(PACKAGE_FILE.is_file(), "缺少 package.v3.json")
        pkg = json.loads(PACKAGE_FILE.read_text(encoding="utf-8"))
        self.assertIsInstance(pkg, dict)
        self.assertGreater(len(pkg), 0, "package.v3.json 不能为空")

        declared_dirs = {plugin_id.lower(): plugin_id for plugin_id in pkg}
        actual_dirs = {
            p.name
            for p in PLUGINS_DIR.iterdir()
            if p.is_dir() and not p.name.startswith((".", "__"))
        }

        self.assertEqual(
            set(declared_dirs.keys()),
            actual_dirs,
            "package.v3.json 中的插件列表必须与 plugins.v3/ 目录一一对应",
        )

        for dir_name, plugin_id in declared_dirs.items():
            meta = pkg[plugin_id]
            plugin_dir = PLUGINS_DIR / dir_name
            init_file = plugin_dir / "__init__.py"
            pyproject_file = plugin_dir / "pyproject.toml"
            readme_file = plugin_dir / "README.md"

            self.assertTrue(init_file.is_file(), f"{plugin_id} 缺少 __init__.py")
            self.assertTrue(pyproject_file.is_file(), f"{plugin_id} 缺少 pyproject.toml")
            self.assertTrue(readme_file.is_file(), f"{plugin_id} 缺少独立 README.md")

            init_text = init_file.read_text(encoding="utf-8")
            self.assertRegex(
                init_text,
                rf"class\s+{re.escape(plugin_id)}\s*\(",
                f"{init_file} 中未找到插件主类 {plugin_id}",
            )

            version = str(meta.get("version") or "").strip()
            self.assertTrue(version, f"{plugin_id} 在 package.v3.json 中缺少 version")
            self.assertEqual(
                _extract_plugin_version(init_text),
                version,
                f"{plugin_id} 的 plugin_version 与 package.v3.json 不一致",
            )

            history = meta.get("history")
            self.assertIsInstance(history, dict, f"{plugin_id} 缺少 history 字段")
            top_history_key = next(iter(history.keys()), "")
            self.assertEqual(
                top_history_key,
                f"v{version}",
                f"{plugin_id} 的 history 顶层版本 ({top_history_key}) 与 version ({version}) 不一致",
            )

    def test_all_plugin_python_files_parse_cleanly(self) -> None:
        py_files = sorted(PLUGINS_DIR.rglob("*.py"))
        self.assertGreater(len(py_files), 0)
        for py_file in py_files:
            source = py_file.read_text(encoding="utf-8")
            try:
                ast.parse(source, filename=str(py_file))
            except SyntaxError as exc:
                self.fail(f"Python 语法错误: {py_file}: {exc}")

    def test_vue_frontends_have_valid_federation_dist_and_css_isolation(self) -> None:
        if not FRONTENDS_DIR.is_dir():
            return
        pkg = json.loads(PACKAGE_FILE.read_text(encoding="utf-8"))
        id_by_dir = {plugin_id.lower(): plugin_id for plugin_id in pkg}

        for fe_dir in sorted(FRONTENDS_DIR.iterdir()):
            if not fe_dir.is_dir() or fe_dir.name.startswith("."):
                continue
            self.assertIn(
                fe_dir.name,
                id_by_dir,
                f"frontend.v3/{fe_dir.name} 未对应任何已注册的后端插件",
            )
            plugin_id = id_by_dir[fe_dir.name]
            self.assertTrue(
                pkg[plugin_id].get("release") is True,
                f"含 Vue 远程组件的插件 {plugin_id} 必须在 package.v3.json 中设置 release: true",
            )

            assets_dir = PLUGINS_DIR / fe_dir.name / "dist" / "assets"
            self.assertTrue(
                (assets_dir / "remoteEntry.js").is_file(),
                f"{plugin_id} 缺少前端编译产物 {assets_dir / 'remoteEntry.js'}",
            )
            for css_file in assets_dir.glob("*.css"):
                content = css_file.read_text(encoding="utf-8")
                self.assertIsNone(
                    FORBIDDEN_CSS_SELECTOR.search(content),
                    f"{css_file} 检测到未隔离的 .v-/.mdi- 样式规则",
                )

    def test_no_accidental_secrets_or_local_paths_in_plugins(self) -> None:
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
                content = file_path.read_text(encoding="utf-8", errors="ignore")
                for label, pattern in SECRET_PATTERNS:
                    self.assertIsNone(
                        pattern.search(content),
                        f"{file_path.relative_to(REPO_ROOT)} 命中敏感信息规则 ({label})",
                    )


if __name__ == "__main__":
    unittest.main()
