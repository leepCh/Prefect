# pdf_extractor.py
import pymupdf
import pdfplumber
from langchain_text_splitters import RecursiveCharacterTextSplitter
import tiktoken
from typing import List, Dict, Any

def _extract_page_elements(pdf_path: str) -> List[Dict[str, Any]]:
    """Internal helper: PyMuPDF for text, pdfplumber for tables."""
    doc = pymupdf.open(pdf_path)
    pdf_plumber = pdfplumber.open(pdf_path)
    
    page_count = min(doc.page_count, len(pdf_plumber.pages))
    all_elements = []

    for page_num in range(page_count):
        page = doc.load_page(page_num)
        plumber_page = pdf_plumber.pages[page_num]

        # 1. Text via PyMuPDF
        blocks = page.get_text("dict")["blocks"]
        for block in blocks:
            if "lines" not in block:
                continue
            text = " ".join(span["text"] for line in block["lines"] for span in line["spans"]).strip()
            if text:
                all_elements.append({"type": "text", "content": text, "page": page_num + 1})

        # 2. Tables via pdfplumber
        for idx, table in enumerate(plumber_page.extract_tables()):
            if not table: continue
            cleaned = [[str(c).strip() if c is not None else "" for c in row] for row in table]
            cleaned = [row for row in cleaned if any(cell for cell in row)]
            if cleaned:
                all_elements.append({"type": "table", "content": cleaned, "page": page_num + 1, "table_index": idx + 1})

    doc.close()
    pdf_plumber.close()
    return all_elements

def _table_to_text(table: List[List[str]]) -> str:
    """Convert a table to pipe-delimited text for the LLM."""
    return "\n".join(" | ".join(row) for row in table)

def extract_chunks_from_pdf(pdf_path: str, doc_id: str, doc_type: str, course_code: str) -> List[Dict[str, Any]]:
    """
    Extracts text and tables, chunks them, and returns a list of dicts.
    Ready to be inserted into ChromaDB.
    """
    elements = _extract_page_elements(pdf_path)
    
    tokenizer = tiktoken.get_encoding("cl100k_base")
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=500, chunk_overlap=50,
        length_function=lambda text: len(tokenizer.encode(text)),
        separators=["\n\n", "\n", ".", " ", ""]
    )

    chunks_to_return = []
    chunk_counter = 0

    for element in elements:
        if element["type"] == "text":
            sub_chunks = splitter.split_text(element["content"])
            for sub_chunk in sub_chunks:
                if not sub_chunk.strip(): continue
                chunks_to_return.append({
                    "id": f"{doc_id}#chunk_{chunk_counter}",
                    "text": sub_chunk,
                    "metadata": {
                        "doc_id": doc_id, "doc_type": doc_type, "course_code": course_code,
                        "content_type": "text", "page": element["page"]
                    }
                })
                chunk_counter += 1

        elif element["type"] == "table":
            table_text = _table_to_text(element["content"])
            if len(tokenizer.encode(table_text)) > 500:
                sub_chunks = splitter.split_text(table_text) # Fallback for huge tables
            else:
                sub_chunks = [table_text]

            for sub_chunk in sub_chunks:
                chunks_to_return.append({
                    "id": f"{doc_id}#table_{element['table_index']}_chunk_{chunk_counter}",
                    "text": sub_chunk,
                    "metadata": {
                        "doc_id": doc_id, "doc_type": doc_type, "course_code": course_code,
                        "content_type": "table", "page": element["page"], "table_index": element["table_index"]
                    }
                })
                chunk_counter += 1

    return chunks_to_return