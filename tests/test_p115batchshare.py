from __future__ import annotations

import json
import re
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_DIR = REPO_ROOT / "plugins.v3" / "p115batchshare"
sys.path.insert(0, str(PLUGIN_DIR))

from core.cookie_provider import (  # noqa: E402
    CookieResolution,
    list_strm_instances,
    resolve_cookies,
)
from core.p115_api import (  # noqa: E402
    P115AuthError,
    P115ShareClient,
    build_share_url,
    extract_uid_from_cookie,
    normalize_cloud_path,
    validate_custom_password,
)
from core.share_runner import (  # noqa: E402
    BatchShareRunner,
    format_summary_chunks,
)


class FakeP115Client:
    def __init__(
        self,
        cookies: str,
        dir_map: Dict[str, str],
        files_map: Dict[str, List[Dict[str, Any]]],
        *,
        fail_auth_on_share_idx: int = -1,
        omit_receive_code: bool = False,
        reject_non_custom_receive_code: bool = False,
    ) -> None:
        self.cookies = cookies
        self.user_id = extract_uid_from_cookie(cookies) or "10001"
        self.dir_map = dir_map
        self.files_map = files_map
        self.fail_auth_on_share_idx = fail_auth_on_share_idx
        self.omit_receive_code = omit_receive_code
        self.reject_non_custom_receive_code = reject_non_custom_receive_code

        self.share_send_calls: List[Dict[str, Any]] = []
        self.share_update_calls: List[Dict[str, Any]] = []

    def user_my_info(self) -> Dict[str, Any]:
        return {
            "state": True,
            "data": {"uid": self.user_id, "uname": "test_115_user"},
        }

    def fs_dir_getid(self, path: str) -> Dict[str, Any]:
        cid = self.dir_map.get(path)
        if cid is None:
            return {"state": False, "id": 0, "error": "目录不存在"}
        return {"state": True, "id": cid}

    def fs_files(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        cid = str(payload.get("cid", "0"))
        offset = int(payload.get("offset", 0))
        limit = int(payload.get("limit", 1150))
        all_items = self.files_map.get(cid, [])
        sliced = all_items[offset : offset + limit]
        return {"state": True, "count": len(all_items), "data": sliced}

    def share_send(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        idx = len(self.share_send_calls) + 1
        self.share_send_calls.append(dict(payload))
        if idx == self.fail_auth_on_share_idx:
            return {"state": False, "errno": 99, "error": "请重新登录"}
        share_code = f"sc{idx:04d}"
        data: Dict[str, Any] = {
            "share_code": share_code,
            "share_url": f"https://115cdn.com/s/{share_code}",
            "share_title": f"title_{idx}",
        }
        if not self.omit_receive_code:
            data["receive_code"] = f"r{idx:03d}"
            data["share_url"] = f"https://115cdn.com/s/{share_code}?password=r{idx:03d}"
        return {"state": True, "data": data}

    def share_update(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        self.share_update_calls.append(dict(payload))
        if (
            self.reject_non_custom_receive_code
            and payload.get("is_custom_code") == 0
            and "receive_code" in payload
        ):
            return {"state": False, "error": "提取码未变更"}
        return {"state": True}


class FakePluginHost:
    def __init__(
        self,
        configs: Dict[str, Dict[str, Any]],
        clone_rows: List[Any] = None,
        legacy_configs: Dict[str, Dict[str, Any]] = None,
    ) -> None:
        self._configs = configs
        self._plugininstance = SimpleNamespace(
            list_by_source=lambda source_id: list(clone_rows or [])
            if source_id == "P115StrmHelper"
            else []
        )
        self.systemconfig = SimpleNamespace(
            get=lambda key: (legacy_configs or {}).get(key)
        )

    def get_config(self, plugin_id: str = None) -> Any:
        return self._configs.get(plugin_id or "P115BatchShare")


class TestCookieProvider(unittest.TestCase):
    def test_manual_cookie_has_highest_priority(self) -> None:
        host = FakePluginHost({"P115StrmHelper": {"cookies": "UID=1_a; CID=b; SEID=c"}})
        res = resolve_cookies(host, manual_cookies="UID=9_x; CID=y; SEID=z")
        self.assertTrue(res.available)
        self.assertEqual(res.source, "manual")
        self.assertEqual(res.cookies, "UID=9_x; CID=y; SEID=z")

    def test_reuse_primary_p115strmhelper_cookie(self) -> None:
        host = FakePluginHost({"P115StrmHelper": {"cookies": "UID=123_a; CID=b; SEID=c"}})
        res = resolve_cookies(host)
        self.assertTrue(res.available)
        self.assertEqual(res.source, "P115StrmHelper")
        self.assertEqual(res.cookies, "UID=123_a; CID=b; SEID=c")

    def test_fallback_to_enabled_virtual_clone(self) -> None:
        clones = [
            SimpleNamespace(
                instance_id="P115StrmHelper_2",
                name="STRM 助手分身2",
                is_enabled=False,
                config_data={"cookies": "UID=222_a; CID=b; SEID=c"},
            ),
            SimpleNamespace(
                instance_id="P115StrmHelper_1",
                name="STRM 助手分身1",
                is_enabled=True,
                config_data={"cookies": "UID=111_a; CID=b; SEID=c"},
            ),
        ]
        host = FakePluginHost({}, clone_rows=clones)
        res = resolve_cookies(host)
        self.assertEqual(res.source, "P115StrmHelper_1")
        self.assertEqual(res.cookies, "UID=111_a; CID=b; SEID=c")

        instances = list_strm_instances(host)
        self.assertEqual(len(instances), 2)

    def test_legacy_v2_systemconfig_fallback(self) -> None:
        host = FakePluginHost(
            {},
            legacy_configs={"plugin.P115StrmHelper": {"cookies": "UID=888_a; CID=b; SEID=c"}},
        )
        res = resolve_cookies(host)
        self.assertTrue(res.available)
        self.assertEqual(res.source, "plugin.P115StrmHelper")


class TestP115Api(unittest.TestCase):
    def test_helpers(self) -> None:
        self.assertEqual(normalize_cloud_path("Media/Shows/"), "/Media/Shows")
        self.assertEqual(normalize_cloud_path("/"), "/")
        self.assertEqual(validate_custom_password(" ab12 "), "ab12")
        self.assertEqual(validate_custom_password(""), "")
        with self.assertRaises(ValueError):
            validate_custom_password("123")
        with self.assertRaises(ValueError):
            validate_custom_password("a_12")
        self.assertEqual(
            build_share_url("abc", "z9x8", "https://115cdn.com/s/abc?password=old1"),
            "https://115cdn.com/s/abc?password=z9x8",
        )
        self.assertEqual(
            build_share_url("abc", "z9x8", ""),
            "https://115cdn.com/s/abc?password=z9x8",
        )

    def test_permanent_share_default_and_custom_password(self) -> None:
        fake = FakeP115Client("UID=777_a; CID=b; SEID=c", {}, {})
        client = P115ShareClient(
            "UID=777_a; CID=b; SEID=c", client_factory=lambda _: fake
        )

        # 默认使用 115 随机提取码 + 永久有效
        res1 = client.create_permanent_share("1001", custom_password="")
        self.assertEqual(res1["share_code"], "sc0001")
        self.assertEqual(res1["receive_code"], "r001")
        self.assertEqual(res1["share_url"], "https://115cdn.com/s/sc0001?password=r001")
        self.assertEqual(fake.share_send_calls[0]["user_id"], "777")
        self.assertEqual(fake.share_send_calls[0]["file_ids"], "1001")
        self.assertEqual(fake.share_update_calls[0]["share_duration"], -1)
        self.assertEqual(fake.share_update_calls[0]["is_custom_code"], 0)

        # 自定义 4 位提取码
        res2 = client.create_permanent_share("1002", custom_password="mpv3")
        self.assertEqual(res2["receive_code"], "mpv3")
        self.assertEqual(res2["share_url"], "https://115cdn.com/s/sc0002?password=mpv3")
        self.assertEqual(fake.share_update_calls[1]["share_duration"], -1)
        self.assertEqual(fake.share_update_calls[1]["receive_code"], "mpv3")
        self.assertEqual(fake.share_update_calls[1]["is_custom_code"], 1)

    def test_permanent_share_when_send_omits_receive_code(self) -> None:
        fake = FakeP115Client("UID=777_a; CID=b; SEID=c", {}, {}, omit_receive_code=True)
        client = P115ShareClient(
            "UID=777_a; CID=b; SEID=c", client_factory=lambda _: fake
        )
        res = client.create_permanent_share("2001")
        self.assertRegex(res["receive_code"], r"^[A-Za-z0-9]{4}$")
        self.assertIn(f"password={res['receive_code']}", res["share_url"])
        self.assertEqual(fake.share_update_calls[0]["is_custom_code"], 1)
        self.assertEqual(fake.share_update_calls[0]["share_duration"], -1)

    def test_permanent_share_fallback_duration_only(self) -> None:
        fake = FakeP115Client(
            "UID=777_a; CID=b; SEID=c",
            {},
            {},
            reject_non_custom_receive_code=True,
        )
        client = P115ShareClient(
            "UID=777_a; CID=b; SEID=c", client_factory=lambda _: fake
        )
        res = client.create_permanent_share("3001")
        self.assertEqual(res["receive_code"], "r001")
        self.assertEqual(len(fake.share_update_calls), 2)
        self.assertEqual(fake.share_update_calls[1]["share_duration"], -1)
        self.assertNotIn("receive_code", fake.share_update_calls[1])


class TestBatchShareRunner(unittest.TestCase):
    def _build_three_media_folders_client(self, **kwargs: Any) -> FakeP115Client:
        dir_map = {"/Media/Shows": "900"}
        files_map = {
            "900": [
                {"cid": "901", "pid": "900", "n": "Example Show A (2024) [tmdbid=10001]"},
                {"cid": "902", "pid": "900", "n": "Example Show B (2025) [tmdbid=10002]"},
                {"cid": "903", "pid": "900", "n": "Example Show C (2026) [tmdbid=10003]"},
                {"fid": "999", "cid": "900", "n": "readme.txt", "s": 128},
            ]
        }
        return FakeP115Client("UID=555_a; CID=b; SEID=c", dir_map, files_map, **kwargs)

    def test_three_folders_share_notifications_and_dedup(self) -> None:
        fake_client = self._build_three_media_folders_client()
        history_store: Dict[str, Dict[str, Any]] = {}
        notifications: List[Dict[str, str]] = []

        runner = BatchShareRunner(
            get_cookies_cb=lambda: CookieResolution(
                cookies="UID=555_a; CID=b; SEID=c",
                source="P115StrmHelper",
                source_label="复用 115网盘STRM助手 (P115StrmHelper)",
            ),
            get_history_cb=lambda: dict(history_store),
            save_history_cb=lambda data: history_store.update(data),
            notify_cb=lambda title, text: notifications.append(
                {"title": title, "text": text}
            ),
            client_factory=lambda _: fake_client,
            retry_delay_seconds=0.01,
        )

        # 间隔设为 0.0005 分钟 (~0.03s)，验证 3 个资源间等待 2 次且第 3 个不空等
        ok, _ = runner.start(
            {
                "target_paths": ["/Media/Shows"],
                "interval_minutes": 0.0005,
                "custom_password": "",
                "include_files": False,
                "skip_shared": True,
                "notify_each": True,
                "notify_summary": True,
            }
        )
        self.assertTrue(ok)
        while runner.is_running():
            time.sleep(0.01)

        progress = runner.get_progress()
        self.assertEqual(progress["status"], "completed")
        self.assertEqual(progress["total"], 3)
        self.assertEqual(progress["succeeded"], 3)
        self.assertEqual(progress["failed"], 0)
        self.assertEqual(len(fake_client.share_send_calls), 3)
        self.assertEqual(len(fake_client.share_update_calls), 3)
        self.assertTrue(
            all(call["share_duration"] == -1 for call in fake_client.share_update_calls)
        )

        # 3 条单条通知 + 1 条合并汇总通知 = 4 条
        self.assertEqual(len(notifications), 4)
        self.assertIn("(1/3)", notifications[0]["title"])
        self.assertIn("Example Show A", notifications[0]["text"])
        self.assertIn("(2/3)", notifications[1]["title"])
        self.assertIn("(3/3)", notifications[2]["title"])
        self.assertIn("全部分享完成汇总", notifications[3]["title"])
        self.assertIn("Example Show A", notifications[3]["text"])
        self.assertIn("Example Show B", notifications[3]["text"])
        self.assertIn("Example Show C", notifications[3]["text"])

        # 第二次运行开启 skip_shared=True，应全部跳过且不再调用 115 分享接口
        ok2, _ = runner.start(
            {
                "target_paths": ["/Media/Shows"],
                "interval_minutes": 3,
                "skip_shared": True,
                "notify_each": True,
                "notify_summary": True,
            }
        )
        self.assertTrue(ok2)
        while runner.is_running():
            time.sleep(0.01)

        progress2 = runner.get_progress()
        self.assertEqual(progress2["status"], "completed")
        self.assertEqual(progress2["skipped"], 3)
        self.assertEqual(progress2["succeeded"], 0)
        self.assertEqual(len(fake_client.share_send_calls), 3)

    def test_interruptible_stop_during_interval_wait(self) -> None:
        fake_client = self._build_three_media_folders_client()
        history_store: Dict[str, Dict[str, Any]] = {}
        notifications: List[Dict[str, str]] = []

        runner = BatchShareRunner(
            get_cookies_cb=lambda: CookieResolution(
                cookies="UID=555_a; CID=b; SEID=c",
                source="P115StrmHelper",
                source_label="复用 115网盘STRM助手",
            ),
            get_history_cb=lambda: dict(history_store),
            save_history_cb=lambda data: history_store.update(data),
            notify_cb=lambda title, text: notifications.append(
                {"title": title, "text": text}
            ),
            client_factory=lambda _: fake_client,
        )

        # 使用 3 分钟真实间隔，验证第 1 个分享完进入等待后可被立即打断
        runner.start(
            {
                "target_paths": ["/Media/Shows"],
                "interval_minutes": 3.0,
                "skip_shared": True,
                "notify_each": True,
                "notify_summary": True,
            }
        )
        deadline = time.time() + 2.0
        while runner.get_progress()["succeeded"] < 1 and time.time() < deadline:
            time.sleep(0.01)

        t0 = time.time()
        ok, _ = runner.stop(wait=True, timeout=2.0)
        elapsed = time.time() - t0
        self.assertTrue(ok)
        self.assertLess(elapsed, 1.0)

        progress = runner.get_progress()
        self.assertEqual(progress["status"], "stopped")
        self.assertEqual(progress["succeeded"], 1)
        self.assertEqual(len(fake_client.share_send_calls), 1)
        # 1 条单条通知 + 1 条部分汇总通知
        self.assertEqual(len(notifications), 2)
        self.assertIn("任务已停止", notifications[1]["title"])

    def test_auth_error_aborts_immediately(self) -> None:
        fake_client = self._build_three_media_folders_client(fail_auth_on_share_idx=2)
        history_store: Dict[str, Dict[str, Any]] = {}
        notifications: List[Dict[str, str]] = []

        runner = BatchShareRunner(
            get_cookies_cb=lambda: CookieResolution(
                cookies="UID=555_a; CID=b; SEID=c",
                source="P115StrmHelper",
                source_label="复用 115网盘STRM助手",
            ),
            get_history_cb=lambda: dict(history_store),
            save_history_cb=lambda data: history_store.update(data),
            notify_cb=lambda title, text: notifications.append(
                {"title": title, "text": text}
            ),
            client_factory=lambda _: fake_client,
            retry_delay_seconds=0.01,
        )

        runner.start(
            {
                "target_paths": ["/Media/Shows"],
                "interval_minutes": 0.0,
                "skip_shared": True,
                "notify_each": True,
                "notify_summary": True,
            }
        )
        while runner.is_running():
            time.sleep(0.01)

        progress = runner.get_progress()
        self.assertEqual(progress["status"], "failed")
        self.assertEqual(progress["succeeded"], 1)
        self.assertEqual(len(fake_client.share_send_calls), 2)
        self.assertIn("Cookie 失效", notifications[-1]["title"])

    def test_summary_chunking_for_long_messages(self) -> None:
        records = [
            {
                "name": f"测试媒体文件夹_{i:02d}",
                "parent_path": "/Media/Shows",
                "share_url": f"https://115cdn.com/s/code{i:04d}?password=ab12",
                "receive_code": "ab12",
            }
            for i in range(1, 26)
        ]
        chunks = format_summary_chunks(records, [], max_chars=400)
        self.assertGreater(len(chunks), 2)
        for title, body in chunks:
            self.assertIn("全部分享完成汇总", title)
            self.assertLessEqual(len(body), 500)


class TestPackagingAndFederationBundle(unittest.TestCase):
    def test_package_v3_json_matches_plugin_metadata(self) -> None:
        pkg = json.loads((REPO_ROOT / "package.v3.json").read_text(encoding="utf-8"))
        self.assertIn("P115BatchShare", pkg)
        meta = pkg["P115BatchShare"]
        self.assertTrue(meta["release"])
        self.assertEqual(meta["version"], "1.0.2")
        self.assertIn("v1.0.2", meta["history"])

        init_src = (PLUGIN_DIR / "__init__.py").read_text(encoding="utf-8")
        self.assertIn('class P115BatchShare(_PluginBase):', init_src)
        self.assertIn('plugin_version = "1.0.2"', init_src)
        self.assertIn('return "vue", "dist/assets"', init_src)
        self.assertNotIn("from __future__ import annotations", init_src)
        self.assertNotIn("-> schemas.Response", init_src)

        models_src = (PLUGIN_DIR / "schemas" / "models.py").read_text(encoding="utf-8")
        self.assertNotIn("from __future__ import annotations", models_src)

    def test_federation_bundle_and_css_isolation(self) -> None:
        assets_dir = PLUGIN_DIR / "dist" / "assets"
        remote_entry = assets_dir / "remoteEntry.js"
        self.assertTrue(remote_entry.is_file(), "缺少编译后的 dist/assets/remoteEntry.js")
        remote_src = remote_entry.read_text(encoding="utf-8")
        self.assertIn("./Config", remote_src)
        self.assertIn("./Page", remote_src)

        css_files = list(assets_dir.glob("*.css"))
        self.assertGreater(len(css_files), 0)
        forbidden = re.compile(r"(^|[\s>+~,(])\.(v|mdi)-")
        for css_file in css_files:
            content = css_file.read_text(encoding="utf-8")
            self.assertIsNone(
                forbidden.search(content),
                f"{css_file.name} 检测到未隔离的宿主 Vuetify/MDI CSS 选择器",
            )


if __name__ == "__main__":
    unittest.main()
