"""
Request and response formats. Requests are validated automatically;
responses only contain the fields listed here.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from config.settings import MAX_QUERY_LENGTH, MAX_FILES_PER_UPLOAD


class StrictModel(BaseModel):
    """Reject unexpected fields (e.g. a client trying to send permissions)."""

    model_config = ConfigDict(extra="forbid")


# --------------------------------
# AUTH AND USERS
# --------------------------------

class LoginRequest(StrictModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=200)


class UserOut(BaseModel):
    id: str
    email: str
    full_name: str
    role: str
    access_tags: list[str]
    permissions: list[str]
    is_active: bool
    last_login_at: datetime | None = None
    created_at: datetime


class LoginResponse(BaseModel):
    user: UserOut
    csrf_token: str


class CreateUserRequest(StrictModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=200)
    full_name: str = Field(min_length=1, max_length=200)
    role: str
    access_tags: list[str] = Field(min_length=1)


class ChangePasswordRequest(StrictModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=1, max_length=200)


class ResetPasswordRequest(StrictModel):
    new_password: str = Field(min_length=1, max_length=200)


class UpdateUserRequest(StrictModel):
    role: str | None = None
    access_tags: list[str] | None = None
    is_active: bool | None = None
    full_name: str | None = Field(default=None, max_length=200)


# --------------------------------
# DOCUMENTS
# --------------------------------

class DocumentOut(BaseModel):
    id: str
    filename: str
    file_type: str
    file_size: int
    access_tags: list[str]
    status: str
    status_reason: str | None
    chunk_count: int
    uploaded_by: str | None
    created_at: datetime
    updated_at: datetime
    can_manage: bool


class DocumentStatusOut(BaseModel):
    id: str
    status: str
    status_reason: str | None
    chunk_count: int


class UploadResultOut(BaseModel):
    filename: str
    document_id: str | None
    status: str
    reason: str | None


class ReplaceResultOut(BaseModel):
    document_id: str
    status: str
    reason: str | None


class DocumentStatsOut(BaseModel):
    total_documents: int
    ready_documents: int
    total_chunks: int
    by_status: dict[str, int]
    by_file_type: dict[str, int]


# --------------------------------
# CHAT
# --------------------------------

class AskRequest(StrictModel):
    question: str = Field(min_length=1, max_length=MAX_QUERY_LENGTH)
    document_ids: list[str] = Field(default_factory=list, max_length=MAX_FILES_PER_UPLOAD)
    chat_session_id: str | None = None


class CitationOut(BaseModel):
    document_id: str | None
    document_name: str | None
    page_number: int | None = None
    section: str | None = None
    content_type: str | None = None
    excerpt: str = ""


class AskResponse(BaseModel):
    chat_session_id: str
    answer: str
    blocked: bool
    citations: list[CitationOut]


class ChatSessionOut(BaseModel):
    id: str
    title: str
    created_at: datetime


class ChatMessageOut(BaseModel):
    id: str
    role: str
    content: str
    attached_document_ids: list[str]
    citations: list[CitationOut]
    created_at: datetime


class ChatSessionDetailOut(ChatSessionOut):
    messages: list[ChatMessageOut]


# --------------------------------
# HEALTH
# --------------------------------

class HealthOut(BaseModel):
    status: str
    checks: dict[str, str]
