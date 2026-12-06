from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from app import schemas
from app.schemas.types import MessageType
from app.sdk.logging import logger
from app.sdk.plugin import _PluginBase

from .core import (
    BatchShareRunner,
    P115AuthError,
    P115ShareClient,
    build_copyable_summary_text,
    format_summary_chunks,
    list_strm_instances,
    normalize_cloud_path,
    resolve_cookies,
    validate_custom_password,
)
from .schemas import (
    BrowseDirData,
    BrowseDirItem,
    ClearHistoryRequest,
    CookieStatusData,
    HistoryData,
    PluginConfigModel,
    ShareRecord,
    StartTaskRequest,
    StrmInstanceOption,
    TaskProgressData,
)

HISTORY_DATA_KEY = "shared_history"


class P115BatchShare(_PluginBase):
    # 插件元数据
    plugin_name = "115网盘批量分享"
    plugin_desc = (
        "复用 115网盘STRM助手 Cookie，按可配置间隔逐个为选中网盘文件夹下的资源创建"
        "永久带密码分享，逐条推送通知并在全部完成后合并汇总发送。"
    )
    plugin_icon = "https://raw.githubusercontent.com/DDSRem-Dev/MoviePilot-Plugins/main/icons/P115StrmHelper_A.png"
    plugin_version = "1.0.0"
    plugin_author = "Maxwell-777"
    author_url = "https://github.com/Maxwell-777"
    plugin_config_prefix = "p115batchshare_"
    plugin_order = 30
    auth_level = 1

    def __init__(self, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__()
        self._config: Dict[str, Any] = PluginConfigModel().model_dump(mode="json")
        self._runner: Optional[BatchShareRunner] = None
        if config:
            self._apply_config(config)

    def _apply_config(self, config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        merged = PluginConfigModel().model_dump(mode="json")
        if isinstance(config, dict):
            for key, value in config.items():
                if key in merged and value is not None:
                    merged[key] = value
        # 规范化选中的目录路径
        raw_paths = merged.get("target_paths") or []
        if isinstance(raw_paths, str):
            raw_paths = [line.strip() for line in raw_paths.splitlines() if line.strip()]
        merged["target_paths"] = list(
            dict.fromkeys(normalize_cloud_path(str(p)) for p in raw_paths if str(p).strip())
        )
        validated = PluginConfigModel(**merged).model_dump(mode="json")
        self._config = validated
        return validated

    def _ensure_runner(self) -> BatchShareRunner:
        if self._runner is None:
            self._runner = BatchShareRunner(
                get_cookies_cb=self._resolve_active_cookies,
                get_history_cb=self._load_history,
                save_history_cb=self._save_history,
                notify_cb=self._send_notification,
                log_cb=self._log_runner_message,
            )
        return self._runner

    def _log_runner_message(self, level: str, message: str) -> None:
        tag = f"【{self.plugin_name}】{message}"
        if level == "error":
            logger.error(tag)
        elif level == "warning":
            logger.warning(tag)
        else:
            logger.info(tag)

    def _resolve_active_cookies(self):
        return resolve_cookies(
            plugin=self,
            strm_plugin_id=str(self._config.get("strm_plugin_id") or "P115StrmHelper"),
            manual_cookies=str(self._config.get("manual_cookies") or ""),
        )

    def _load_history(self) -> Dict[str, Dict[str, Any]]:
        raw = self.get_data(HISTORY_DATA_KEY)
        if isinstance(raw, dict):
            return {str(k): v for k, v in raw.items() if isinstance(v, dict)}
        return {}

    def _save_history(self, history: Dict[str, Dict[str, Any]]) -> None:
        self.save_data(HISTORY_DATA_KEY, history)

    def _send_notification(self, title: str, text: str) -> None:
        mtype = getattr(MessageType, "Plugin", None)
        self.post_message(
            mtype=mtype,
            title=title,
            text=text,
        )

    def init_plugin(self, config: Optional[Dict[str, Any]] = None) -> None:
        if config is not None:
            self._apply_config(config)
        else:
            stored = self.get_config()
            if isinstance(stored, dict):
                self._apply_config(stored)
        self._ensure_runner()

    def get_state(self) -> bool:
        return bool(self._config.get("enabled", True))

    @staticmethod
    def get_render_mode() -> Tuple[str, Optional[str]]:
        return "vue", "dist/assets"

    @staticmethod
    def get_command() -> List[Dict[str, Any]]:
        return []

    def get_service(self) -> List[Dict[str, Any]]:
        return []

    def get_form(self) -> Tuple[Optional[List[Dict[str, Any]]], Dict[str, Any]]:
        return None, dict(self._config)

    def get_page(self) -> Optional[List[Dict[str, Any]]]:
        return None

    def stop_service(self) -> None:
        if self._runner is not None and self._runner.is_running():
            self._runner.stop(wait=True, timeout=5.0)

    def get_api(self) -> List[Dict[str, Any]]:
        return [
            {
                "path": "/config",
                "endpoint": self.get_config_api,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "获取插件配置",
            },
            {
                "path": "/config",
                "endpoint": self.update_config_api,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "保存插件配置",
            },
            {
                "path": "/cookie_status",
                "endpoint": self.get_cookie_status_api,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "检查 115 Cookie 复用状态",
            },
            {
                "path": "/browse_dir",
                "endpoint": self.browse_dir_api,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "浏览 115 网盘目录",
            },
            {
                "path": "/task_status",
                "endpoint": self.get_task_status_api,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "获取批量分享任务进度",
            },
            {
                "path": "/start",
                "endpoint": self.start_task_api,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "启动批量分享任务",
            },
            {
                "path": "/stop",
                "endpoint": self.stop_task_api,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "停止批量分享任务",
            },
            {
                "path": "/history",
                "endpoint": self.get_history_api,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "获取历史分享记录",
            },
            {
                "path": "/history/clear",
                "endpoint": self.clear_history_api,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "清空或删除单条分享历史",
            },
            {
                "path": "/history/send_summary",
                "endpoint": self.resend_summary_api,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "重新发送全部历史链接汇总通知",
            },
        ]

    # -------------------- API 端点实现 --------------------

    def get_config_api(self) -> schemas.Response:
        stored = self.get_config()
        if isinstance(stored, dict):
            self._apply_config(stored)
        return schemas.Response(success=True, data=dict(self._config))

    def update_config_api(self, payload: PluginConfigModel) -> schemas.Response:
        try:
            validate_custom_password(payload.custom_password)
        except ValueError as exc:
            return schemas.Response(success=False, message=str(exc))

        updated = self._apply_config(payload.model_dump(mode="json"))
        self.update_config(updated)
        return schemas.Response(success=True, message="配置已保存", data=updated)

    def get_cookie_status_api(
        self,
        strm_plugin_id: Optional[str] = None,
        manual_cookies: Optional[str] = None,
    ) -> schemas.Response:
        instances = [StrmInstanceOption(**item) for item in list_strm_instances(self)]
        resolution = resolve_cookies(
            plugin=self,
            strm_plugin_id=(
                strm_plugin_id
                if strm_plugin_id is not None
                else str(self._config.get("strm_plugin_id") or "P115StrmHelper")
            ),
            manual_cookies=(
                manual_cookies
                if manual_cookies is not None
                else str(self._config.get("manual_cookies") or "")
            ),
        )

        if not resolution.available:
            status_data = CookieStatusData(
                available=False,
                valid=False,
                source="",
                source_label="未检测到 115 Cookie",
                message="请先在「115网盘STRM助手」配置 Cookie，或在下方填写备用 Cookie",
                strm_instances=instances,
            )
            return schemas.Response(success=True, data=status_data.model_dump(mode="json"))

        try:
            client = P115ShareClient(resolution.cookies)
            verify = client.verify_cookie()
            status_data = CookieStatusData(
                available=True,
                valid=bool(verify.get("valid")),
                source=resolution.source,
                source_label=resolution.source_label,
                user_name=str(verify.get("user_name") or ""),
                user_id=str(verify.get("user_id") or ""),
                message=str(verify.get("message") or ""),
                strm_instances=instances,
            )
        except Exception as exc:
            status_data = CookieStatusData(
                available=True,
                valid=False,
                source=resolution.source,
                source_label=resolution.source_label,
                message=f"校验 Cookie 失败：{exc}",
                strm_instances=instances,
            )
        return schemas.Response(success=True, data=status_data.model_dump(mode="json"))

    def browse_dir_api(self, path: str = "/") -> schemas.Response:
        resolution = self._resolve_active_cookies()
        if not resolution.available:
            return schemas.Response(
                success=False,
                message="未获取到 115 Cookie，请先在 115网盘STRM助手 中配置或填写备用 Cookie",
            )
        try:
            client = P115ShareClient(resolution.cookies)
            listing = client.list_children(path)
            history = self._load_history()
            items = [
                BrowseDirItem(
                    id=item["id"],
                    name=item["name"],
                    path=item["path"],
                    is_dir=item["is_dir"],
                    size=item["size"],
                    already_shared=item["id"] in history,
                )
                for item in listing["items"]
            ]
            data = BrowseDirData(
                path=listing["path"],
                cid=listing["cid"],
                parent_path=listing["parent_path"],
                items=items,
                subdir_count=listing["subdir_count"],
                file_count=listing["file_count"],
            )
            return schemas.Response(success=True, data=data.model_dump(mode="json"))
        except P115AuthError as exc:
            return schemas.Response(success=False, message=f"115 认证失效：{exc}")
        except Exception as exc:
            return schemas.Response(success=False, message=f"浏览目录失败：{exc}")

    def get_task_status_api(self) -> schemas.Response:
        progress = self._ensure_runner().get_progress()
        model = TaskProgressData(**progress)
        return schemas.Response(success=True, data=model.model_dump(mode="json"))

    def start_task_api(self, payload: Optional[StartTaskRequest] = None) -> schemas.Response:
        if not self.get_state():
            return schemas.Response(success=False, message="插件尚未启用，请先在配置中启用插件")
        run_cfg = dict(self._config)
        if payload is not None:
            if payload.target_paths is not None:
                run_cfg["target_paths"] = payload.target_paths
            if payload.skip_shared is not None:
                run_cfg["skip_shared"] = payload.skip_shared

        ok, msg = self._ensure_runner().start(run_cfg)
        return schemas.Response(
            success=ok,
            message=msg,
            data=self._ensure_runner().get_progress(),
        )

    def stop_task_api(self) -> schemas.Response:
        ok, msg = self._ensure_runner().stop(wait=False)
        return schemas.Response(
            success=ok,
            message=msg,
            data=self._ensure_runner().get_progress(),
        )

    def get_history_api(self) -> schemas.Response:
        history = self._load_history()
        records_raw = list(history.values())
        # 按分享时间倒序展示
        records_raw.sort(key=lambda r: str(r.get("shared_at") or ""), reverse=True)
        records = [ShareRecord(**r) for r in records_raw]
        data = HistoryData(
            total=len(records),
            records=records,
            summary_text=build_copyable_summary_text(records_raw),
        )
        return schemas.Response(success=True, data=data.model_dump(mode="json"))

    def clear_history_api(
        self, payload: Optional[ClearHistoryRequest] = None
    ) -> schemas.Response:
        history = self._load_history()
        if payload is not None and payload.file_id:
            removed = history.pop(str(payload.file_id), None)
            self._save_history(history)
            if removed:
                return schemas.Response(
                    success=True, message=f"已移除「{removed.get('name', '')}」的分享记录"
                )
            return schemas.Response(success=False, message="未找到对应记录")

        self._save_history({})
        return schemas.Response(success=True, message="已清空全部历史分享记录")

    def resend_summary_api(self) -> schemas.Response:
        history = self._load_history()
        records_raw = list(history.values())
        if not records_raw:
            return schemas.Response(success=False, message="当前没有可汇总的历史分享记录")
        prefix = str(self._config.get("notify_title_prefix") or "115网盘批量分享")
        chunks = format_summary_chunks(
            records=records_raw,
            failed_items=[],
            stopped=False,
            skipped_count=0,
            prefix=prefix,
        )
        for title, text in chunks:
            self._send_notification(title, text)
        return schemas.Response(
            success=True,
            message=f"已通过 MoviePilot 通知发送 {len(records_raw)} 条分享链接汇总",
        )
