from configs import dify_config
from constants.audio import AUDIO_EXTENSIONS as AUDIO_EXTENSIONS
from libs.collection_utils import convert_to_lower_and_upper_set

HIDDEN_VALUE = "[__HIDDEN__]"
UNKNOWN_VALUE = "[__UNKNOWN__]"
UUID_NIL = "00000000-0000-0000-0000-000000000000"

DEFAULT_FILE_NUMBER_LIMITS = 3

BYTES_PER_MIB = 1024 * 1024

_IMAGE_EXTENSION_BASE: frozenset[str] = frozenset(("jpg", "jpeg", "png", "webp", "gif", "svg"))
_VIDEO_EXTENSION_BASE: frozenset[str] = frozenset(("mp4", "mov", "mpeg", "webm"))

IMAGE_EXTENSIONS: frozenset[str] = frozenset(convert_to_lower_and_upper_set(_IMAGE_EXTENSION_BASE))
VIDEO_EXTENSIONS: frozenset[str] = frozenset(convert_to_lower_and_upper_set(_VIDEO_EXTENSION_BASE))


_UNSTRUCTURED_DOCUMENT_EXTENSION_BASE: frozenset[str] = frozenset(
    (
        "txt",
        "markdown",
        "md",
        "mdx",
        "pdf",
        "html",
        "htm",
        "xlsx",
        "xls",
        "vtt",
        "properties",
        "doc",
        "docx",
        "csv",
        "eml",
        "msg",
        "pptx",
        "xml",
        "epub",
        "odt",
    )
)
_DEFAULT_DOCUMENT_EXTENSION_BASE: frozenset[str] = frozenset(
    (
        "txt",
        "markdown",
        "md",
        "mdx",
        "pdf",
        "html",
        "htm",
        "xlsx",
        "xls",
        "docx",
        "csv",
        "vtt",
        "properties",
        "odt",
    )
)

_doc_extensions: set[str]
if dify_config.ETL_TYPE == "Unstructured":
    _doc_extensions = set(_UNSTRUCTURED_DOCUMENT_EXTENSION_BASE)
    if dify_config.UNSTRUCTURED_API_URL:
        _doc_extensions.add("ppt")
else:
    _doc_extensions = set(_DEFAULT_DOCUMENT_EXTENSION_BASE)
DOCUMENT_EXTENSIONS: frozenset[str] = frozenset(convert_to_lower_and_upper_set(_doc_extensions))

# console
COOKIE_NAME_ACCESS_TOKEN = "access_token"
COOKIE_NAME_REFRESH_TOKEN = "refresh_token"
COOKIE_NAME_CSRF_TOKEN = "csrf_token"

# webapp
COOKIE_NAME_WEBAPP_ACCESS_TOKEN = "webapp_access_token"
COOKIE_NAME_PASSPORT = "passport"

HEADER_NAME_CSRF_TOKEN = "X-CSRF-Token"
HEADER_NAME_APP_CODE = "X-App-Code"
HEADER_NAME_PASSPORT = "X-App-Passport"
HEADER_NAME_IDEMPOTENCY_KEY = "Idempotency-Key"
HEADER_NAME_REQUEST_ID = "X-Request-ID"
HEADER_NAME_CATALOG = "X-Dify-Catalog"
HEADER_NAME_FILE_RESULT = "X-Dify-File-Result"
HEADER_NAME_ONE_SHOT_SECRET = "X-Dify-One-Shot-Secret"
# Marks the inner request of a one-shot call in its WSGI environ, see controllers/openapi/_inner_call.py.
INNER_CALL_KEY = "dify.one_shot_call"
HEADER_NAME_STREAM_RESULT = "X-Dify-Stream-Result"
HEADER_NAME_JOB_WAIT_SECONDS = "X-Dify-Job-Wait-Seconds"
