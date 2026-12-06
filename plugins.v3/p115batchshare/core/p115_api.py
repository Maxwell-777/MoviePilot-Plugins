from __future__ import annotations

import posixpath
import re
import secrets
import string
import time
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

DEFAULT_SHARE_HOST = "https://115cdn.com"
PASSWORD_ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"
PASSWORD_PATTERN = re.compile(r"^[A-Za-z0-9]{4}$")
AUTH_ERROR_CODES = {99, 990001, 990002, 401, 405}
AUTH_ERROR_KEYWORDS = ("登录", "重新登录", "未登录", "cookie", "失效", "身份验证")


class P115AuthError(RuntimeError):
    """115 Cookie 失效或未登录异常"""


class P115PathError(RuntimeError):
    """115 网盘路径不存在或不可访问异常"""


class P115ShareError(RuntimeError):
    """115 单条资源分享失败异常"""


def normalize_cloud_path(path: str) -> str:
    raw = (path or "/").strip().replace("\\", "/")
    if not raw:
        return "/"
    if not raw.startswith("/"):
        raw = "/" + raw
    norm = posixpath.normpath(raw)
    return "/" if norm in ("", ".", "//") else norm


def get_parent_path(path: str) -> Optional[str]:
    norm = normalize_cloud_path(path)
    if norm == "/":
        return None
    parent = posixpath.dirname(norm)
    return parent if parent else "/"


def validate_custom_password(password: str) -> str:
    cleaned = (password or "").strip()
    if not cleaned:
        return ""
    if not PASSWORD_PATTERN.match(cleaned):
        raise ValueError("自定义提取码必须为 4 位英文字母或数字")
    return cleaned


def generate_random_password(length: int = 4) -> str:
    alphabet = PASSWORD_ALPHABET or (string.ascii_lowercase + string.digits)
    return "".join(secrets.choice(alphabet) for _ in range(length))


def extract_uid_from_cookie(cookies: str) -> str:
    if not cookies:
        return ""
    match = re.search(r"(?:^|;\s*)UID=([^;]+)", cookies)
    if not match:
        return ""
    uid_raw = match.group(1).strip()
    return uid_raw.split("_", 1)[0].strip()


def build_share_url(share_code: str, receive_code: str, raw_url: str = "") -> str:
    base = (raw_url or "").strip()
    if not base.startswith(("http://", "https://")):
        base = f"{DEFAULT_SHARE_HOST}/s/{share_code}"
    if not receive_code:
        return base
    parts = urlsplit(base)
    query_pairs = [
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "password"
    ]
    query_pairs.append(("password", receive_code))
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(query_pairs), parts.fragment)
    )


def _is_auth_error(resp: Dict[str, Any]) -> bool:
    errno = resp.get("errno") or resp.get("errNo") or resp.get("code")
    try:
        if errno is not None and int(errno) in AUTH_ERROR_CODES:
            return True
    except (TypeError, ValueError):
        pass
    msg = str(
        resp.get("error") or resp.get("error_msg") or resp.get("message") or ""
    ).lower()
    return any(keyword in msg for keyword in AUTH_ERROR_KEYWORDS)


def _extract_error_msg(resp: Dict[str, Any], default: str) -> str:
    for key in ("error", "error_msg", "message", "msg"):
        val = resp.get(key)
        if val:
            return str(val)
    errno = resp.get("errno") or resp.get("errNo")
    if errno is not None:
        return f"{default} (errno={errno})"
    return default


def _default_client_factory(cookies: str) -> Any:
    try:
        from p115client import P115Client  # type: ignore
    except ImportError as exc:
        raise P115ShareError(
            "未安装 p115client 依赖，请确认 MoviePilot v3 已安装插件依赖 (p115client==0.0.9.7.8.3)"
        ) from exc
    return P115Client(cookies)


