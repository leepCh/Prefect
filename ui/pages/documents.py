"""PDF ingestion and document management page."""

import streamlit as st

from ui import api
from ui.common import call, frame, raw_response

DOC_TYPES = [
    "auto",
    "course_plan",
    "assignment_pdf",
    "academic_calendar",
    "class_timetable",
    "handbook",
    "profile",
    "grade_card",
    "other",
]


def _type_options(current: str) -> list[str]:
    """Keep an unexpected legacy type selectable while offering the managed list."""
    return DOC_TYPES if current in DOC_TYPES else [current, *DOC_TYPES]


def render() -> None:
    """Render upload and registered document list."""
    st.title("Documents")
    raw = {}
    upload = st.file_uploader("PDF file", type=["pdf"], key="document_upload_file")
    if st.button("Ingest PDF", disabled=upload is None):
        result = call(raw, "ingest", api.ingest_document, upload.name, upload.getvalue())
        if result:
            st.session_state["last_document_result"] = result

    last = st.session_state.get("last_document_result")
    if last:
        if last.get("inserted") is False:
            st.info(f"This file already existed as {last.get('filename', 'a document')}; no new chunks were added.")
        elif int(last.get("chunk_count") or 0) > 0:
            st.success(
                f"Indexed {last.get('filename', 'PDF')} ({last['chunk_count']} chunks). "
                f"Auto-detected type: {last.get('doc_type', 'other')}"
                + (f"; course {last.get('course_code')}" if last.get("course_code") else "")
            )
        else:
            st.error("The PDF was registered but produced zero searchable chunks. Check the extraction output and try again.")
        current_type = str(last.get("doc_type") or "auto")
        options = _type_options(current_type)
        with st.expander("Auto-detected type (optional correction)"):
            corrected = st.selectbox(
                "Document type",
                options,
                index=options.index(current_type),
                key=f"correct_type_{last.get('doc_id')}",
            )
            if st.button("Update type", key=f"save_type_{last.get('doc_id')}"):
                updated = call(raw, "update_type", api.update_document_type, last["doc_id"], corrected)
                if updated:
                    st.session_state["last_document_result"] = {**last, **updated}
                    st.success(f"Saved type as {updated.get('doc_type')}.")
                    st.rerun()

    docs = call(raw, "documents", api.documents)
    if docs is not None:
        st.subheader("Indexed files")
        st.dataframe(frame(docs, ["filename", "doc_type", "course_code", "page_count", "chunk_count", "ingested_at"]), use_container_width=True, hide_index=True)
        for item in docs:
            left, right = st.columns([5, 1])
            left.write(f"**{item['filename']}** · {item['doc_type']} · {item.get('course_code') or 'no course'}")
            if right.button("Delete", key=f"delete_doc_{item['doc_id']}"):
                result = call(raw, f"delete_{item['doc_id']}", api.delete_document, item["doc_id"])
                if result:
                    st.success("Document deleted.")
    raw_response(raw)


render()
