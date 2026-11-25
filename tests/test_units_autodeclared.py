"""Step 18 (2026-10-14): when a profit and loss states its own units ("USD actual dollars", "in thousands"), the upload uses them:
the owner is not asked to choose units the file already declared. A file that declares nothing still needs the owner's choice, an
owner's own choice at upload wins, and a choice that contradicts the file is still flagged. Owner live test: the supplied
Solwise_Live_Test_PnL.csv declares "USD actual dollars" in its notes but the page still blocked on choosing units. Synthetic."""
import re

from test_upload_check_web import alice, check_path, env, post, saved_reports, text, upload  # noqa: F401

BODY = "Sales,1000,1100,1200\nCost of goods sold,400,440,480\nRent,100,100,100\n"


def sheet(note="Accrual basis; USD actual dollars; monthly amounts"):
    return ("Account,Apr 2026,May 2026,Jun 2026,Notes\nReport,Profit and Loss,,," + note + "\n" + BODY).encode()


def words(response) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", text(response)).split())


def test_a_declared_unit_is_used_without_asking(env, alice):
    path = check_path(upload(env, alice, sheet()))
    assert "Choose the units" not in words(alice.get(path))
    post(env, alice, path + "/answers", {"ans:periods:calendar": "yes"})
    assert post(env, alice, path + "/analyse").status_code == 302 and len(saved_reports(env, alice)) == 1


def test_thousands_declared_by_the_file_are_used_too(env, alice):
    path = check_path(upload(env, alice, sheet(note="USD in thousands")))
    post(env, alice, path + "/answers", {"ans:periods:calendar": "yes"})
    saved = post(env, alice, path + "/analyse")
    assert saved.status_code == 302
    assert "1,000,000.00" in words(alice.get(saved.headers["Location"])) or "$1M" in words(alice.get(saved.headers["Location"]))


def test_a_file_that_declares_no_unit_still_needs_the_owners_choice(env, alice):
    path = check_path(upload(env, alice, sheet(note="monthly amounts")))
    post(env, alice, path + "/answers", {"ans:periods:calendar": "yes"})
    assert post(env, alice, path + "/analyse").status_code == 400


def test_the_owners_own_choice_at_upload_wins_and_a_contradiction_is_still_flagged(env, alice):
    path = check_path(upload(env, alice, sheet(), units="1000"))          # the file says whole dollars, the owner says thousands
    post(env, alice, path + "/answers", {"ans:periods:calendar": "yes"})
    assert post(env, alice, path + "/analyse").status_code == 400 and saved_reports(env, alice) == []
