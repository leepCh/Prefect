"""PDF ingestion and document management page."""

import streamlit as st

from ui import api
from ui.pages.common import call, frame, raw_response

DOC_TYPES = ["course_plan", "grade_card", "assignment_pdf", "ordinance_rules", "resume_portfolio", "past_form_answer"]


def render() -> None:
    """Render upload and registered document list."""
    st.title("Documents")
    raw = {}
    # Keep the uploader outside the form so Streamlit reruns when a file is
    # selected; otherwise the submit button stays disabled until another edit.
    upload = st.file_uploader("PDF file", type=["pdf"], key="document_upload_file")
    with st.form("document_upload"):
        doc_type = st.selectbox("Document type", DOC_TYPES)
        course_code = st.text_input("Course code (optional)")
        submitted = st.form_submit_button("Ingest PDF", disabled=upload is None)
    if submitted and upload:
        result = call(raw, "ingest", api.ingest_document, upload.name, upload.getvalue(), doc_type, course_code)
        if result:
            if result.get("inserted") is False:
                st.info("This file already existed; no new chunks were added.")
            else:
                st.success(f"Indexed {result.get('filename', upload.name)} ({result.get('chunk_count', 0)} chunks).")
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
