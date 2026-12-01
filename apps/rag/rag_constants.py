"""
Shared constants for the RAG module.

What this does
--------------
Collects the small, fixed values used across ingestion, retrieval and the API
layer (document/query statuses, supported file types, and the fixed fallback
message spoken when no grounded answer is available).

Why it exists
-------------
Keeping these in one place avoids "magic strings" scattered through the code and
gives every service a single source of truth for status values that are written
to the database and returned to callers.
"""

# ----------------------------------------------------------------------
# Document indexing lifecycle statuses (stored on rag_document.status)
# ----------------------------------------------------------------------
DOCUMENT_STATUS_INDEXING = "INDEXING"
DOCUMENT_STATUS_INDEXED = "INDEXED"
DOCUMENT_STATUS_FAILED = "FAILED"

# ----------------------------------------------------------------------
# Query outcome statuses (stored on rag_query_log.status)
# ----------------------------------------------------------------------
QUERY_STATUS_SUCCESS = "SUCCESS"
QUERY_STATUS_FAILED = "FAILED"

# ----------------------------------------------------------------------
# Ingestion — supported source file types
# ----------------------------------------------------------------------
# Unstructured documents whose text is extracted as-is.
UNSTRUCTURED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}

# Structured spreadsheets whose rows are flattened into text before embedding.
STRUCTURED_EXTENSIONS = {".xlsx", ".csv"}

ALLOWED_EXTENSIONS = UNSTRUCTURED_EXTENSIONS | STRUCTURED_EXTENSIONS

# ----------------------------------------------------------------------
# Spoken fallback / error messages (agreed with the voice layer)
# ----------------------------------------------------------------------
# Each situation has an English and a Hindi (Devanagari) variant. The reply is
# chosen to match the language the worker used, and every phrase is short, plain
# and punctuation-terminated so Piper text-to-speech reads it naturally.
#
# Keys:
# - "unsupported_domain" : the question is outside the supported topics.
# - "no_data"            : nothing relevant was found for the question.
# - "system_error"       : an unexpected failure occurred.
RESPONSE_MESSAGES = {
    "unsupported_domain": {
        "en": "I can only answer queries for listed domains.",
        "hi": "मैं केवल सूचीबद्ध विषयों का उत्तर दे सकता हूँ।",
        "hinglish": "Main sirf listed topics ke jawab de sakta hoon.",
    },
    "no_data": {
        "en": "No data found for this query.",
        "hi": "इस प्रश्न की कोई जानकारी नहीं मिली।",
        "hinglish": "Is sawaal ke liye koi jankari nahi mili.",
    },
    "system_error": {
        "en": "System error. Please try again.",
        "hi": "सिस्टम में समस्या है। कृपया पुनः प्रयास करें।",
        "hinglish": "System mein samasya hai. Kripya dobara koshish karein.",
    },
}


def response_message(key: str, language: str) -> str:
    """Return the message for ``key`` in ``language`` ("hi"/"hinglish"/"en").

    Falls back to English if the language variant is missing.
    """

    variants = RESPONSE_MESSAGES[key]
    return variants.get(language, variants["en"])
