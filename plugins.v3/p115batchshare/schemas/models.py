from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class StrmInstanceOption(BaseModel):
    instance_id: str = Field(..., description="P115StrmHelper 实例 ID")
    name: str = Field(default="115网盘STRM助手", description="实例显示名称")
    is_enabled: bool = Field(default=True, description="是否已启用")
    has_cookie: bool = Field(default=False, description="是否已配置 Cookie")


class CookieStatusData(BaseModel):
    available: bool = Field(default=False, description="Cookie 是否可用")
    valid: bool = Field(default=False, description="115 账号在线校验是否通过")
    source: str = Field(default="", description="Cookie 来源（实例 ID 或 manual）")
    source_label: str = Field(default="", description="Cookie 来源说明")
    user_name: str = Field(default="", description="115 用户名")
    user_id: str = Field(default="", description="115 用户 ID")
    message: str = Field(default="", description="状态提示信息")
    strm_instances: List[StrmInstanceOption] = Field(
        default_factory=list, description="检测到的 P115StrmHelper 实例列表"
    )


class BrowseDirItem(BaseModel):
    id: str = Field(..., description="115 文件/目录 ID")
    name: str = Field(..., description="名称")
    path: str = Field(..., description="完整网盘路径")
    is_dir: bool = Field(default=True, description="是否为文件夹")
    size: int = Field(default=0, description="文件大小（字节）")
    already_shared: bool = Field(default=False, description="是否已在历史记录中分享过")


class BrowseDirData(BaseModel):
    path: str = Field(default="/", description="当前目录路径")
    cid: str = Field(default="0", description="当前目录 CID")
    parent_path: Optional[str] = Field(default=None, description="上级目录路径")
    items: List[BrowseDirItem] = Field(default_factory=list, description="子项列表")
    subdir_count: int = Field(default=0, description="直接子文件夹数量")
    file_count: int = Field(default=0, description="直接子文件数量")


class ShareRecord(BaseModel):
    file_id: str = Field(..., description="115 资源 ID")
    name: str = Field(..., description="资源名称")
    parent_path: str = Field(..., description="所属父目录路径")
    path: str = Field(default="", description="资源完整路径")
    is_dir: bool = Field(default=True, description="是否为文件夹")
    share_code: str = Field(..., description="115 分享码")
    receive_code: str = Field(..., description="4 位提取码")
    share_url: str = Field(..., description="带密码的永久分享链接")
    shared_at: str = Field(..., description="分享时间（ISO/本地时间字符串）")


class FailedShareItem(BaseModel):
    file_id: str = Field(..., description="115 资源 ID")
    name: str = Field(..., description="资源名称")
    parent_path: str = Field(..., description="所属父目录路径")
    error: str = Field(..., description="失败原因")
    failed_at: str = Field(..., description="失败时间")


class PluginConfigModel(BaseModel):
    enabled: bool = Field(default=True, description="启用插件")
    strm_plugin_id: str = Field(
        default="P115StrmHelper",
        description="优先复用的 115网盘STRM助手 实例 ID",
    )
    manual_cookies: str = Field(
        default="",
        description="可选备用 115 Cookie（留空则自动复用 115网盘STRM助手 的 Cookie）",
    )
    target_paths: List[str] = Field(
        default_factory=list,
        description="选中的 115 网盘父目录列表",
    )
    interval_minutes: float = Field(
        default=3.0,
        ge=0.0,
        le=1440.0,
        description="每条分享之间的等待间隔（分钟）",
    )
    custom_password: str = Field(
        default="",
        description="自定义 4 位提取码（留空则自动使用 115 随机 4 位提取码）",
    )
    include_files: bool = Field(
        default=False,
        description="是否同时分享选中目录下的直接子文件（默认仅分享子文件夹）",
    )
    skip_shared: bool = Field(
        default=True,
        description="跳过已分享过的资源（支持断点续传）",
    )
    max_retries: int = Field(
        default=1,
        ge=0,
        le=5,
        description="单条资源分享失败时的重试次数",
    )
    notify_each: bool = Field(
        default=True,
        description="每分享成功一个资源立即通过 MP 发送通知",
    )
    notify_summary: bool = Field(
        default=True,
        description="选中的文件夹全部分享完成后汇总发送所有分享链接",
    )
    notify_title_prefix: str = Field(
        default="115网盘批量分享",
        description="通知标题前缀",
    )


class StartTaskRequest(BaseModel):
    target_paths: Optional[List[str]] = Field(
        default=None,
        description="可选临时指定的网盘目录列表；不传则使用已保存配置",
    )
    skip_shared: Optional[bool] = Field(
        default=None,
        description="可选覆盖跳过已分享开关",
    )


class ClearHistoryRequest(BaseModel):
    file_id: Optional[str] = Field(
        default=None,
        description="指定删除单条记录的 file_id；留空则清空全部历史记录",
    )


class TaskProgressData(BaseModel):
    status: str = Field(
        default="idle",
        description="idle | running | stopping | completed | stopped | failed",
    )
    total: int = Field(default=0, description="本轮检测到的总资源数")
    pending_total: int = Field(default=0, description="本轮实际待分享资源数")
    processed: int = Field(default=0, description="本轮已处理待分享数")
    succeeded: int = Field(default=0, description="本轮成功数")
    skipped: int = Field(default=0, description="本轮跳过（已分享）数")
    failed: int = Field(default=0, description="本轮失败数")
    current_item: str = Field(default="", description="当前正在处理的资源")
    current_folder: str = Field(default="", description="当前所属目录")
    next_share_at: Optional[str] = Field(default=None, description="下次分享预计时间")
    remaining_wait_seconds: int = Field(default=0, description="距下次分享剩余等待秒数")
    started_at: Optional[str] = Field(default=None, description="任务开始时间")
    finished_at: Optional[str] = Field(default=None, description="任务结束时间")
    last_error: str = Field(default="", description="最近一次错误信息")
    recent_logs: List[str] = Field(default_factory=list, description="最近运行日志")
    current_results: List[ShareRecord] = Field(
        default_factory=list, description="本轮成功分享的记录"
    )
    failed_items: List[FailedShareItem] = Field(
        default_factory=list, description="本轮失败的资源记录"
    )


class HistoryData(BaseModel):
    total: int = Field(default=0, description="历史记录总数")
    records: List[ShareRecord] = Field(default_factory=list, description="历史分享记录")
    summary_text: str = Field(default="", description="便于复制的合并链接文本")
