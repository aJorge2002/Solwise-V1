"""Résumé uploads (2026-12-18): a PDF or Word .docx is read on this computer, its text shown for review, and only the
text the user saves feeds the existing excerpt flow.

Every file is fictional and built in memory (resume_upload_fixtures.py); databases and the outbox are in the test's
temporary folder; outbound adapters are blocked and counted. Checks: extraction from PDF and DOCX, paste still works,
refusals (unsupported, oversized, encrypted, image-only, unreadable, too long, empty) with a paste fallback, an error
leaves the saved résumé unchanged, a replacement needs review and confirmation, private access, CSRF, and an excerpt
from an uploaded file approved explicitly and quoted unchanged in an unsent draft that the copy checks still judge.
"""

from __future__ import annotations

import html as htmllib
import io
import re

import pytest
import resume_upload_fixtures as files
from test_outreach_web import OutEnv, text
from test_proposal_manual_web import all_drafts, nothing_sent, stores
from test_proposal_requests import outbound_blocked
from test_resume_reader_web import (INSTITUTE, LITERACY, OWNER, PAGE, RESUME, RETREATS, excerpt_url, facts, maple_draft,
                                    page, paste, ready, resumes)

from gambit.outreach.resume_upload import MAX_UPLOAD_BYTES, UploadRefused, read_upload

UPLOAD = f"{PAGE}/upload"
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest.fixture
def env(tmp_path):
    return OutEnv(tmp_path)


def upload(client, csrf, data: bytes, filename: str, content_type: str = "application/pdf"):
    return client.post(UPLOAD, data={"csrf": csrf, "file": (io.BytesIO(data), filename, content_type)},
                       content_type="multipart/form-data")


def reviewed_text(response) -> str:
    found = re.search(r'<textarea[^>]*id="r-review"[^>]*>(.*?)</textarea>', text(response), re.S)
    assert found, text(response)[:500]
    return htmllib.unescape(found.group(1))


def save_reviewed(client, csrf, body: str):
    response = client.post(PAGE, data={"csrf": csrf, "resume": body})
    assert response.status_code == 303, text(response)[:300]


def message(response) -> str:
    return htmllib.unescape(text(response))


# ---------------------------------------------------------------------------------------------- the extractor itself
def test_a_text_pdf_is_read_with_its_punctuation():
    body = read_upload("jordan.pdf", files.text_pdf(), 20_000)
    assert LITERACY in body and RETREATS in body and INSTITUTE in body and "2023–2025" in body


def test_a_word_file_gives_its_bullets_a_mark_so_they_can_be_offered():
    body = read_upload("jordan.docx", files.docx(), 20_000)
    assert body.splitlines()[:3] == ["JORDAN ELLIS, Independent Program Evaluator, Fresno, CA", "Experience",
                                     f"- {LITERACY}"]


@pytest.mark.parametrize("name, data, code", [
    ("photo.png", b"\x89PNG\r\n\x1a\n" + b"0" * 100, "unsupported"),
    ("old.doc", files.ENCRYPTED_OFFICE, "unsupported"),
    ("locked.docx", files.ENCRYPTED_OFFICE, "encrypted"),
    ("locked.pdf", files.encrypted_pdf(), "encrypted"),
    ("scan.pdf", files.blank_pdf(), "scanned"),
    ("broken.pdf", b"%PDF-1.4\nnot really a pdf", "unreadable"),
    ("broken.docx", b"PK\x03\x04" + b"0" * 64, "unreadable"),
    ("blank.docx", files.empty_docx(), "no_text"),
    ("big.pdf", b"%PDF" + b"0" * MAX_UPLOAD_BYTES, "too_large"),
    ("empty.pdf", b"", "empty"),
], ids=lambda value: value if isinstance(value, str) else "bytes")
def test_files_that_cannot_be_read_are_refused_with_a_paste_fallback(name, data, code):
    with pytest.raises(UploadRefused) as refused:
        read_upload(name, data, 20_000)
    assert refused.value.code == code
    assert "paste the text of your résumé instead" in refused.value.message


def test_text_longer_than_the_limit_is_refused():
    with pytest.raises(UploadRefused) as refused:
        read_upload("jordan.pdf", files.text_pdf(), 100)
    assert refused.value.code == "too_long"


