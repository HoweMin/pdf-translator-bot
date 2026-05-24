import json
import os
import time
from pathlib import Path

import requests
from requests_toolbelt import MultipartEncoder


FEISHU_API_BASE = "https://open.feishu.cn/open-apis"

_token_cache = {
    "tenant_access_token": None,
    "expire_at": 0,
}


def get_tenant_access_token() -> str:
    """
    获取飞书 tenant_access_token。
    MVP 阶段使用简单内存缓存。
    """
    now = time.time()

    if (
        _token_cache["tenant_access_token"]
        and _token_cache["expire_at"] > now + 300
    ):
        return _token_cache["tenant_access_token"]

    app_id = os.getenv("FEISHU_APP_ID")
    app_secret = os.getenv("FEISHU_APP_SECRET")

    if not app_id or not app_secret:
        raise RuntimeError("缺少 FEISHU_APP_ID 或 FEISHU_APP_SECRET")

    url = f"{FEISHU_API_BASE}/auth/v3/tenant_access_token/internal"

    response = requests.post(
        url,
        json={
            "app_id": app_id,
            "app_secret": app_secret,
        },
        timeout=30,
    )

    data = response.json()

    if response.status_code != 200 or data.get("code") != 0:
        raise RuntimeError(f"获取 tenant_access_token 失败: {data}")

    token = data["tenant_access_token"]
    expire = data.get("expire", 7200)

    _token_cache["tenant_access_token"] = token
    _token_cache["expire_at"] = now + expire

    return token


def download_message_file(message_id: str, file_key: str, save_path: str) -> str:
    """
    下载飞书消息中的文件资源到本地。
    """
    token = get_tenant_access_token()

    url = f"{FEISHU_API_BASE}/im/v1/messages/{message_id}/resources/{file_key}"

    headers = {
        "Authorization": f"Bearer {token}",
    }

    params = {
        "type": "file",
    }

    response = requests.get(
        url,
        headers=headers,
        params=params,
        stream=True,
        timeout=120,
    )

    if response.status_code != 200:
        try:
            error_detail = response.json()
        except Exception:
            error_detail = response.text

        raise RuntimeError(f"下载飞书文件失败: {error_detail}")

    save_file = Path(save_path)
    save_file.parent.mkdir(parents=True, exist_ok=True)

    with open(save_file, "wb") as f:
        for chunk in response.iter_content(chunk_size=1024 * 1024):
            if chunk:
                f.write(chunk)

    return str(save_file)


def upload_file_to_feishu(file_path: str, file_name: str | None = None) -> str:
    """
    上传本地文件到飞书，返回 file_key。
    """
    token = get_tenant_access_token()

    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"待上传文件不存在: {file_path}")

    if path.stat().st_size == 0:
        raise RuntimeError(f"待上传文件为空: {file_path}")

    # 飞书 im/v1/files 上传文件限制为 30 MB。
    max_size = 30 * 1024 * 1024
    if path.stat().st_size > max_size:
        raise RuntimeError(
            f"文件超过 30MB，当前大小为 {path.stat().st_size} bytes。"
            "MVP 版本暂不支持自动拆分结果文件。"
        )

    upload_name = file_name or path.name

    url = f"{FEISHU_API_BASE}/im/v1/files"

    with open(path, "rb") as f:
        form = {
            "file_type": "stream",
            "file_name": upload_name,
            "file": (
                upload_name,
                f,
                "text/plain",
            ),
        }

        multi_form = MultipartEncoder(form)

        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": multi_form.content_type,
        }

        response = requests.post(
            url,
            headers=headers,
            data=multi_form,
            timeout=120,
        )

    try:
        data = response.json()
    except Exception:
        raise RuntimeError(f"上传飞书文件失败，非 JSON 响应: {response.text}")

    if response.status_code != 200 or data.get("code") != 0:
        raise RuntimeError(f"上传飞书文件失败: {data}")

    file_key = data.get("data", {}).get("file_key")
    if not file_key:
        raise RuntimeError(f"上传成功但没有返回 file_key: {data}")

    return file_key


def send_text_message(receive_id: str, text: str, receive_id_type: str = "chat_id") -> dict:
    """
    发送文本消息到指定会话。
    """
    token = get_tenant_access_token()

    url = f"{FEISHU_API_BASE}/im/v1/messages"

    params = {
        "receive_id_type": receive_id_type,
    }

    payload = {
        "receive_id": receive_id,
        "msg_type": "text",
        "content": json.dumps(
            {
                "text": text,
            },
            ensure_ascii=False,
        ),
    }

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
    }

    response = requests.post(
        url,
        params=params,
        headers=headers,
        json=payload,
        timeout=30,
    )

    data = response.json()

    if response.status_code != 200 or data.get("code") != 0:
        raise RuntimeError(f"发送飞书文本消息失败: {data}")

    return data


def send_file_message(receive_id: str, file_key: str, receive_id_type: str = "chat_id") -> dict:
    """
    发送文件消息到指定会话。
    """
    token = get_tenant_access_token()

    url = f"{FEISHU_API_BASE}/im/v1/messages"

    params = {
        "receive_id_type": receive_id_type,
    }

    payload = {
        "receive_id": receive_id,
        "msg_type": "file",
        "content": json.dumps(
            {
                "file_key": file_key,
            },
            ensure_ascii=False,
        ),
    }

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
    }

    response = requests.post(
        url,
        params=params,
        headers=headers,
        json=payload,
        timeout=30,
    )

    data = response.json()

    if response.status_code != 200 or data.get("code") != 0:
        raise RuntimeError(f"发送飞书文件消息失败: {data}")

    return data