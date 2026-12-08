"""The contact page shows each outgoing message's real status, as the inbox does (live 2026-12-07: a cancelled agent reply
read "Email sent" there, and was reported as delivered)."""

from __future__ import annotations

from cryptography.fernet import Fernet


def test_contact_page_shows_the_real_send_status(tmp_path):
    from test_agency_web import AgencyEnv
    env = AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                         "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    contact = env.svc.create_contact(actor, agency, c, first_name="Bo", email="bo@customer.example")
    rt = env.app.config["MESSAGING_RUNTIME"]
    with rt.crm.transaction() as conn:
        conv = rt.msg.conversation_for(conn, agency, c, contact)
        for subject, status, error in (("Hello", "sent", ""), ("Good to hear from you", "cancelled", "appointment cancelled"),
                                       ("Tomorrow", "queued", ""), ("Oops", "failed", "bounced")):
            conn.execute("INSERT INTO messages (agency_id, client_id, conversation_id, channel, direction, subject, body, "
                         "status, error, at) VALUES (?, ?, ?, 'email', 'out', ?, 'x', ?, ?, '2026-12-07T10:00:00')",
                         (agency, c, conv, subject, status, error))
    page = client.get(f"/agency/c/{c}/contacts/{contact}").get_data(as_text=True)
    assert "Email sent: Hello" in page
    assert "Email cancelled (appointment cancelled): Good to hear from you" in page
    assert "Email waiting to send: Tomorrow" in page
    assert "Email not sent (bounced): Oops" in page
    assert "Email sent: Good to hear from you" not in page
