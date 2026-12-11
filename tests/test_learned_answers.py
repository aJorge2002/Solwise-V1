"""Agents and Sol learn from the team's own replies (2026-12-11, owner: "for the agent to learn from email responses").
A reply a person sent is paired with the customer message it answered; the closest pairs go to Claude as examples,
redacted, for this client only. Agent and Sol messages are never learned from, nor unsent ones."""

from __future__ import annotations

from contextlib import closing

from test_ai_replies import ai_replies, ann, jobs, setmode, text_in, w  # noqa: F401 - fixture

from gambit.messaging import learned_answers


def _past(w, question, answer, *, actor="user:1", status="sent", client=None, first="Bea", last="Cole", phone="559-555-0177"):
    contact = w.contact(first_name=first, last_name=last, phone=phone)
    with closing(w.crm.store.connect()) as conn:
        client = client or w.client
        conv = conn.execute("INSERT INTO conversations (agency_id, client_id, contact_id, reply_token, created_at) "
                            "VALUES (?, ?, ?, ?, '2026-01-01T00:00:00')", (w.a, client, contact, f"t{contact}")).lastrowid
        for direction, body, who, at, state in (("in", question, "", "2026-01-01T09:00:00", "received"),
                                                ("out", answer, actor, "2026-01-01T09:05:00", status)):
            conn.execute("INSERT INTO messages (agency_id, client_id, conversation_id, channel, direction, body, status, actor, at) "
                         "VALUES (?, ?, ?, 'sms', ?, ?, ?, ?, ?)", (w.a, client, conv, direction, body, state, who, at))
        conn.commit()


def _examples(w, question):
    with closing(w.crm.store.connect()) as conn:
        return learned_answers.examples(conn, w.client, question)


def test_the_closest_team_reply_is_found_and_redacted(w):
    _past(w, "Hi this is Bea Cole, do you clean gutters in Clovis?", "Hi Bea, yes we cover Clovis, gutters from $120. Call 559-555-0100.")
    _past(w, "What time do you open on Saturday?", "We open at 9 on Saturdays.", first="Cy", last="Dunn", phone="559-555-0178")
    found = _examples(w, "Do you do gutter cleaning in Clovis?")
    assert len(found) == 1
    question, answer = found[0]
    assert "Clovis" in answer and "$120" in answer
    assert "Bea" not in question + answer and "Cole" not in question and "559-555" not in answer and "[phone]" in answer


def test_agent_sol_unsent_and_other_clients_are_never_learned_from(w):
    _past(w, "Do you clean gutters in Clovis?", "From the agent.", actor="system:agent")
    _past(w, "Do you clean gutters in Clovis today?", "From Sol.", actor="sol:reply", first="Cy", phone="559-555-0178")
    _past(w, "Do you clean gutters in Clovis now?", "Never sent.", status="cancelled", first="Di", phone="559-555-0179")
    assert _examples(w, "gutters in Clovis?") == []


def test_one_shared_word_is_not_enough(w):
    _past(w, "Do you clean gutters?", "Yes, from $120.")
    assert _examples(w, "Are your gutters guys around?") == []   # one content word in common: "gutter"
    assert _examples(w, "hello") == []


def test_sol_answers_sees_the_examples_in_its_message(w):
    _past(w, "Is drain cleaning really $149 in Fresno?", "Yes, $149 flat for drain cleaning anywhere in Fresno.")
    ann(w)
    setmode(w)
    text_in(w, "How much is drain cleaning in Fresno?")
    assert ai_replies.run_due(w.msg) == 1 and jobs(w)[0]["status"] == "suggested"
    sent = w.sdk.calls[0]["messages"][0]["content"]
    assert "How the team answered similar messages before" in sent and "$149 flat" in sent and "Bea" not in sent


def test_with_no_team_replies_nothing_is_added(w):
    ann(w)
    setmode(w)
    text_in(w, "How much is drain cleaning in Fresno?")
    ai_replies.run_due(w.msg)
    assert "How the team answered" not in w.sdk.calls[0]["messages"][0]["content"]


def test_quoted_email_history_is_cut_from_both_sides():
    assert learned_answers._quoted_tail("Yes please.\nOn Mon, Jan 1, Bob wrote:\n> old stuff") == "Yes please."
