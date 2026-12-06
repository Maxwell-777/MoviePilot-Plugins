from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

from .cookie_provider import CookieResolution
from .p115_api import (
    P115AuthError,
    P115ShareClient,
    normalize_cloud_path,
    validate_custom_password,
)

MAX_RECENT_LOGS = 80
SUMMARY_CHUNK_MAX_CHARS = 2800


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def format_single_notification(
    record: Dict[str, Any],
    index: int,
    total: int,
    prefix: str = "115网盘批量分享",
) -> Tuple[str, str]:
    title = f"【{prefix}】分享成功 ({index}/{total})"
    lines = [
        f"资源名称：{record.get('name', '')}",
        f"所属目录：{record.get('parent_path', '')}",
        f"分享链接：{record.get('share_url', '')}",
        f"提取码：{record.get('receive_code', '')}",
        "有效期：永久有效",
    ]
    return title, "\n".join(lines)


def build_copyable_summary_text(records: List[Dict[str, Any]]) -> str:
    if not records:
        return ""
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for rec in records:
        parent = str(rec.get("parent_path") or "/")
        grouped.setdefault(parent, []).append(rec)

    blocks: List[str] = []
    idx = 1
    for parent_path, items in grouped.items():
        if len(grouped) > 1:
            blocks.append(f"📁 {parent_path}")
        for rec in items:
            blocks.append(
                f"{idx}. {rec.get('name', '')}\n"
                f"链接：{rec.get('share_url', '')}\n"
                f"提取码：{rec.get('receive_code', '')}"
            )
            idx += 1
    return "\n\n".join(blocks)


def format_summary_chunks(
    records: List[Dict[str, Any]],
    failed_items: List[Dict[str, Any]],
    stopped: bool = False,
    skipped_count: int = 0,
    prefix: str = "115网盘批量分享",
    max_chars: int = SUMMARY_CHUNK_MAX_CHARS,
) -> List[Tuple[str, str]]:
    """
    将所有成功分享的链接整理为汇总通知；若超过通知渠道字数安全阈值，按条目边界自动分片。
    """
    status_label = "任务已停止（部分汇总）" if stopped else "全部分享完成汇总"
    base_title = f"【{prefix}】{status_label}"

    header_parts = [f"本次成功分享：{len(records)} 个"]
    if skipped_count > 0:
        header_parts.append(f"跳过已分享：{skipped_count} 个")
    if failed_items:
        header_parts.append(f"失败：{len(failed_items)} 个")
    header = " | ".join(header_parts) + "（均为永久分享）"

    entries: List[str] = []
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for rec in records:
        parent = str(rec.get("parent_path") or "/")
        grouped.setdefault(parent, []).append(rec)

    idx = 1
    for parent_path, items in grouped.items():
        if len(grouped) > 1:
            entries.append(f"📁 目录：{parent_path}")
        for rec in items:
            entries.append(
                f"{idx}. {rec.get('name', '')}\n"
                f"链接：{rec.get('share_url', '')}\n"
                f"提取码：{rec.get('receive_code', '')}"
            )
            idx += 1

    if failed_items:
        fail_lines = ["⚠️ 失败资源列表："]
        for item in failed_items:
            fail_lines.append(
                f"- {item.get('name', '')} ({item.get('parent_path', '')})：{item.get('error', '')}"
            )
        entries.append("\n".join(fail_lines))

    if not entries:
        return [(base_title, header)]

    chunks: List[str] = []
    current_parts: List[str] = [header]
    current_len = len(header)

    for entry in entries:
        sep = "\n\n"
        addition = len(sep) + len(entry)
        if len(current_parts) > 1 and current_len + addition > max_chars:
            chunks.append(sep.join(current_parts))
            current_parts = [entry]
            current_len = len(entry)
        else:
            current_parts.append(entry)
            current_len += addition

    if current_parts:
        chunks.append("\n\n".join(current_parts))

    total_chunks = len(chunks)
    if total_chunks == 1:
        return [(base_title, chunks[0])]
    return [
        (f"{base_title} ({i}/{total_chunks})", chunk)
        for i, chunk in enumerate(chunks, start=1)
    ]


