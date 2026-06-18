"""
HomeAdvantage — Use Case 1: Real Estate Transaction Field Extraction
Streamlit UI entry point.
"""

import base64
import json

import streamlit as st

from clients.blob_storage_client import BlobStorageClient
from clients.content_understanding_client import ContentUnderstandingClient
from clients.openai_client import OpenAIClient
from config import settings
from config.settings import load_business_rules, load_fields_config
from utils.logger import rotate_log

ALLOWED_BLOB_CONTAINERS = ["contract-documents", "input-documents"]

# ── Page config ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Document Field Extractor",
    page_icon="logo.png",
    layout="wide",
)

with open("style.css") as _css:
    st.markdown(f"<style>{_css.read()}</style>", unsafe_allow_html=True)

with open("logo.png", "rb") as _f:
    _logo_b64 = base64.b64encode(_f.read()).decode()

st.markdown(
    f"""
    <div style='text-align: center; padding: 10px 0 5px 0;'>
        <img src='data:image/png;base64,{_logo_b64}' width='400'>
        <h1>Document Field Extractor</h1>
    </div>
    """,
    unsafe_allow_html=True,
)


# ── Sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    st.image("logo.png", width=200)
    st.header("Document Field Extractor")

    fields = load_fields_config()
    business_rules = load_business_rules()

    if fields:
        st.success(f"{len(fields)} extraction field(s) configured.")
        with st.expander("View fields"):
            for f in fields:
                st.markdown(
                    f"**{f['name']}** (`{f.get('type', 'string')}`): {f.get('description', '')}"
                )
    else:
        st.warning("No extraction fields defined yet in `fields_config.json`.")

    if business_rules:
        with st.expander(f"View {len(business_rules)} business rule(s)"):
            for rule in business_rules:
                st.markdown(f"- {rule}")

    st.divider()
    st.markdown(
        "**Pipeline**\n"
        "1. Select a document from Blob Storage\n"
        "2. Send to Azure Content Understanding → view markdown\n"
        "3. Extract fields via Azure OpenAI\n"
        "4. Download results"
    )

# ── Document source ───────────────────────────────────────────────────────────
blob_client = BlobStorageClient()

st.subheader("Select a Document")

tab_blob, = st.tabs([" Blob Storage"])  # tab_upload commented out
# tab_blob, tab_upload = st.tabs([" Blob Storage", " Upload from Computer"])

# ── Tab 1: Blob Storage ───────────────────────────────────────────────────────
with tab_blob:
    available_containers = set(blob_client.list_containers())
    CONTAINERS = [
        container
        for container in ALLOWED_BLOB_CONTAINERS
        if container in available_containers
    ]

    if not CONTAINERS:
        st.warning("No allowed document containers found.")
        st.stop()

    selected_container = st.selectbox("Select container:", options=CONTAINERS)

    root = blob_client.list_blobs_hierarchical(selected_container, prefix="")
    folders = root["folders"]
    root_files = root["files"]

    folder_display = {" / Root": ""}
    for f in folders:
        label = f.rstrip("/")
        folder_display[f"📁  {label}"] = f

    selected_folder_label = st.selectbox("Select folder:", options=list(folder_display.keys()))
    selected_prefix = folder_display[selected_folder_label]

    if selected_prefix == "":
        available_docs = root_files
    else:
        level = blob_client.list_blobs_hierarchical(selected_container, prefix=selected_prefix)
        available_docs = level["files"]

    if available_docs:
        file_labels = {name.split("/")[-1]: name for name in available_docs}
        selected_label = st.selectbox("Choose a document:", options=list(file_labels.keys()))
        selected_doc = file_labels[selected_label]

        if st.session_state.get("_last_selected_doc") != selected_doc:
            with st.spinner(f"Loading **{selected_label}**…"):
                st.session_state["doc_bytes"] = blob_client.download_blob(
                    container=selected_container, blob_name=selected_doc
                )
                st.session_state["doc_name"] = selected_label
                st.session_state["doc_container"] = selected_container
                st.session_state["doc_blob_name"] = selected_doc
                st.session_state.pop("cu_result", None)
                st.session_state.pop("extracted_fields", None)
                st.session_state["_last_selected_doc"] = selected_doc
        st.success(f"Document ready: **{selected_label}**")
    else:
        st.info("No documents found in this folder.")

