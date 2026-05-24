import fitz


def pdf_to_text(pdf_path: str) -> str:
    """
    从文字型 PDF 中抽取文本。
    注意：扫描版 PDF 可能抽不出文字，后续再加 OCR。
    """
    doc = fitz.open(pdf_path)
    pages = []

    for page_index, page in enumerate(doc, start=1):
        text = page.get_text("text").strip()

        if text:
            pages.append(
                f"\n\n===== Page {page_index} =====\n\n{text}"
            )

    return "\n".join(pages).strip()