class BatchShareRunner:
    """
    单实例后台批量分享执行器：支持可配间隔、可中断等待、断点续传和逐条/汇总通知。
    """

    def __init__(
        self,
        get_cookies_cb: Callable[[], CookieResolution],
        get_history_cb: Callable[[], Dict[str, Dict[str, Any]]],
        save_history_cb: Callable[[Dict[str, Dict[str, Any]]], None],
        notify_cb: Callable[[str, str], None],
        log_cb: Optional[Callable[[str, str], None]] = None,
        client_factory: Optional[Callable[[str], Any]] = None,
        retry_delay_seconds: float = 5.0,
    ) -> None:
        self._get_cookies_cb = get_cookies_cb
        self._get_history_cb = get_history_cb
        self._save_history_cb = save_history_cb
        self._notify_cb = notify_cb
        self._log_cb = log_cb
        self._client_factory = client_factory
        self._retry_delay_seconds = retry_delay_seconds

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._next_share_ts: Optional[float] = None
        self._state: Dict[str, Any] = self._empty_state()

    @staticmethod
    def _empty_state() -> Dict[str, Any]:
        return {
            "status": "idle",
            "total": 0,
            "pending_total": 0,
            "processed": 0,
            "succeeded": 0,
            "skipped": 0,
            "failed": 0,
            "current_item": "",
            "current_folder": "",
            "next_share_at": None,
            "remaining_wait_seconds": 0,
            "started_at": None,
            "finished_at": None,
            "last_error": "",
            "recent_logs": [],
            "current_results": [],
            "failed_items": [],
        }

    def _append_log(self, message: str, level: str = "info") -> None:
        line = f"[{_now_str()}] {message}"
        with self._lock:
            logs: List[str] = self._state["recent_logs"]
            logs.append(line)
            if len(logs) > MAX_RECENT_LOGS:
                del logs[:-MAX_RECENT_LOGS]
        if self._log_cb:
            try:
                self._log_cb(level, message)
            except Exception:
                pass

    def is_running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def get_progress(self) -> Dict[str, Any]:
        with self._lock:
            snap = {
                **self._state,
                "recent_logs": list(self._state["recent_logs"]),
                "current_results": list(self._state["current_results"]),
                "failed_items": list(self._state["failed_items"]),
            }
            if self._next_share_ts is not None and snap["status"] == "running":
                snap["remaining_wait_seconds"] = max(
                    0, int(round(self._next_share_ts - time.time()))
                )
            else:
                snap["remaining_wait_seconds"] = 0
            return snap

    def start(self, run_config: Dict[str, Any]) -> Tuple[bool, str]:
        target_paths = [
            normalize_cloud_path(p)
            for p in (run_config.get("target_paths") or [])
            if isinstance(p, str) and p.strip()
        ]
        # 保序去重
        deduped_paths = list(dict.fromkeys(target_paths))
        if not deduped_paths:
            return False, "请先在配置中选择至少一个 115 网盘文件夹"

        try:
            validate_custom_password(str(run_config.get("custom_password") or ""))
        except ValueError as exc:
            return False, str(exc)

        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False, "当前已有批量分享任务正在运行中，请等待完成或先停止任务"

            self._stop_event.clear()
            self._next_share_ts = None
            self._state = self._empty_state()
            self._state["status"] = "running"
            self._state["started_at"] = _now_str()

            effective_cfg = {**run_config, "target_paths": deduped_paths}
            self._thread = threading.Thread(
                target=self._run_worker,
                args=(effective_cfg,),
                name="P115BatchShareRunner",
                daemon=True,
            )
            self._thread.start()

        return True, f"已启动批量分享任务，共选中 {len(deduped_paths)} 个网盘目录"

    def stop(self, wait: bool = False, timeout: float = 5.0) -> Tuple[bool, str]:
        with self._lock:
            thread = self._thread
            if thread is None or not thread.is_alive():
                return False, "当前没有正在运行的任务"
            self._state["status"] = "stopping"
            self._next_share_ts = None
            self._state["next_share_at"] = None
            self._stop_event.set()

        self._append_log("收到停止指令，正在安全中止任务...", "warning")
        if wait and thread is not None:
            thread.join(timeout=timeout)
        return True, "已发送停止信号"

    def _safe_notify(self, title: str, text: str) -> None:
        try:
            self._notify_cb(title, text)
        except Exception as exc:
            self._append_log(f"发送通知失败 ({title}): {exc}", "error")

    def _run_worker(self, cfg: Dict[str, Any]) -> None:
        prefix = str(cfg.get("notify_title_prefix") or "115网盘批量分享").strip() or "115网盘批量分享"
        interval_minutes = max(0.0, float(cfg.get("interval_minutes", 3.0)))
        interval_seconds = interval_minutes * 60.0
        custom_password = str(cfg.get("custom_password") or "").strip()
        include_files = bool(cfg.get("include_files", False))
        skip_shared = bool(cfg.get("skip_shared", True))
        max_retries = max(0, int(cfg.get("max_retries", 1)))
        notify_each = bool(cfg.get("notify_each", True))
        notify_summary = bool(cfg.get("notify_summary", True))
        target_paths: List[str] = list(cfg.get("target_paths") or [])

        try:
            resolution = self._get_cookies_cb()
            if not resolution.available:
                raise P115AuthError(
                    "未找到可用的 115 Cookie，请先在 115网盘STRM助手 中配置 Cookie 或填写备用 Cookie"
                )
            self._append_log(f"已加载 115 Cookie（来源：{resolution.source_label}）")

            client = P115ShareClient(
                cookies=resolution.cookies,
                client_factory=self._client_factory,
            )
            verify_info = client.verify_cookie()
            if not verify_info.get("valid"):
                raise P115AuthError(verify_info.get("message") or "115 Cookie 校验失败")

            account_hint = verify_info.get("user_name") or verify_info.get("user_id") or "未知账号"
            self._append_log(f"115 Cookie 校验通过（账号：{account_hint}）")

            # 收集全部目标目录下的待分享资源
            all_targets: List[Dict[str, Any]] = []
            for folder in target_paths:
                if self._stop_event.is_set():
                    break
                with self._lock:
                    self._state["current_folder"] = folder
                self._append_log(f"正在扫描目录：{folder}")
                targets = client.list_share_targets(folder, include_files=include_files)
                self._append_log(f"目录 {folder} 检测到 {len(targets)} 个待处理资源")
                all_targets.extend(targets)

            history = dict(self._get_history_cb() or {})
            pending_targets: List[Dict[str, Any]] = []
            skipped_count = 0

            for item in all_targets:
                if skip_shared and item["id"] in history:
                    skipped_count += 1
                else:
                    pending_targets.append(item)

            with self._lock:
                self._state["total"] = len(all_targets)
                self._state["skipped"] = skipped_count
                self._state["pending_total"] = len(pending_targets)

            if self._stop_event.is_set():
                with self._lock:
                    self._state["status"] = "stopped"
                    self._state["finished_at"] = _now_str()
                self._append_log("任务在扫描阶段已停止", "warning")
                return

            if not pending_targets:
                with self._lock:
                    self._state["status"] = "completed"
                    self._state["current_item"] = ""
                    self._state["finished_at"] = _now_str()
                self._append_log(
                    f"没有新的待分享资源（总计 {len(all_targets)} 个，跳过已分享 {skipped_count} 个）"
                )
                return

            self._append_log(
                f"准备开始分享：待分享 {len(pending_targets)} 个（跳过已分享 {skipped_count} 个），"
                f"间隔 {interval_minutes:g} 分钟"
            )

            total_pending = len(pending_targets)
            for idx, item in enumerate(pending_targets, start=1):
                if self._stop_event.is_set():
                    break

                with self._lock:
                    self._state["current_folder"] = item["parent_path"]
                    self._state["current_item"] = item["name"]
                    self._state["next_share_at"] = None
                    self._next_share_ts = None

                self._append_log(f"({idx}/{total_pending}) 正在分享：{item['name']}")

                share_result: Optional[Dict[str, str]] = None
                last_err = ""
                for attempt in range(max_retries + 1):
                    if self._stop_event.is_set():
                        break
                    try:
                        share_result = client.create_permanent_share(
                            file_id=item["id"],
                            custom_password=custom_password,
                        )
                        break
                    except P115AuthError:
                        raise
                    except Exception as exc:
                        last_err = str(exc)
                        if attempt < max_retries:
                            self._append_log(
                                f"分享 {item['name']} 失败（第 {attempt + 1} 次）：{last_err}，"
                                f"{self._retry_delay_seconds:g} 秒后重试",
                                "warning",
                            )
                            if self._stop_event.wait(timeout=self._retry_delay_seconds):
                                break

                if self._stop_event.is_set() and share_result is None:
                    break

                if share_result is not None:
                    record = {
                        "file_id": item["id"],
                        "name": item["name"],
                        "parent_path": item["parent_path"],
                        "path": item["path"],
                        "is_dir": bool(item["is_dir"]),
                        "share_code": share_result["share_code"],
                        "receive_code": share_result["receive_code"],
                        "share_url": share_result["share_url"],
                        "shared_at": _now_str(),
                    }
                    history[item["id"]] = record
                    try:
                        self._save_history_cb(history)
                    except Exception as exc:
                        self._append_log(f"保存分享历史失败：{exc}", "error")

                    with self._lock:
                        self._state["processed"] += 1
                        self._state["succeeded"] += 1
                        self._state["current_results"].append(record)

                    self._append_log(
                        f"({idx}/{total_pending}) 分享成功：{item['name']} -> "
                        f"{record['share_url']}（提取码：{record['receive_code']}）"
                    )

                    if notify_each:
                        single_title, single_text = format_single_notification(
                            record=record,
                            index=idx,
                            total=total_pending,
                            prefix=prefix,
                        )
                        self._safe_notify(single_title, single_text)
                else:
                    fail_entry = {
                        "file_id": item["id"],
                        "name": item["name"],
                        "parent_path": item["parent_path"],
                        "error": last_err or "未知分享错误",
                        "failed_at": _now_str(),
                    }
                    with self._lock:
                        self._state["processed"] += 1
                        self._state["failed"] += 1
                        self._state["failed_items"].append(fail_entry)
                    self._append_log(
                        f"({idx}/{total_pending}) 分享失败：{item['name']} -> {fail_entry['error']}",
                        "error",
                    )

                # 最后一条分享完毕后不空等，直接结束并触发汇总通知
                if idx < total_pending and interval_seconds > 0 and not self._stop_event.is_set():
                    next_dt = datetime.now() + timedelta(seconds=interval_seconds)
                    with self._lock:
                        self._next_share_ts = time.time() + interval_seconds
                        self._state["next_share_at"] = next_dt.strftime("%Y-%m-%d %H:%M:%S")
                    self._append_log(
                        f"等待 {interval_minutes:g} 分钟后继续分享下一项（预计 {next_dt.strftime('%H:%M:%S')}）"
                    )
                    if self._stop_event.wait(timeout=interval_seconds):
                        break

            was_stopped = self._stop_event.is_set()
            with self._lock:
                self._next_share_ts = None
                self._state["next_share_at"] = None
                self._state["current_item"] = ""
                self._state["status"] = "stopped" if was_stopped else "completed"
                self._state["finished_at"] = _now_str()
                results_snapshot = list(self._state["current_results"])
                failed_snapshot = list(self._state["failed_items"])

            if was_stopped:
                self._append_log(
                    f"任务已停止：已完成 {len(results_snapshot)} 个，失败 {len(failed_snapshot)} 个",
                    "warning",
                )
            else:
                self._append_log(
                    f"全部选中目录分享完成：成功 {len(results_snapshot)} 个，跳过 {skipped_count} 个，失败 {len(failed_snapshot)} 个"
                )

            if notify_summary and (results_snapshot or failed_snapshot):
                chunks = format_summary_chunks(
                    records=results_snapshot,
                    failed_items=failed_snapshot,
                    stopped=was_stopped,
                    skipped_count=skipped_count,
                    prefix=prefix,
                )
                for chunk_title, chunk_text in chunks:
                    self._safe_notify(chunk_title, chunk_text)

        except P115AuthError as exc:
            err_msg = str(exc)
            with self._lock:
                self._next_share_ts = None
                self._state["next_share_at"] = None
                self._state["current_item"] = ""
                self._state["status"] = "failed"
                self._state["last_error"] = err_msg
                self._state["finished_at"] = _now_str()
                results_snapshot = list(self._state["current_results"])
            self._append_log(f"任务因 115 认证异常终止：{err_msg}", "error")
            alert_lines = [f"原因：{err_msg}", "请检查 115网盘STRM助手 中的 115 Cookie 是否过期。"]
            if results_snapshot:
                alert_lines.append("")
                alert_lines.append(f"中断前已成功分享 {len(results_snapshot)} 个资源：")
                alert_lines.append(build_copyable_summary_text(results_snapshot))
            self._safe_notify(f"【{prefix}】Cookie 失效，任务已中止", "\n".join(alert_lines))
        except Exception as exc:
            err_msg = str(exc)
            with self._lock:
                self._next_share_ts = None
                self._state["next_share_at"] = None
                self._state["current_item"] = ""
                self._state["status"] = "failed"
                self._state["last_error"] = err_msg
                self._state["finished_at"] = _now_str()
            self._append_log(f"批量分享任务异常终止：{err_msg}", "error")
            self._safe_notify(f"【{prefix}】任务异常终止", f"错误信息：{err_msg}")
