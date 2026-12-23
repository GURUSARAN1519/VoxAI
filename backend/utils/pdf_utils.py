import os
from uuid import uuid4
import pymupdf
from werkzeug.utils import secure_filename

DEFAULT_MAX_RESUME_BYTES = 5 * 1024 * 1024
MAX_EXTRACTED_CHARS = 30000


class PDFValidationError(ValueError):
    pass


class PDFExtractionError(RuntimeError):
    pass


def validate_pdf_upload(file_storage, max_bytes=DEFAULT_MAX_RESUME_BYTES):
    if file_storage is None or not getattr(file_storage, "filename", ""):
        raise PDFValidationError("Please select a PDF file to upload.")

    original_name = secure_filename(file_storage.filename)
    if not original_name or "." not in original_name:
        raise PDFValidationError("Invalid filename. Please upload a valid .pdf file.")

    ext = original_name.rsplit(".", 1)[1].lower()
    if ext != "pdf":
        raise PDFValidationError("Only PDF (.pdf) resume files are supported.")

    stream = file_storage.stream
    stream.seek(0)
    raw_bytes = stream.read(max_bytes + 1)
    stream.seek(0)

    file_size = len(raw_bytes)
    if file_size == 0:
        raise PDFValidationError("The uploaded PDF file is empty.")

    if file_size > max_bytes:
        max_mb = max_bytes // (1024 * 1024)
        raise PDFValidationError(f"PDF file size must be {max_mb} MB or smaller.")

    if not raw_bytes.startswith(b"%PDF-"):
        raise PDFValidationError("The uploaded file is not a valid PDF document.")

    stored_filename = f"{uuid4().hex}_{original_name}"
    return {
        "original_filename": original_name,
        "stored_filename": stored_filename,
        "file_size": file_size,
        "file_type": "application/pdf",
    }


def extract_pdf_text(file_path):
    if not file_path or not os.path.isfile(file_path):
        raise PDFExtractionError("Uploaded PDF file could not be found on the server.")

    try:
        doc = pymupdf.open(file_path)
    except Exception as exc:
        raise PDFExtractionError("Could not open the PDF file. It may be corrupted.") from exc

    try:
        if doc.is_encrypted:
            raise PDFExtractionError(
                "This PDF is password-protected. Please upload an unlocked PDF resume."
            )

        page_texts = []
        for page in doc:
            text = (page.get_text("text") or "").strip()
            if text:
                page_texts.append(text)
    finally:
        doc.close()

    combined = "\n\n".join(page_texts).strip()
    if len(combined) < 25:
        raise PDFExtractionError(
            "No readable text was found in this PDF. If it is a scanned image PDF, please upload a text-based PDF."
        )

    if len(combined) > MAX_EXTRACTED_CHARS:
        combined = combined[:MAX_EXTRACTED_CHARS]

    return combined