def test_a_zip_bomb_shaped_docx_is_refused_before_it_is_opened(monkeypatch):
    import gambit.outreach.resume_upload as module
    monkeypatch.setattr(module, "MAX_DOCX_UNPACKED", 1_000)
    with pytest.raises(UploadRefused) as refused:
        read_upload("jordan.docx", files.docx(), 20_000)
    assert refused.value.code == "unreadable"


# ------------------------------------------------------------------------------------------------------- the page
def test_upload_is_private_and_needs_csrf_and_the_same_origin(env):
    anon = env.app.test_client()
    for path in (UPLOAD, f"{PAGE}/abc/replace"):
        response = anon.post(path, data={})
        assert response.status_code == 302 and "/login" in response.headers["Location"], path
    client, csrf = ready(env)
    assert upload(client, "wrong", files.text_pdf(), "jordan.pdf").status_code == 403
    response = client.post(UPLOAD, data={"csrf": csrf, "file": (io.BytesIO(files.text_pdf()), "jordan.pdf")},
                           content_type="multipart/form-data", headers={"Origin": "https://evil.example"})
    assert response.status_code == 403


def test_the_page_offers_paste_and_upload(env):
    client, _ = ready(env)
    html = page(client)
    assert 'id="resume-form"' in html and 'id="resume-upload"' in html
    assert 'enctype="multipart/form-data"' in html and 'accept=".pdf,.docx' in html
    assert "Scanned PDFs and older .doc files cannot be read: paste the text instead." in html


@pytest.mark.parametrize("data, filename, content_type", [
    (files.text_pdf(), "jordan.pdf", "application/pdf"),
    (files.docx(), "jordan.docx", DOCX_TYPE),
], ids=["pdf", "docx"])
def test_an_upload_is_shown_for_review_and_saves_nothing_until_saved(env, data, filename, content_type):
    client, csrf = ready(env)
    with outbound_blocked() as calls:
        response = upload(client, csrf, data, filename, content_type)
        assert response.status_code == 200
        body = reviewed_text(response)
        assert LITERACY in body and f"Check the text from {filename}" in message(response)
        assert "Nothing is saved yet. Solwise stores only the text below, and only when you save it." in message(response)
        assert resumes(env).get(OWNER) is None                                   # review first, nothing stored
        save_reviewed(client, csrf, body)
    saved = resumes(env).get(OWNER)
    assert saved["text"] == body                                                  # exactly the reviewed text
    assert [e["text"] for e in saved["excerpts"]] == [LITERACY, RETREATS, INSTITUTE]
    assert all(e["status"] == "pending" for e in saved["excerpts"])             # nothing approved by uploading
    assert all(body[e["start"]:e["end"]] == e["text"] for e in saved["excerpts"])
    assert facts(env) == [] and all_drafts(stores(env)[1]) == []                 # no fact, no draft
    nothing_sent(env, calls)


def test_no_uploaded_file_is_written_to_the_data_folder(env):
    client, csrf = ready(env)
    folder = env.app.config["OUTREACH_STORE"]().path.parent
    before = {p.name for p in folder.rglob("*")}
    save_reviewed(client, csrf, reviewed_text(upload(client, csrf, files.text_pdf(), "jordan.pdf")))
    added = {p.name for p in folder.rglob("*")} - before
    assert not any(name.endswith((".pdf", ".docx")) for name in added)


def test_paste_still_works_beside_upload(env):
    client, csrf = ready(env)
    paste(client, csrf)
    assert [e["text"] for e in resumes(env).get(OWNER)["excerpts"]] == [LITERACY, RETREATS, INSTITUTE]


@pytest.mark.parametrize("data, filename, words", [
    (b"\x89PNG\r\n\x1a\n" + b"0" * 100, "photo.png", "Upload a PDF or a Word .docx file."),
    (files.blank_pdf(), "scan.pdf", "It looks like a scan or a photo"),
    (files.encrypted_pdf(), "locked.pdf", "password protected"),
    (files.ENCRYPTED_OFFICE, "locked.docx", "password protected"),
    (b"%PDF" + b"0" * MAX_UPLOAD_BYTES, "big.pdf", "larger than 5 MB"),
], ids=["unsupported", "scanned", "encrypted-pdf", "encrypted-docx", "too-large"])
def test_a_refused_upload_explains_offers_paste_and_keeps_the_saved_resume(env, data, filename, words):
    client, csrf = ready(env)
    paste(client, csrf)
    before = resumes(env).get(OWNER)
    response = upload(client, csrf, data, filename)
    shown = message(response)
    assert response.status_code == 400
    assert words in shown and "You can paste the text of your résumé instead." in shown
    assert "Your saved résumé was not changed." in shown
    assert 'id="resume-replace-paste"' in shown                                 # the paste fallback is on the page
    assert resumes(env).get(OWNER) == before


