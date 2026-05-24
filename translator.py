import os
import time
from typing import List

from openai import OpenAI


def get_llm_client() -> OpenAI:
    api_key = os.getenv("OPENAI_API_KEY")
    base_url = os.getenv("OPENAI_BASE_URL")

    if not api_key:
        raise RuntimeError("缺少 OPENAI_API_KEY，请先在 .env 中配置")

    if base_url:
        return OpenAI(api_key=api_key, base_url=base_url)

    return OpenAI(api_key=api_key)


def split_text(text: str, max_chars: int = 6000) -> List[str]:
    """
    按段落切分文本，避免一次请求过长。
    max_chars 用字符数粗略控制长度，MVP 阶段够用。
    """
    chunks = []
    current = []

    for paragraph in text.split("\n\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            continue

        candidate = "\n\n".join(current + [paragraph])

        if len(candidate) > max_chars and current:
            chunks.append("\n\n".join(current))
            current = [paragraph]
        else:
            current.append(paragraph)

    if current:
        chunks.append("\n\n".join(current))

    return chunks


def translate_chunk(client: OpenAI, model: str, chunk: str, index: int, total: int) -> str:
    prompt = f"""
你是专业翻译。读取生成的全文本，如实翻译论文，请将下面文本完整翻译为简体中文。

要求：
1. 翻译标题、作者信息、期刊、摘要、关键词、正文 
2. 文中和文末引用保留英文格式 
3. 按照原样翻译成文本表格 
4. 贴近原文，不要总结，不要省略，不要添加解释
5. 一次性输出
没有的信息无需补写或臆想
6. 专有名词首次出现时尽量保留英文原文
7. 只输出中文译文
8. 这是全文的第 {index}/{total} 段，请只翻译本段，不要联想其他段落

保守清理规则：
1. 如果文本中出现明显与论文正文无关的投稿系统提示、会议模板提示、页眉页脚、水印、版权页脚" 等内容，可以省略不翻译
2. 如果不确定某段是否属于论文正文，请保留并翻译
3. 不要删除摘要、引言、方法、实验、结论、致谢、参考文献、附录等论文内容
4. 不要因为内容重复就自行合并或省略正文

原文：
{chunk}
""".strip()

    response = client.chat.completions.create(
        model=model,
        messages=[
            {
                "role": "user",
                "content": prompt,
            }
        ],
        temperature=0.2,
    )

    return response.choices[0].message.content.strip()


def translate_to_chinese(text: str) -> str:
    model = os.getenv("OPENAI_MODEL", "gpt-5.5-mini")
    client = get_llm_client()

    chunks = split_text(text)
    if not chunks:
        return ""

    print(f"文本将分成 {len(chunks)} 段翻译")

    results = []

    for index, chunk in enumerate(chunks, start=1):
        print(f"正在翻译第 {index}/{len(chunks)} 段，长度 {len(chunk)} 字符...")

        last_error = None

        for attempt in range(1, 4):
            try:
                translated = translate_chunk(
                    client=client,
                    model=model,
                    chunk=chunk,
                    index=index,
                    total=len(chunks),
                )
                results.append(f"\n\n===== Part {index} =====\n\n{translated}")
                break

            except Exception as e:
                last_error = e
                print(f"第 {index} 段第 {attempt} 次翻译失败: {e}")

                if attempt < 3:
                    time.sleep(2 * attempt)

        else:
            raise RuntimeError(f"第 {index} 段翻译失败，已重试 3 次: {last_error}")

    return "\n".join(results).strip()