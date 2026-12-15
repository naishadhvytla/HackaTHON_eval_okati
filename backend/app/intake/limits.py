"""Upload limits (FR-05, BD-07). The database checks the same file size."""

from typing import Final

MAX_FILE_BYTES: Final = 10 * 1024 * 1024
MAX_FILES: Final = 5
