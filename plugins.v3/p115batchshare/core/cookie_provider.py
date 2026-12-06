from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

STRM_SOURCE_PLUGIN_ID = "P115StrmHelper"


@dataclass
class CookieResolution:
    cookies: str = ""
    source: str = ""
    source_label: str = ""

    @property
    def available(self) -> bool:
        return bool(self.cookies)


def _extract_cookie_from_config(cfg: Any) -> str:
    if not isinstance(cfg, dict):
        return ""
    for key in ("cookies", "cookie"):
        val = cfg.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _get_plugin_instance_oper(plugin: Any) -> Any:
    oper = getattr(plugin, "_plugininstance", None)
    if oper is not None:
        return oper
    try:
        from app.db.oper.plugininstance import PluginInstanceOper  # type: ignore

        return PluginInstanceOper()
    except Exception:
        return None


def list_strm_instances(plugin: Any) -> List[Dict[str, Any]]:
    """
    列举系统中已安装的 115网盘STRM助手（P115StrmHelper）主实例及其 v3 虚拟分身。
    """
    instances: List[Dict[str, Any]] = []
    seen_ids = set()

    oper = _get_plugin_instance_oper(plugin)
    if oper is not None and hasattr(oper, "list_by_source"):
        try:
            rows = oper.list_by_source(STRM_SOURCE_PLUGIN_ID) or []
            for row in rows:
                instance_id = getattr(row, "instance_id", None) or (
                    row.get("instance_id") if isinstance(row, dict) else None
                )
                if not instance_id or instance_id in seen_ids:
                    continue
                seen_ids.add(instance_id)
                config_data = getattr(row, "config_data", None)
                if config_data is None and isinstance(row, dict):
                    config_data = row.get("config_data")
                is_enabled = bool(
                    getattr(row, "is_enabled", True)
                    if not isinstance(row, dict)
                    else row.get("is_enabled", True)
                )
                display_name = (
                    getattr(row, "name", None)
                    or (row.get("name") if isinstance(row, dict) else None)
                    or f"115网盘STRM助手 ({instance_id})"
                )
                instances.append(
                    {
                        "instance_id": str(instance_id),
                        "name": str(display_name),
                        "is_enabled": is_enabled,
                        "has_cookie": bool(_extract_cookie_from_config(config_data)),
                    }
                )
        except Exception:
            pass

    if STRM_SOURCE_PLUGIN_ID not in seen_ids:
        try:
            primary_cfg = plugin.get_config(STRM_SOURCE_PLUGIN_ID)
        except Exception:
            primary_cfg = None
        if isinstance(primary_cfg, dict) and primary_cfg:
            instances.insert(
                0,
                {
                    "instance_id": STRM_SOURCE_PLUGIN_ID,
                    "name": "115网盘STRM助手 (P115StrmHelper)",
                    "is_enabled": bool(primary_cfg.get("enabled", True)),
                    "has_cookie": bool(_extract_cookie_from_config(primary_cfg)),
                },
            )

    return instances


def resolve_cookies(
    plugin: Any,
    strm_plugin_id: str = STRM_SOURCE_PLUGIN_ID,
    manual_cookies: str = "",
) -> CookieResolution:
    """
    按优先级获取 115 Cookie：
    1. 插件配置中的手动备用 Cookie（若显式填写）
    2. 指定的 P115StrmHelper 实例配置（MoviePilot v3 PluginInstanceOper）
    3. 其他已安装/已启用的 P115StrmHelper 虚拟分身实例
    4. 兼容旧数据：SystemConfigOper 中的 plugin.P115StrmHelper
    """
    manual = (manual_cookies or "").strip()
    if manual:
        return CookieResolution(
            cookies=manual,
            source="manual",
            source_label="手动配置的备用 Cookie",
        )

    target_id = (strm_plugin_id or STRM_SOURCE_PLUGIN_ID).strip() or STRM_SOURCE_PLUGIN_ID

    # 1. 直接按目标插件实例 ID 读取（v3 _PluginBase.get_config）
    try:
        cfg = plugin.get_config(target_id)
        cookies = _extract_cookie_from_config(cfg)
        if cookies:
            return CookieResolution(
                cookies=cookies,
                source=target_id,
                source_label=f"复用 115网盘STRM助手 ({target_id})",
            )
    except Exception:
        pass

    # 2. 扫描 P115StrmHelper 的全部 v3 实例（兼容虚拟分身）
    oper = _get_plugin_instance_oper(plugin)
    if oper is not None and hasattr(oper, "list_by_source"):
        try:
            rows = oper.list_by_source(STRM_SOURCE_PLUGIN_ID) or []
            # 优先已启用实例
            sorted_rows = sorted(
                rows,
                key=lambda r: 0
                if (
                    getattr(r, "is_enabled", True)
                    if not isinstance(r, dict)
                    else r.get("is_enabled", True)
                )
                else 1,
            )
            for row in sorted_rows:
                instance_id = getattr(row, "instance_id", None) or (
                    row.get("instance_id") if isinstance(row, dict) else ""
                )
                config_data = getattr(row, "config_data", None)
                if config_data is None and isinstance(row, dict):
                    config_data = row.get("config_data")
                cookies = _extract_cookie_from_config(config_data)
                if cookies:
                    inst = str(instance_id or STRM_SOURCE_PLUGIN_ID)
                    return CookieResolution(
                        cookies=cookies,
                        source=inst,
                        source_label=f"复用 115网盘STRM助手 ({inst})",
                    )
        except Exception:
            pass

    # 3. 兼容 v2 迁移数据兜底（只读）
    sys_cfg = getattr(plugin, "systemconfig", None)
    if sys_cfg is not None and hasattr(sys_cfg, "get"):
        for legacy_key in (f"plugin.{target_id}", f"plugin.{STRM_SOURCE_PLUGIN_ID}"):
            try:
                legacy_cfg = sys_cfg.get(legacy_key)
                cookies = _extract_cookie_from_config(legacy_cfg)
                if cookies:
                    return CookieResolution(
                        cookies=cookies,
                        source=legacy_key,
                        source_label=f"复用系统配置 ({legacy_key})",
                    )
            except Exception:
                pass

    return CookieResolution()
