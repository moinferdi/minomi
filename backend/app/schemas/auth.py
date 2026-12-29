"""Authentication schemas."""
from pydantic import BaseModel


class Token(BaseModel):
    """Response of the login endpoint.

    The field names deliberately follow the OAuth2 standard (``access_token``,
    ``token_type``) so that Swagger UI can use the token directly and the CMS
    frontend does not need to handle special cases.
    """

    access_token: str
    token_type: str = "bearer"
