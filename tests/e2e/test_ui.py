"""
Browser end-to-end test of the complete application.

Runs against a RUNNING application with its real services (PostgreSQL,
Qdrant, Redis, embedding model and OpenAI), using the installed Chrome:

    1. Start the app:   python -m uvicorn api.app:app --port 8001
    2. Run the test:    set RAG_E2E_URL=http://127.0.0.1:8001
                        python -m pytest tests/e2e -m e2e -s

It creates temporary users, uploads two sample documents, asks one real
question, and removes every user and document it created at the end -
even if a step fails. Skipped when RAG_E2E_URL is not set.

Note: tests/conftest.py isolates unit tests from real services; this
file switches that isolation off because it must use the real ones.
"""

import os
import secrets
import uuid

import pytest

BASE = os.getenv("RAG_E2E_URL", "").rstrip("/")

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not BASE, reason="set RAG_E2E_URL to run browser tests"),
]

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect

from sqlalchemy import select  # noqa: E402

from api.database import get_db  # noqa: E402
from api.models import Document, User  # noqa: E402
from api.services.auth_service import create_user  # noqa: E402
from api.services.document_service import remove_document_files  # noqa: E402
from config.settings import INPUT_DIR  # noqa: E402
from src.vector_store.vector_store import delete_document  # noqa: E402

TIMEOUT_PROCESSING_MS = 400_000
TIMEOUT_ANSWER_MS = 120_000


@pytest.fixture(autouse=True)
def isolated_services():
    """Override tests/conftest.py: this test uses the real services."""
    yield


@pytest.fixture(scope="module")
def accounts():
    """Temporary users, removed (with their documents) afterwards."""

    run = uuid.uuid4().hex[:6]
    created = {}

    with get_db() as db:
        for key, role, tags, name in [
            ("editor", "editor", ["internal"], "E2E Editor"),
            ("viewer", "viewer", ["internal"], "E2E Viewer"),
            ("admin", "admin", ["internal", "external", "pii"], "E2E Admin"),
        ]:
            email = f"e2e-{key}-{run}@example.com"
            password = secrets.token_urlsafe(14) + "-1"
            create_user(db, email, password, name, role, tags)
            created[key] = {"email": email, "password": password, "name": name}

    yield created

    with get_db() as db:
        users = [db.scalar(select(User).where(User.email == a["email"])) for a in created.values()]
        user_ids = [u.id for u in users if u]

        for document in db.scalars(select(Document).where(Document.uploaded_by.in_(user_ids))):
            if document.content_hash:
                delete_document(document.content_hash)
            remove_document_files(document.stored_path, document.content_hash)
            db.delete(document)

        for user in users:
            if user:
                db.delete(user)


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        yield browser
        browser.close()


@pytest.fixture
def page(browser):
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    page.errors = []
    page.on("pageerror", lambda error: page.errors.append(str(error)))
    yield page
    context.close()
    assert page.errors == [], f"JavaScript errors: {page.errors}"


def sign_in(page, account, expected_path="/"):
    page.goto(BASE + "/login")
    page.get_by_label("Email address").fill(account["email"])
    page.get_by_label("Password").fill(account["password"])
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_url(BASE + expected_path)


def nav(page, name):
    page.get_by_role("link", name=name, exact=True).click()


