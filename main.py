import json
import os
from pathlib import Path

import lark_oapi as lark
from dotenv import load_dotenv
from pdf_parser import pdf_to_text
from feishu_api import (
    download_message_file,
    send_file_message,
    send_text_message,
    upload_file_to_feishu,
)
from translator import translate_to_chinese
from datetime import datetime
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor

load_dotenv()

APP_ID = os.getenv("FEISHU_APP_ID")
APP_SECRET = os.getenv("FEISHU_APP_SECRET")
executor = ThreadPoolExecutor(max_workers=2)
processing_message_ids = set()


def to_dict(data) -> dict:
    raw = lark.JSON.marshal(data)
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8")
    return json.loads(raw)


def safe_json_loads(value):
    if isinstance(value, dict):
        return value

    if not value:
        return {}

    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return {}


def safe_filename(file_name: str) -> str:
    """
    避免文件名里出现路径穿越字符。
    """
    return Path(file_name).name


def current_time_tag() -> str:
    """
    生成文件名里的时间标签。
    默认使用 Asia/Shanghai，云端部署时也能保持中文用户习惯。
    """
    timezone_name = os.getenv("BOT_TIMEZONE", "Asia/Shanghai")
    now = datetime.now(ZoneInfo(timezone_name))
    return now.strftime("%Y%m%d_%H%M")


def build_file_paths(original_file_name: str) -> tuple[str, str, str, str]:
    """
    基于原始文件名生成本地 PDF、源文本、中文译文路径，以及最终返回给用户的文件名。
    """
    clean_name = safe_filename(original_file_name)
    original_path = Path(clean_name)

    stem = original_path.stem
    suffix = original_path.suffix or ".pdf"

    time_tag = current_time_tag()
    base_name = f"{stem}_{time_tag}"

    pdf_path = f"tmp_files/{base_name}{suffix}"
    source_txt_path = f"tmp_files/{base_name}.source.txt"
    zh_txt_path = f"tmp_files/{base_name}.zh.txt"

    result_file_name = f"{base_name}.zh.txt"

    return pdf_path, source_txt_path, zh_txt_path, result_file_name


def process_pdf_task(
    message_id: str,
    chat_id: str,
    file_key: str,
    file_name: str,
):
    """
    后台线程中执行完整 PDF 翻译流程。
    """
    try:
        print(f"\n开始后台处理 PDF: {file_name}")

        pdf_path, source_txt_path, zh_txt_path, result_file_name = build_file_paths(file_name)

        downloaded_path = download_message_file(
            message_id=message_id,
            file_key=file_key,
            save_path=pdf_path,
        )
        print(f"PDF 下载成功: {downloaded_path}")

        file_size = Path(downloaded_path).stat().st_size
        print(f"文件大小: {file_size} bytes")

        print("\n开始抽取 PDF 文本...")
        source_text = pdf_to_text(downloaded_path)

        if not source_text.strip():
            print("没有抽取到文本，可能是扫描版 PDF。")
            send_text_message(
                chat_id,
                "这个 PDF 没有抽取到可翻译文本，可能是扫描版文件。当前版本暂不支持 OCR。",
            )
            return

        with open(source_txt_path, "w", encoding="utf-8") as f:
            f.write(source_text)

        print(f"文本抽取成功: {source_txt_path}")
        print(f"抽取文本长度: {len(source_text)} 字符")

        print("\n开始调用 LLM 翻译...")
        zh_text = translate_to_chinese(source_text)

        if not zh_text.strip():
            print("翻译结果为空。")
            send_text_message(chat_id, "翻译失败：LLM 返回了空结果。")
            return

        with open(zh_txt_path, "w", encoding="utf-8") as f:
            f.write(zh_text)

        print(f"\n中文翻译文件生成成功: {zh_txt_path}")
        print(f"中文文本长度: {len(zh_text)} 字符")

        print("\n开始上传中文 TXT 到飞书...")
        result_file_key = upload_file_to_feishu(
            file_path=zh_txt_path,
            file_name=result_file_name,
        )

        print(f"中文 TXT 上传成功，file_key: {result_file_key}")

        print("开始发送中文 TXT 文件消息...")
        send_file_message(
            receive_id=chat_id,
            file_key=result_file_key,
            receive_id_type="chat_id",
        )

        print("中文 TXT 已发送回飞书。")

    except Exception as e:
        print(f"后台处理 PDF 失败: {e}")

        try:
            send_text_message(
                chat_id,
                f"处理 PDF 时失败了：{e}",
            )
        except Exception as send_error:
            print(f"发送失败提示也失败了: {send_error}")

    finally:
        processing_message_ids.discard(message_id)



def handle_message_event(data):
    payload = to_dict(data)

    event = payload.get("event", {})
    message = event.get("message", {})

    message_id = message.get("message_id")
    chat_id = message.get("chat_id")
    chat_type = message.get("chat_type")
    message_type = message.get("message_type")
    content_raw = message.get("content")
    content = safe_json_loads(content_raw)

    print("\n收到新消息")
    print(f"message_id: {message_id}")
    print(f"chat_id: {chat_id}")
    print(f"chat_type: {chat_type}")
    print(f"message_type: {message_type}")
    print(f"content: {json.dumps(content, ensure_ascii=False, indent=2)}")

    if message_type != "file":
        print("不是文件消息，暂不处理。")
        return

    file_key = content.get("file_key")
    file_name = content.get("file_name")

    print("\n检测到文件消息")
    print(f"file_name: {file_name}")
    print(f"file_key: {file_key}")

    if not message_id or not chat_id or not file_key or not file_name:
        print("缺少 message_id、chat_id、file_key 或 file_name，先跳过。")
        return

    if not file_name.lower().endswith(".pdf"):
        print("不是 PDF 文件，暂不处理。")
        return

    if message_id in processing_message_ids:
        print("这条消息已经在处理中，跳过重复事件。")
        return

    processing_message_ids.add(message_id)

    print("\n检测到 PDF 文件，提交到后台线程处理。")

    try:
        send_text_message(
            chat_id,
            "已收到 PDF，正在翻译。完成后会把中文 TXT 文件发回来。",
        )
    except Exception as e:
        print(f"发送开始提示失败，不影响主流程: {e}")

    executor.submit(
        process_pdf_task,
        message_id,
        chat_id,
        file_key,
        file_name,
    )

    print("PDF 任务已提交，事件回调结束。")


event_handler = (
    lark.EventDispatcherHandler.builder("", "")
    .register_p2_im_message_receive_v1(handle_message_event)
    .build()
)


def main():
    if not APP_ID or not APP_SECRET:
        raise RuntimeError("请先在 .env 中配置 FEISHU_APP_ID 和 FEISHU_APP_SECRET")

    client = lark.ws.Client(
        APP_ID,
        APP_SECRET,
        event_handler=event_handler,
        log_level=lark.LogLevel.INFO,
    )

    print("正在启动飞书长连接客户端...")
    client.start()


if __name__ == "__main__":
    main()