def test_a_refused_upload_without_a_resume_shows_the_paste_box(env):
    client, csrf = ready(env)
    response = upload(client, csrf, files.blank_pdf(), "scan.pdf")
    assert response.status_code == 400 and 'id="resume-form"' in text(response)
    assert resumes(env).get(OWNER) is None


def test_replacing_needs_review_and_confirmation_and_keeps_approved_facts(env):
    client, csrf = ready(env)
    paste(client, csrf, RESUME.replace("- Facilitated", "* Facilitated"))
    assert client.post(excerpt_url(env, LITERACY, "approve"), data={"csrf": csrf}).status_code == 303
    old = resumes(env).get(OWNER)
    response = upload(client, csrf, files.docx(), "jordan.docx", DOCX_TYPE)
    assert response.status_code == 200 and resumes(env).get(OWNER) == old       # review does not replace
    body = reviewed_text(response)
    url = f"{PAGE}/{old['id']}/replace"
    unconfirmed = client.post(url, data={"csrf": csrf, "resume": body})
    assert unconfirmed.status_code == 400 and resumes(env).get(OWNER) == old
    assert client.post(url, data={"csrf": csrf, "resume": body, "confirm": "yes"}).status_code == 303
    new = resumes(env).get(OWNER)
    assert new["id"] != old["id"] and new["text"] == body
    assert all(e["status"] == "pending" for e in new["excerpts"])
    assert [f["text"] for f in facts(env)] == [LITERACY]                        # the approved fact stays
    stale = client.post(url, data={"csrf": csrf, "resume": body, "confirm": "yes"})
    assert stale.status_code == 409 and resumes(env).get(OWNER)["id"] == new["id"]


def test_another_owner_cannot_replace_a_resume(env):
    a, a_csrf = ready(env, "a@test.co")
    b, b_csrf = ready(env, "b@test.co")
    paste(a, a_csrf)
    saved = resumes(env).get("id-a@test.co")
    response = b.post(f"{PAGE}/{saved['id']}/replace", data={"csrf": b_csrf, "resume": RESUME, "confirm": "yes"})
    assert response.status_code == 409 and resumes(env).get("id-a@test.co") == saved


def test_an_excerpt_from_an_uploaded_pdf_is_approved_explicitly_and_quoted_unchanged_in_an_unsent_draft(env):
    client, csrf = ready(env)
    with outbound_blocked() as calls:
        save_reviewed(client, csrf, reviewed_text(upload(client, csrf, files.text_pdf(), "jordan.pdf")))
        assert facts(env) == []
        assert client.post(excerpt_url(env, LITERACY, "approve"), data={"csrf": csrf}).status_code == 303
        draft = maple_draft(env, client, csrf)
    [fact] = facts(env)
    assert fact["text"] == LITERACY and fact["source"] == "resume"
    assert LITERACY in draft["body"] and fact["id"] in draft["facts_used"]
    assert draft["status"] == "held" and "Remove the dash characters." in draft["problems"]   # copy checks still run
    assert stores(env)[1].send_record(OWNER, draft["id"]) is None
    nothing_sent(env, calls)


def test_an_excerpt_from_a_word_file_without_dashes_passes_the_copy_checks(env):
    client, csrf = ready(env)
    save_reviewed(client, csrf, reviewed_text(upload(client, csrf, files.docx(), "jordan.docx", DOCX_TYPE)))
    assert client.post(excerpt_url(env, RETREATS, "approve"), data={"csrf": csrf}).status_code == 303
    draft = maple_draft(env, client, csrf)
    assert RETREATS in draft["body"] and draft["status"] == "proposed"


# ------------------------------------------------------------- filled-circle bullets and nonbreaking spaces (2026-12-18)
CIRCLE, NBSP = files.FILLED_CIRCLE, files.NBSP
TUTORING = "Ran weekly literacy tutoring for 30 adult learners at a public library."
GUIDE = "Wrote a volunteer training guide with three short modules."
SURVEY = "Designed an intake survey for a fictional\u00a0community literacy program."   # internal NBSP kept