# ── Tab 2: Local upload (commented out) ──────────────────────────────────────
# with tab_upload:
#     uploaded_file = st.file_uploader(
#         "Upload a PDF document from your computer",
#         type=["pdf"],
#         help="Supported format: PDF",
#     )
#     if uploaded_file is not None:
#         if st.button("Use This File", key="btn_use_upload"):
#             st.session_state["doc_bytes"] = uploaded_file.read()
#             st.session_state["doc_name"] = uploaded_file.name
#             st.session_state.pop("cu_result", None)
#             st.session_state.pop("extracted_fields", None)
#             st.success(f"Loaded **{uploaded_file.name}** from local upload.")
# ── Process ───────────────────────────────────────────────────────────────────
doc_bytes: bytes | None = st.session_state.get("doc_bytes")
doc_name: str | None = st.session_state.get("doc_name")

st.divider()

if doc_bytes and doc_name:
    col_info, col_dl = st.columns([5, 2])
    col_info.info(f"Document ready: **{doc_name}** ({len(doc_bytes):,} bytes)")
    col_dl.download_button(
        label=" Download Input File",
        data=doc_bytes,
        file_name=doc_name,
        mime="application/pdf",
        use_container_width=True,
    )

    _btn_col, _, _ = st.columns([1, 1, 1])
    if _btn_col.button("Process Document", type="primary", use_container_width=True):
        rotate_log(doc_name)
        cu_client = ContentUnderstandingClient()

        with st.status("Processing document…", expanded=True) as status:
            try:
                # ── Step 1: Azure Content Understanding ───────────────────────
                st.write(f"**[1/2]** Submitting **{doc_name}** to Azure Content Understanding…")
                sas_url = blob_client.generate_sas_url(
                    container=st.session_state["doc_container"],
                    blob_name=st.session_state["doc_blob_name"],
                )
                operation_url = cu_client.submit_document_url(sas_url, blob_name=doc_name)

                # Live elapsed-time ticker shown while Azure processes the doc
                poll_placeholder = st.empty()

                def update_poll_status(elapsed: int, az_status: str) -> None:
                    mins, secs = divmod(elapsed, 60)
                    time_str = f"{mins}m {secs:02d}s" if mins else f"{secs}s"
                    poll_placeholder.info(
                        f" Azure Content Understanding is analysing the document… "
                        f"**{time_str}** elapsed (status: `{az_status}`). "
                        f"Large PDFs can take up to 10 minutes."
                    )

                cu_result = cu_client.poll_result(
                    operation_url,
                    timeout_seconds=600,   # 10-minute ceiling
                    progress_callback=update_poll_status,
                )

                poll_placeholder.empty()  # Clear the ticker once done
                st.session_state["cu_result"] = cu_result
                raw_text = cu_result.get("raw_text", "")
                st.write(
                    f" Content Understanding complete — **{len(raw_text):,}** chars extracted."
                )

                # ── Step 2: Azure OpenAI Field Extraction ─────────────────────
                fields = load_fields_config()
                business_rules = load_business_rules()

                if not fields:
                    st.warning(
                        "⚠️ No fields configured in `fields_config.json`. "
                        "Skipping OpenAI extraction."
                    )
                    st.session_state.pop("extracted_fields", None)
                else:
                    st.write(
                        f"**[2/2]** Sending markdown to Azure OpenAI — "
                        f"extracting **{len(fields)}** fields "
                        f"with **{len(business_rules)}** business rules…"
                    )
                    openai_client = OpenAIClient()
                    extracted = openai_client.extract_fields(raw_text, fields, business_rules)

                    flat_output = {}
                    for field_name, field_value in extracted.get("extracted", {}).items():
                        flat_output[field_name] = field_value
                    for field_name in extracted.get("blank", []):
                        flat_output[field_name] = None
                    for field_name in extracted.get("not_present", []):
                        flat_output[field_name] = None

                    st.session_state["extracted_fields"] = extracted
                    st.session_state["flat_output"] = flat_output

                    output_blob_name = f"{doc_name.rsplit('.', 1)[0]}_extracted.json"
                    blob_client.upload_blob(
                        container=settings.AZURE_BLOB_OUTPUT_CONTAINER,
                        blob_name=output_blob_name,
                        data=json.dumps(flat_output, indent=2, ensure_ascii=False),
                        overwrite=True,
                    )
                    st.write(f"Results saved to blob: `{settings.AZURE_BLOB_OUTPUT_CONTAINER}/{output_blob_name}`")

                    st.write(
                        f"OpenAI extraction complete — "
                        f"**{len(extracted.get('extracted', {}))}** extracted, "
                        f"**{len(extracted.get('blank', []))}** blank, "
                        f"**{len(extracted.get('not_present', []))}** not present."
                    )

                status.update(label="Pipeline complete!", state="complete")

            except TimeoutError as e:
                status.update(label="Timed out.", state="error")
                st.error(str(e))
                st.stop()
            except Exception as e:
                status.update(label="Processing failed.", state="error")
                st.error(str(e))
                st.stop()

