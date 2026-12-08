from typing import Annotated

from pydantic import StringConstraints


POSTGRES_BIGINT_MAX = 2**63 - 1

SingleLineText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, pattern=r"^[^\x00-\x1f\x7f-\x9f\u2028\u2029]+$"),
]
