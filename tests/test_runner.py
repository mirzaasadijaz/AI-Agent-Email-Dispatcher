import csv
import io
import threading

import pytest

from dispatcher.campaign import ApprovalError, Plan, approve
from dispatcher.mailer import Failure
from dispatcher.recipients import Recipient, RejectedEntry
from dispatcher.report import summarize, to_csv
from dispatcher.runner import (
    ACCEPTED,
    FAILED,
    PENDING,
    SIMULATED,
    SKIPPED,
    UNKNOWN,
    CampaignRun,
    send_test,
)
from tests.conftest import FakeTransport, error, make_draft, people, run_campaign


def statuses(snapshot):
    return [r.status for r in snapshot.records]


def test_all_accepted_and_connection_closed(store):
    transport = FakeTransport()
    snapshot = run_campaign(store, transport)
    assert statuses(snapshot) == [ACCEPTED] * 3
    assert transport.closed and not snapshot.running and snapshot.note == ""


def test_dry_run_never_creates_a_real_transport(store):
    def forbidden():
        raise AssertionError("A dry run asked for the real transport")

    plan = Plan(make_draft(policy={"dry_run": True}))
    run = CampaignRun(plan, approve(plan, True), store, forbidden)
    run.run()
    assert statuses(run.snapshot()) == [SIMULATED] * 3
    assert store.sent_last_24h("sender@example.com") == 0
    record = send_test(plan, plan.recipients[0], "me@example.com", store, forbidden)
    assert record.status == SIMULATED


def test_same_email_is_not_sent_twice(store):
    run_campaign(store, FakeTransport())
    second = FakeTransport()
    snapshot = run_campaign(store, second)
    assert second.attempts == [] and statuses(snapshot) == [SKIPPED] * 3
    assert "already accepted" in snapshot.records[0].reason


def test_changed_text_or_explicit_resend_is_allowed(store):
    run_campaign(store, FakeTransport())
    assert statuses(run_campaign(store, FakeTransport(), make_draft(body="New text"))) == [ACCEPTED] * 3
    assert statuses(run_campaign(store, FakeTransport(), make_draft(policy={"allow_resend": True}))) == [ACCEPTED] * 3


def test_restyling_does_not_get_around_duplicate_protection(store):
    run_campaign(store, FakeTransport())
    assert statuses(run_campaign(store, FakeTransport(), make_draft(template="<b>{{content}}</b>"))) == [SKIPPED] * 3


def test_transient_failure_is_retried_with_growing_delay(store):
    waits = []
    transport = FakeTransport({"person0@example.com": [error(Failure.TRANSIENT)] * 2})
    snapshot = run_campaign(store, transport, make_draft(recipients=people(1)), wait=lambda s: waits.append(s))
    assert statuses(snapshot) == [ACCEPTED] and snapshot.records[0].attempts == 3
    assert waits == [5.0, 15.0]


def test_retries_are_bounded(store):
    transport = FakeTransport({"person0@example.com": [error(Failure.TRANSIENT)] * 10})
    snapshot = run_campaign(store, transport, make_draft(recipients=people(1), policy={"max_retries": 1}))
    assert statuses(snapshot) == [FAILED] and len(transport.attempts) == 2


def test_permanent_failure_is_not_retried_and_others_continue(store):
    transport = FakeTransport({"person0@example.com": [error(Failure.PERMANENT, "no such user")]})
    snapshot = run_campaign(store, transport)
    assert statuses(snapshot) == [FAILED, ACCEPTED, ACCEPTED]
    assert transport.attempts.count("person0@example.com") == 1
    assert snapshot.records[0].reason == "no such user"


def test_failed_recipient_can_be_tried_again_later(store):
    run_campaign(store, FakeTransport({"person0@example.com": [error(Failure.PERMANENT)]}))
    assert statuses(run_campaign(store, FakeTransport())) == [ACCEPTED, SKIPPED, SKIPPED]


def test_ambiguous_send_is_never_repeated(store):
    transport = FakeTransport({"person0@example.com": [error(Failure.AMBIGUOUS)]})
    assert statuses(run_campaign(store, transport)) == [UNKNOWN, ACCEPTED, ACCEPTED]
    assert transport.attempts.count("person0@example.com") == 1
    later = FakeTransport()
    snapshot = run_campaign(store, later)
    assert later.attempts == [] and "unknown outcome" in snapshot.records[0].reason


def test_unexpected_exception_counts_as_ambiguous(store):
    transport = FakeTransport({"person0@example.com": [KeyError("bug")]})
    assert statuses(run_campaign(store, transport))[0] == UNKNOWN


def test_a_crash_mid_send_blocks_the_next_attempt(store):
    plan = Plan(make_draft())
    store.claim(plan.message_key(plan.recipients[0]), plan.sender_email, 100)
    assert statuses(run_campaign(store, FakeTransport())) == [SKIPPED, ACCEPTED, ACCEPTED]