else:
    st.info("Load a document from Blob Storage, then click **Process Document**.")

# ── Content Understanding Markdown Output ─────────────────────────────────────
cu_result: dict | None = st.session_state.get("cu_result")

if cu_result:
    st.divider()
    st.subheader(" Markdown — Azure Content Understanding")

    raw_text = cu_result.get("raw_text", "")

    if raw_text:
        with st.expander("View extracted markdown", expanded=False):
            st.markdown(raw_text)

        st.download_button(
            label=" Download Markdown",
            data=raw_text,
            file_name=(
                f"{doc_name.rsplit('.', 1)[0]}_content.md" if doc_name else "content.md"
            ),
            mime="text/markdown",
        )
    else:
        st.warning("Content Understanding returned no text.")

# ── OpenAI Extracted Fields Output ───────────────────────────────────────────
extracted_fields: dict | None = st.session_state.get("extracted_fields")

if extracted_fields:
    st.divider()
    st.subheader(" Extracted Fields — Azure OpenAI")

    extracted = extracted_fields.get("extracted", {})
    blank = extracted_fields.get("blank", [])
    not_present = extracted_fields.get("not_present", [])

    if extracted:
        st.markdown("**Extracted**")
        col_field, col_value = st.columns([2, 3])
        col_field.markdown("**Field**")
        col_value.markdown("**Value**")
        for field_name, field_value in extracted.items():
            col_field.markdown(field_name)
            col_value.markdown(str(field_value))

    if blank:
        st.markdown("**Blank** *(field present in document but no value filled in)*")
        for field_name in blank:
            st.markdown(f"- {field_name}")

    if not_present:
        st.markdown("**Not Present** *(field not found in document)*")
        for field_name in not_present:
            st.markdown(f"- {field_name}")

    st.divider()

    flat_output: dict | None = st.session_state.get("flat_output")
    json_str = json.dumps(flat_output or extracted_fields, indent=2, ensure_ascii=False)
    st.download_button(
        label="⬇ Download Extracted Fields (JSON)",
        data=json_str,
        file_name=(
            f"{doc_name.rsplit('.', 1)[0]}_extracted.json"
            if doc_name
            else "extracted_fields.json"
        ),
        mime="application/json",
    )
