"""Sends an approved plan in a background thread, so page reruns cannot repeat or cut it off."""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, replace
from typing import Callable, List, Optional

from dispatcher import storage
from dispatcher.campaign import Approval, ApprovalError, Plan
from dispatcher.mailer import DryRunTransport, Failure, SendError, Transport
from dispatcher.recipients import Recipient
from dispatcher.redaction import get_logger
from dispatcher.storage import Store

PENDING = "Pending"
ACCEPTED = "Accepted by SMTP"
SIMULATED = "Simulated (dry run)"
FAILED = "Failed"
UNKNOWN = "Outcome unknown"
SKIPPED = "Skipped"

MAX_CONNECTION_PROBLEMS = 3
log = get_logger()


@dataclass
class Record:
    email: str
    name: str
    status: str = PENDING
    reason: str = ""
    attempts: int = 0
    finished_at: Optional[float] = None


@dataclass(frozen=True)
class Snapshot:
    records: List[Record]
    running: bool
    dry_run: bool
    note: str
    subject: str
    started_at: float
    finished_at: Optional[float]

    def count(self, *statuses: str) -> int:
        return sum(1 for record in self.records if record.status in statuses)


class CampaignRun:
    def __init__(
        self,
        plan: Plan,
        approval: Approval,
        store: Store,
        transport_factory: Callable[[], Transport],
        wait: Optional[Callable[[float], bool]] = None,
    ) -> None:
        if plan.errors:
            raise ApprovalError("The email still has problems to fix.")
        approval.consume(plan)
        self.plan = plan
        self.policy = plan.policy
        self.store = store
        # A dry run never receives the real transport.
        self._transport: Transport = DryRunTransport() if self.policy.dry_run else transport_factory()
        self._stop = threading.Event()
        self._wait = wait or self._stop.wait
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._note = ""
        self._started = time.time()
        self._finished: Optional[float] = None
        self._records = [Record(r.email, r.name) for r in plan.recipients]
        self._skipped = [
            Record(r.email, r.name, SKIPPED, "On the suppression list.", 0, self._started) for r in plan.suppressed
        ]

    def start(self) -> None:
        with self._lock:
            if self._thread is not None:
                raise ApprovalError("This campaign has already started.")
            self._thread = threading.Thread(target=self.run, name="campaign", daemon=True)
        self._thread.start()

    def join(self, timeout: Optional[float] = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def stop(self) -> None:
        self._stop.set()

    def snapshot(self) -> Snapshot:
        with self._lock:
            return Snapshot(
                records=[replace(r) for r in self._records + self._skipped],
                running=self._finished is None,
                dry_run=self.policy.dry_run,
                note=self._note,
                subject=self.plan.subject_template,
                started_at=self._started,
                finished_at=self._finished,
            )

    def _set(self, record: Record, status: str, reason: str = "") -> None:
        with self._lock:
            record.status, record.reason, record.finished_at = status, reason, time.time()

    def run(self) -> None:
        note = ""
        try:
            note = self._run()
        except Exception:
            log.exception("The campaign stopped unexpectedly")
            note = "The run stopped because of an unexpected error. Remaining emails were not sent."
        finally:
            try:
                self._transport.close()
            except Exception:
                log.exception("Closing the connection failed")
            with self._lock:
                self._note = note
                self._finished = time.time()

    def _run(self) -> str:
        attempted = problems = 0
        for recipient, record in zip(self.plan.recipients, self._records, strict=True):
            if self._stop.is_set():
                return "Stopped by you. Remaining emails were not sent."
            if self.store.is_suppressed(recipient.email):
                self._set(record, SKIPPED, "On the suppression list.")
                continue
            if attempted >= self.policy.max_per_run:
                return f"The limit of {self.policy.max_per_run} emails per run was reached."

            key = self.plan.message_key(recipient)
            claim_id = None
            if self.policy.dry_run:
                if self.store.previous_status(key) and not self.policy.allow_resend:
                    self._set(record, SKIPPED, _duplicate_reason(self.store.previous_status(key)))
                    continue
                if self.store.sent_last_24h(self.plan.sender_email) + attempted >= self.policy.max_per_day:
                    return self._daily_note()
            else:
                if attempted and self._wait(self.policy.delay_seconds):
                    return "Stopped by you. Remaining emails were not sent."
                claim = self.store.claim(key, self.plan.sender_email, self.policy.max_per_day, self.policy.allow_resend)
                if claim.limit_reached:
                    return self._daily_note()
                if claim.id is None:
                    self._set(record, SKIPPED, _duplicate_reason(claim.previous_status))
                    continue
                claim_id = claim.id

            attempted += 1
            error = self._deliver(recipient, record)
            if error is None:
                problems = 0
                self._finish(claim_id, storage.ACCEPTED)
                self._set(record, SIMULATED if self.policy.dry_run else ACCEPTED)
                continue

            ambiguous = error.kind is Failure.AMBIGUOUS
            self._finish(claim_id, storage.UNKNOWN if ambiguous else storage.FAILED)
            self._set(record, UNKNOWN if ambiguous else FAILED, error.reason)
            if error.kind in (Failure.QUOTA, Failure.SETUP):
                return f"The run stopped early. {error.reason}"
            problems = problems + 1 if error.kind in (Failure.AMBIGUOUS, Failure.TRANSIENT) else 0
            if problems >= MAX_CONNECTION_PROBLEMS:
                return "The run stopped after repeated connection problems. Remaining emails were not sent."
        return ""

    def _daily_note(self) -> str:
        return f"The limit of {self.policy.max_per_day} emails in 24 hours was reached."

    def _finish(self, claim_id: Optional[int], status: str) -> None:
        if claim_id is not None:
            self.store.finish(claim_id, status)

    def _deliver(self, recipient: Recipient, record: Record) -> Optional[SendError]:
        try:
            message = self.plan.build_message(self.plan.render(recipient))
        except Exception as exc:
            log.exception("Building a message failed")
            return SendError(Failure.PERMANENT, f"The email could not be built ({type(exc).__name__}).")
        for attempt in range(self.policy.max_retries + 1):
            with self._lock:
                record.attempts = attempt + 1
            try:
                self._transport.connect()
                self._transport.send(message, self.plan.sender_email, recipient.email)
                return None
            except SendError as exc:
                error = exc
            except Exception as exc:
                # Not a failure we understand, so assume the message may have left.
                log.exception("Sending failed unexpectedly")
                return SendError(Failure.AMBIGUOUS, f"Unexpected error while sending ({type(exc).__name__}).")
            if error.kind is not Failure.TRANSIENT or attempt == self.policy.max_retries:
                return error
            if self._wait(5.0 * 3 ** attempt):
                return error
        return None


def _duplicate_reason(previous: str) -> str:
    if previous == storage.ACCEPTED:
        return "This exact email was already accepted for this person."
    return "An earlier attempt has an unknown outcome, so it was not repeated."


def send_test(
    plan: Plan, sample: Recipient, address: str, store: Store, transport_factory: Callable[[], Transport]
) -> Record:
    """Send one [Test] copy to ``address``, personalised as ``sample``."""
    record = Record(address, sample.name, attempts=1)
    if plan.errors:
        raise ApprovalError("Fix the listed problems before sending a test.")
    if store.is_suppressed(address):
        record.status, record.reason = SKIPPED, "On the suppression list."
        return record
    email = plan.render(sample, subject_prefix="[Test] ")
    email = replace(email, recipient=Recipient(email=address, name=""))
    message = plan.build_message(email)
    policy = plan.policy
    transport: Transport = DryRunTransport() if policy.dry_run else transport_factory()
    claim_id = None
    if not policy.dry_run:
        claim = store.claim(f"test-{uuid.uuid4().hex}", plan.sender_email, policy.max_per_day)
        if claim.limit_reached:
            record.reason = f"The limit of {policy.max_per_day} emails in 24 hours was reached."
            return record
        claim_id = claim.id
    outcome, ledger = (SIMULATED if policy.dry_run else ACCEPTED), storage.ACCEPTED
    try:
        transport.connect()
        transport.send(message, plan.sender_email, address)
    except SendError as exc:
        ambiguous = exc.kind is Failure.AMBIGUOUS
        outcome, ledger = (UNKNOWN, storage.UNKNOWN) if ambiguous else (FAILED, storage.FAILED)
        record.reason = exc.reason
    finally:
        transport.close()
    if claim_id is not None:
        store.finish(claim_id, ledger)
    record.status, record.finished_at = outcome, time.time()
    return record