def test_quota_stops_the_run(store):
    transport = FakeTransport({"person1@example.com": [error(Failure.QUOTA, "daily limit")]})
    snapshot = run_campaign(store, transport)
    assert statuses(snapshot) == [ACCEPTED, FAILED, PENDING]
    assert "daily limit" in snapshot.note


def test_login_failure_stops_before_anyone_is_emailed(store):
    snapshot = run_campaign(store, FakeTransport(connect_errors=[error(Failure.SETUP, "bad login")]))
    assert statuses(snapshot) == [FAILED, PENDING, PENDING]


def test_repeated_connection_problems_stop_the_run(store):
    failures = {p.email: [error(Failure.TRANSIENT)] for p in people(5)}
    snapshot = run_campaign(
        store, FakeTransport(failures), make_draft(recipients=people(5), policy={"max_retries": 0})
    )
    assert statuses(snapshot) == [FAILED] * 3 + [PENDING] * 2


def test_per_run_limit(store):
    snapshot = run_campaign(store, FakeTransport(), make_draft(policy={"max_per_run": 2}))
    assert statuses(snapshot) == [ACCEPTED, ACCEPTED, PENDING]
    assert "per run" in snapshot.note
    # The next run continues where this one ended.
    assert statuses(run_campaign(store, FakeTransport(), make_draft(policy={"max_per_run": 2})))[2] == ACCEPTED


def test_daily_limit_spans_runs(store):
    policy = {"max_per_day": 4}
    run_campaign(store, FakeTransport(), make_draft(policy=policy))
    snapshot = run_campaign(store, FakeTransport(), make_draft(body="Second", policy=policy))
    assert statuses(snapshot) == [ACCEPTED, PENDING, PENDING]
    assert "24 hours" in snapshot.note


def test_concurrent_claims_get_one_winner(store):
    claims, barrier = [], threading.Barrier(8)

    def claim():
        barrier.wait()
        claims.append(store.claim("same", "sender@example.com", 100))

    threads = [threading.Thread(target=claim) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(c.id is not None for c in claims) == 1


def test_delay_between_live_emails(store):
    waits = []
    run_campaign(store, FakeTransport(), make_draft(policy={"delay_seconds": 7}), wait=lambda s: waits.append(s))
    assert waits == [7, 7]


def test_suppression_is_enforced_before_and_during_a_run(store):
    store.suppress("PERSON0@example.com", "asked")
    transport = FakeTransport()
    snapshot = run_campaign(store, transport, before=lambda run: store.suppress("person1@example.com"))
    assert transport.attempts == ["person2@example.com"]
    assert snapshot.count(SKIPPED) == 2


def test_suppression_list_round_trip(store):
    assert store.suppress("a@example.com") and not store.suppress("A@example.com")
    assert store.is_suppressed("A@EXAMPLE.com")
    store.unsuppress("a@example.com")
    assert store.suppressed() == []


def test_stop_leaves_the_rest_pending(store):
    transport = FakeTransport()
    snapshot = run_campaign(store, transport, before=lambda run: run.stop())
    assert statuses(snapshot) == [PENDING] * 3 and transport.attempts == []


def test_a_run_cannot_start_twice(store):
    plan = Plan(make_draft())
    run = CampaignRun(plan, approve(plan, True), store, FakeTransport)
    run.start()
    with pytest.raises(ApprovalError):
        run.start()
    run.join(5)


def test_test_email(store):
    transport = FakeTransport()
    plan = Plan(make_draft())
    record = send_test(plan, plan.recipients[1], "me@example.com", store, lambda: transport)
    recipient, message = transport.sent[0]
    assert record.status == ACCEPTED and recipient == "me@example.com"
    assert message["Subject"] == "[Test] Hello Person 1" and message["To"] == "me@example.com"
    # A test does not use up the campaign.
    assert statuses(run_campaign(store, FakeTransport())) == [ACCEPTED] * 3
    store.suppress("me@example.com")
    assert send_test(plan, plan.recipients[1], "me@example.com", store, lambda: transport).status == SKIPPED


def test_ledger_stores_no_addresses_or_content(store):
    run_campaign(store, FakeTransport())
    raw = store.path.read_bytes()
    for private in (b"person0@example.com", b"sender@example.com", b"Hello Person"):
        assert private not in raw


def test_report_summary_and_csv(store):
    store.suppress("person2@example.com")
    transport = FakeTransport({"person0@example.com": [error(Failure.PERMANENT, "=cmd()")]})
    draft = make_draft(recipients=[*people(3), Recipient("x@example.com", "+SUM(1)")])
    snapshot = run_campaign(store, transport, draft)
    duplicate = RejectedEntry("person1@example.com", "Already in the list.")
    summary = summarize(snapshot, duplicates=1)
    assert summary == {
        "Total recipients": 4, "Pending": 0, ACCEPTED: 2, FAILED: 1, UNKNOWN: 0, SKIPPED: 1, "Duplicates removed": 1,
    }
    lines = list(csv.reader(io.StringIO(to_csv(snapshot, [duplicate]).decode("utf-8-sig"))))
    assert len(lines) == 6
    assert lines[1][3] == "'=cmd()" and lines[3][1] == "'+SUM(1)"