class P115ShareClient:
    """
    封装 p115client，提供 Cookie 校验、网盘目录浏览与永久带密码分享能力。
    """

    def __init__(
        self,
        cookies: str,
        client_factory: Optional[Callable[[str], Any]] = None,
    ) -> None:
        self._cookies = (cookies or "").strip()
        if not self._cookies:
            raise P115AuthError("未获取到有效的 115 Cookie")
        factory = client_factory or _default_client_factory
        self._client = factory(self._cookies)
        self._cached_user_id: str = ""

    @property
    def user_id(self) -> str:
        if self._cached_user_id:
            return self._cached_user_id
        uid = getattr(self._client, "user_id", None)
        if uid:
            self._cached_user_id = str(uid)
            return self._cached_user_id
        uid_from_cookie = extract_uid_from_cookie(self._cookies)
        if uid_from_cookie:
            self._cached_user_id = uid_from_cookie
            return self._cached_user_id
        info = self.verify_cookie()
        if info.get("user_id"):
            self._cached_user_id = str(info["user_id"])
            return self._cached_user_id
        return ""

    def verify_cookie(self) -> Dict[str, Any]:
        try:
            resp = self._client.user_my_info()
        except Exception as exc:
            return {
                "valid": False,
                "user_id": extract_uid_from_cookie(self._cookies),
                "user_name": "",
                "message": f"校验 115 Cookie 失败: {exc}",
            }

        if not isinstance(resp, dict) or not resp.get("state"):
            return {
                "valid": False,
                "user_id": extract_uid_from_cookie(self._cookies),
                "user_name": "",
                "message": _extract_error_msg(
                    resp if isinstance(resp, dict) else {}, "115 Cookie 已失效或未登录"
                ),
            }

        data = resp.get("data") if isinstance(resp.get("data"), dict) else {}
        uid = str(
            data.get("uid")
            or data.get("user_id")
            or getattr(self._client, "user_id", "")
            or extract_uid_from_cookie(self._cookies)
        )
        uname = str(data.get("uname") or data.get("user_name") or data.get("nick_name") or "")
        if uid:
            self._cached_user_id = uid
        return {
            "valid": True,
            "user_id": uid,
            "user_name": uname,
            "message": "115 Cookie 有效",
        }

    def resolve_dir_id(self, path: str) -> str:
        norm = normalize_cloud_path(path)
        if norm == "/":
            return "0"
        resp = self._client.fs_dir_getid(norm)
        if not isinstance(resp, dict):
            raise P115PathError(f"解析目录 {norm} 失败：返回格式异常")
        if _is_auth_error(resp):
            raise P115AuthError(_extract_error_msg(resp, "115 Cookie 已失效"))
        dir_id = resp.get("id")
        if not resp.get("state") or not dir_id or str(dir_id) == "0":
            raise P115PathError(
                f"网盘目录不存在或无法访问: {norm} ({_extract_error_msg(resp, '未找到目录')})"
            )
        return str(dir_id)

    def list_children(
        self,
        path: str,
        page_cooldown: float = 0.5,
    ) -> Dict[str, Any]:
        norm = normalize_cloud_path(path)
        cid = self.resolve_dir_id(norm)

        items: List[Dict[str, Any]] = []
        offset = 0
        limit = 1150

        while True:
            resp = self._client.fs_files(
                {
                    "cid": cid,
                    "limit": limit,
                    "offset": offset,
                    "show_dir": 1,
                    "o": "file_name",
                    "asc": 1,
                }
            )
            if not isinstance(resp, dict):
                raise P115PathError(f"读取目录 {norm} 内容失败：返回格式异常")
            if not resp.get("state"):
                if _is_auth_error(resp):
                    raise P115AuthError(_extract_error_msg(resp, "115 Cookie 已失效"))
                raise P115PathError(
                    f"读取目录 {norm} 内容失败: {_extract_error_msg(resp, '未知错误')}"
                )

            batch = resp.get("data") or []
            if not isinstance(batch, list):
                break

            for raw in batch:
                if not isinstance(raw, dict):
                    continue
                name = str(raw.get("n") or "").strip()
                if not name:
                    continue
                # 115 fs_files 规则：文件包含非空 fid，文件夹不含 fid 且 cid 为自身 ID
                fid = raw.get("fid")
                if fid:
                    item_id = str(fid)
                    is_dir = False
                    size = int(raw.get("s") or 0)
                else:
                    item_id = str(raw.get("cid") or "")
                    is_dir = True
                    size = 0
                if not item_id:
                    continue
                child_path = f"/{name}" if norm == "/" else f"{norm}/{name}"
                items.append(
                    {
                        "id": item_id,
                        "name": name,
                        "path": child_path,
                        "is_dir": is_dir,
                        "size": size,
                    }
                )

            total_count = int(resp.get("count") or len(items))
            offset += len(batch)
            if len(batch) < limit or offset >= total_count or len(batch) == 0:
                break
            if page_cooldown > 0:
                time.sleep(page_cooldown)

        # 目录优先、名称升序
        items.sort(key=lambda x: (0 if x["is_dir"] else 1, x["name"].lower()))
        subdir_count = sum(1 for x in items if x["is_dir"])
        file_count = len(items) - subdir_count
        return {
            "path": norm,
            "cid": cid,
            "parent_path": get_parent_path(norm),
            "items": items,
            "subdir_count": subdir_count,
            "file_count": file_count,
        }

    def list_share_targets(
        self,
        folder_path: str,
        include_files: bool = False,
    ) -> List[Dict[str, Any]]:
        listing = self.list_children(folder_path)
        result: List[Dict[str, Any]] = []
        for item in listing["items"]:
            if not include_files and not item["is_dir"]:
                continue
            result.append(
                {
                    "id": item["id"],
                    "name": item["name"],
                    "path": item["path"],
                    "parent_path": listing["path"],
                    "is_dir": item["is_dir"],
                }
            )
        return result

    def create_permanent_share(
        self,
        file_id: str,
        custom_password: str = "",
    ) -> Dict[str, str]:
        """
        对单个 115 文件/文件夹创建永久分享（带 4 位提取码）：
        1. 调用 share_send 创建分享，拿到 share_code 与默认 receive_code
        2. 调用 share_update 设置 share_duration=-1（永久有效）并确保提取码生效
        """
        cleaned_pw = validate_custom_password(custom_password)
        uid = self.user_id

        send_payload: Dict[str, Any] = {
            "file_ids": str(file_id),
            "ignore_warn": 1,
        }
        if uid:
            send_payload["user_id"] = uid

        send_resp = self._client.share_send(send_payload)
        if not isinstance(send_resp, dict):
            raise P115ShareError("创建分享失败：115 接口返回格式异常")
        if not send_resp.get("state"):
            if _is_auth_error(send_resp):
                raise P115AuthError(_extract_error_msg(send_resp, "115 Cookie 已失效"))
            raise P115ShareError(_extract_error_msg(send_resp, "创建分享失败"))

        data = send_resp.get("data") if isinstance(send_resp.get("data"), dict) else send_resp
        share_code = str(data.get("share_code") or "").strip()
        default_receive_code = str(data.get("receive_code") or "").strip()
        raw_share_url = str(data.get("share_url") or "").strip()
        share_title = str(data.get("share_title") or "").strip()

        if not share_code:
            raise P115ShareError(f"创建分享成功但未返回 share_code: {send_resp}")

        if cleaned_pw:
            final_receive_code = cleaned_pw
            use_custom_code = True
        elif default_receive_code:
            final_receive_code = default_receive_code
            use_custom_code = False
        else:
            final_receive_code = generate_random_password(4)
            use_custom_code = True

        update_payload: Dict[str, Any] = {
            "share_code": share_code,
            "share_duration": -1,
            "receive_code": final_receive_code,
            "is_custom_code": 1 if use_custom_code else 0,
        }
        if uid:
            update_payload["user_id"] = uid

        update_resp = self._client.share_update(update_payload)
        if not isinstance(update_resp, dict) or not update_resp.get("state"):
            if isinstance(update_resp, dict) and _is_auth_error(update_resp):
                raise P115AuthError(_extract_error_msg(update_resp, "115 Cookie 已失效"))
            # 若未使用自定义密码且接口拒绝重传 receive_code，则仅更新永久有效期
            if not use_custom_code and default_receive_code:
                fallback_payload: Dict[str, Any] = {
                    "share_code": share_code,
                    "share_duration": -1,
                }
                if uid:
                    fallback_payload["user_id"] = uid
                fallback_resp = self._client.share_update(fallback_payload)
                if not isinstance(fallback_resp, dict) or not fallback_resp.get("state"):
                    if isinstance(fallback_resp, dict) and _is_auth_error(fallback_resp):
                        raise P115AuthError(_extract_error_msg(fallback_resp, "115 Cookie 已失效"))
                    raise P115ShareError(
                        f"设置永久分享失败: {_extract_error_msg(fallback_resp if isinstance(fallback_resp, dict) else {}, '未知错误')}"
                    )
            else:
                raise P115ShareError(
                    f"设置永久分享/提取码失败: {_extract_error_msg(update_resp if isinstance(update_resp, dict) else {}, '未知错误')}"
                )

        final_url = build_share_url(share_code, final_receive_code, raw_share_url)
        return {
            "share_code": share_code,
            "receive_code": final_receive_code,
            "share_url": final_url,
            "share_title": share_title,
        }