@pytest.mark.parametrize("line, excerpt", [
    (f"{CIRCLE} {TUTORING}", TUTORING),                 # the filled circle
    (f"\u2022{NBSP}{GUIDE}", GUIDE),                    # a standard bullet, then a nonbreaking space
    (f"{CIRCLE}{NBSP}{SURVEY}", SURVEY),                # both, with a nonbreaking space inside the text too
    (f"  {CIRCLE}{NBSP}{NBSP}{TUTORING}", TUTORING),    # indented, two nonbreaking spaces
], ids=["circle", "bullet-nbsp", "circle-nbsp", "indented"])
def test_filled_circle_and_nonbreaking_space_bullets_give_the_exact_slice(line, excerpt):
    from gambit.outreach.resume_reader import find_excerpts
    body = f"Volunteer work\r\n{line}\r\n"
    [found] = find_excerpts(body)
    assert found.text == excerpt == body[found.start:found.end]
    assert "Volunteer work" in found.context


def test_the_older_bullet_formats_and_limits_still_hold():
    from gambit.outreach.resume_reader import find_excerpts
    body = "\n".join(["- Led a fictional evaluation of a reading program.", "* Ran four fictional focus groups.",
                      "1. Wrote a fictional final report.", f"{CIRCLE}{NBSP}Too short.", f"{CIRCLE} " + "word " * 60,
                      f"{CIRCLE}No space after the mark here at all."])
    assert [e.text for e in find_excerpts(body)] == ["Led a fictional evaluation of a reading program.",
                                                      "Ran four fictional focus groups.", "Wrote a fictional final report."]


def test_a_pasted_resume_with_filled_circles_and_nonbreaking_spaces_keeps_its_spacing(env):
    client, csrf = ready(env)
    body = f"Volunteer work\n{CIRCLE}{NBSP}{SURVEY}\n\u2022{NBSP}{GUIDE}\n"
    paste(client, csrf, body)
    saved = resumes(env).get(OWNER)
    assert [e["text"] for e in saved["excerpts"]] == [SURVEY, GUIDE]
    assert NBSP in saved["excerpts"][0]["text"]                                   # internal spacing preserved
    assert all(e["status"] == "pending" for e in saved["excerpts"])


def test_a_filled_circle_pdf_goes_through_review_and_save_with_exact_unapproved_excerpts(env):
    client, csrf = ready(env)
    data = files.filled_circle_pdf(("JORDAN ELLIS, Independent Program Evaluator, Fresno, CA", "Volunteer work",
                                    f"{CIRCLE}{NBSP}{TUTORING}", f"{CIRCLE} {GUIDE}"))
    with outbound_blocked() as calls:
        response = upload(client, csrf, data, "jordan-circles.pdf")
        assert response.status_code == 200 and resumes(env).get(OWNER) is None
        reviewed = reviewed_text(response)
        assert f"{CIRCLE} {TUTORING}" in reviewed                                 # the PDF reader turns NBSP into a space
        save_reviewed(client, csrf, reviewed)
    saved = resumes(env).get(OWNER)
    assert saved["text"] == reviewed
    assert [e["text"] for e in saved["excerpts"]] == [TUTORING, GUIDE]
    assert all(reviewed[e["start"]:e["end"]] == e["text"] for e in saved["excerpts"])
    assert all(e["status"] == "pending" for e in saved["excerpts"])
    assert facts(env) == [] and all_drafts(stores(env)[1]) == []
    assert client.post(excerpt_url(env, TUTORING, "approve"), data={"csrf": csrf}).status_code == 303
    assert [f["text"] for f in facts(env)] == [TUTORING]                         # only after the explicit approval
    nothing_sent(env, calls)


def test_a_saved_resume_is_not_reread_until_the_user_replaces_it(env):
    client, csrf = ready(env)
    store = resumes(env)
    # A résumé saved before this change: its excerpt rows were found then and stay exactly as stored.
    assert store.add(OWNER, f"Volunteer work\n{CIRCLE} {TUTORING}\n")
    with store._open() as conn:
        conn.execute("DELETE FROM excerpts WHERE owner_id = ?", (OWNER,))
    before = store.get(OWNER)
    assert before["excerpts"] == []
    page(client)
    assert store.get(OWNER) == before                                             # viewing the page changes nothing