def test_complete_user_journey(page, accounts):

    editor, viewer, admin = accounts["editor"], accounts["viewer"], accounts["admin"]

    # Login: protected pages redirect, wrong passwords are refused,
    # and signing in returns to the page that was requested.
    page.goto(BASE + "/documents")
    page.wait_for_url("**/login")
    page.get_by_label("Email address").fill(editor["email"])
    page.get_by_label("Password").fill("Wrong-password-123")
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("alert")).to_contain_text("Invalid email or password")
    page.get_by_label("Password").fill(editor["password"])
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_url(BASE + "/documents")

    # Upload several files at once; unsupported files are flagged first.
    page.locator('input[type="file"][multiple]').set_input_files([
        str(INPUT_DIR / "sample_policy.txt"),
        str(INPUT_DIR / "sample_policy.docx"),
        str(INPUT_DIR / "product_catalogue.pkl"),
    ])
    expect(page.get_by_text("Unsupported type (.pkl)")).to_be_visible()
    page.get_by_role("button", name="Upload 2 files").click()
    expect(page.get_by_text("Upload results")).to_be_visible(timeout=60_000)

    # Processing happens in the background; the page refreshes itself.
    expect(page.locator("table tbody tr")).to_have_count(2)
    expect(page.locator("table tbody").get_by_text("Ready", exact=True)).to_have_count(
        2, timeout=TIMEOUT_PROCESSING_MS
    )

    # Ask about one document, with citations.
    page.locator("table tbody tr", has_text="sample_policy.txt").get_by_title("Ask about this document").click()
    page.wait_for_url("**/assistant")
    expect(page.get_by_text("Searching only:")).to_be_visible()
    page.get_by_label("Your question").fill("How many days of annual leave do full-time employees get?")
    page.keyboard.press("Enter")
    expect(page.get_by_text("Searching your documents…")).to_be_hidden(timeout=TIMEOUT_ANSWER_MS)
    expect(page.get_by_text("Sources", exact=True)).to_be_visible()
    expect(page.locator(".rounded-tl-md").last).to_contain_text("25")
    expect(page.locator("li button[aria-expanded]").first).to_contain_text("sample_policy.txt")

    page.get_by_role("button", name="Sign out").click()
    page.wait_for_url("**/login")

    # A viewer sees the documents but cannot upload, delete or manage users.
    sign_in(page, viewer)
    nav(page, "Documents")
    expect(page.get_by_text("sample_policy.docx").first).to_be_visible()
    assert page.get_by_text("Drop files here").count() == 0
    assert page.locator('button[title="Delete"]').count() == 0
    assert page.get_by_role("link", name="Users", exact=True).count() == 0
    page.goto(BASE + "/users")
    page.wait_for_url(BASE + "/")

    # The viewer changes their password on the profile page.
    new_password = secrets.token_urlsafe(14) + "-2"
    page.goto(BASE + "/profile")
    page.get_by_label("Current password").fill(viewer["password"])
    page.get_by_label("New password", exact=True).fill(new_password)
    page.get_by_label("Repeat new password").fill(new_password)
    page.get_by_role("button", name="Update password").click()
    expect(page.get_by_text("Password changed.")).to_be_visible()
    viewer["password"] = new_password
    page.get_by_role("button", name="Sign out").first.click()
    sign_in(page, viewer)
    page.get_by_role("button", name="Sign out").click()

    # The admin sees every user and deletes the uploaded documents.
    sign_in(page, admin)
    nav(page, "Users")
    expect(page.get_by_text(editor["name"])).to_be_visible()
    nav(page, "Documents")
    for name in ("sample_policy.txt", "sample_policy.docx"):
        page.locator("table tbody tr", has_text=name).get_by_title("Delete").click()
        page.get_by_role("dialog").get_by_role("button", name="Delete").click()
        expect(page.get_by_text(f'"{name}" was deleted.')).to_be_visible()


def test_phone_layout(browser, accounts):

    context = browser.new_context(viewport={"width": 390, "height": 844})
    page = context.new_page()

    sign_in(page, accounts["viewer"])
    page.goto(BASE + "/assistant")

    # Main menu opens and closes.
    page.get_by_role("button", name="Open menu").click()
    expect(page.get_by_role("link", name="Documents", exact=True)).to_be_visible()
    page.get_by_role("button", name="Close menu").click()

    # Conversation history opens as a panel on phones.
    page.get_by_role("button", name="History").click()
    expect(page.get_by_role("button", name="New conversation")).to_be_visible()

    context.close()
