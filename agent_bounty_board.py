# { "Depends": "py-genlayer:1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6" }

from genlayer import *
import json


def _epoch_seconds(iso: str) -> int:
    """Parse an ISO-8601 UTC timestamp ("YYYY-MM-DDTHH:MM:SS[.f]Z") to
    Unix epoch seconds. Manual civil-date arithmetic: deterministic and
    identical on every validator."""
    y = int(iso[0:4])
    mo = int(iso[5:7])
    d = int(iso[8:10])
    hh = int(iso[11:13])
    mm = int(iso[14:16])
    ss = int(iso[17:19])
    yy = y - (1 if mo <= 2 else 0)
    era = (yy if yy >= 0 else yy - 399) // 400
    yoe = yy - era * 400
    mp = (mo + 9) % 12
    doy = (153 * mp + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    days = era * 146097 + doe - 719468
    return days * 86400 + hh * 3600 + mm * 60 + ss


def _now() -> int:
    """Transaction time as epoch seconds. gl.message carries no
    timestamp; gl.message_raw['datetime'] is fixed for the transaction
    and therefore identical on every validator."""
    return _epoch_seconds(str(gl.message_raw["datetime"]))


MAX_FETCH_FAILURES = 3
MIN_CLAIM_WINDOW = 60
MAX_CLAIM_WINDOW = 30 * 86400


class AgentBountyBoard(gl.Contract):
    """A bounty board whose payouts are judged by GenLayer validators.

    A poster locks GEN in escrow together with public acceptance criteria
    (the bounty's "genesis prompt": what good work looks like, stated up
    front) and a claim window. A worker claims the bounty and submits a
    public evidence URL. Anyone can then trigger verification: validators
    fetch the evidence page themselves and judge, under the Equivalence
    Principle, whether the submission meets the criteria. A consensus
    "met" verdict pays the worker; a "not met" verdict refunds the
    poster. Settlement never trusts a caller-supplied verdict, so
    agent-to-agent deals get a fair, neutral judge instead of the
    poster's say-so.

    Escrow can never lock forever, in any state:
    - OPEN: the poster can cancel for a full refund.
    - CLAIMED with unreachable evidence: a failed evidence fetch is
      counted, not fatal. The worker may replace the evidence URL at
      any time while CLAIMED (replace_evidence), and after
      MAX_FETCH_FAILURES failed fetches the escrow auto-refunds to the
      poster.
    - CLAIMED past its claim deadline: the poster can reclaim the
      escrow (cancel_claimed), so a worker who stalls or vanishes
      cannot hold the funds hostage.
    A poster cannot claim their own bounty, and verdict parsing fails
    closed: only a JSON object with a real boolean "met" can settle.

    Evolved from MilestoneEscrow (single milestone, settled RELEASED
    end-to-end on StudioNet): same judging core, generalized to many
    concurrent bounties with worker claims and a public board view.
    """

    next_id: u256
    poster: TreeMap[u256, Address]
    criteria: TreeMap[u256, str]
    amount: TreeMap[u256, u256]
    status: TreeMap[u256, str]  # OPEN | CLAIMED | PAID | REFUNDED
    worker: TreeMap[u256, Address]
    evidence_url: TreeMap[u256, str]
    verdict_reason: TreeMap[u256, str]
    claim_window: TreeMap[u256, u256]
    claim_deadline: TreeMap[u256, u256]
    fetch_failures: TreeMap[u256, u256]
    evidence_replacements: TreeMap[u256, u256]
    claimable: TreeMap[Address, u256]

    def __init__(self):
        # TreeMap storage fields are initialized by the GenVM storage
        # layout; assigning fresh TreeMap() instances here breaks the
        # per-field type descriptors when several map types coexist.
        self.next_id = u256(1)

    @gl.public.write.payable
    def post_bounty(self, criteria: str, claim_window_seconds: u256) -> int:
        assert gl.message.value > u256(0), "escrow GEN with the bounty"
        assert len(criteria.strip()) >= 20, "criteria too vague to judge"
        assert len(criteria) <= 1000, "criteria too long"
        window = int(claim_window_seconds)
        assert MIN_CLAIM_WINDOW <= window <= MAX_CLAIM_WINDOW, "claim window must be 60s to 30d"
        bounty_id = self.next_id
        self.next_id = bounty_id + u256(1)
        self.poster[bounty_id] = gl.message.sender_address
        self.criteria[bounty_id] = criteria
        self.amount[bounty_id] = gl.message.value
        self.status[bounty_id] = "OPEN"
        self.evidence_url[bounty_id] = ""
        self.verdict_reason[bounty_id] = ""
        self.claim_window[bounty_id] = claim_window_seconds
        self.claim_deadline[bounty_id] = u256(0)
        self.fetch_failures[bounty_id] = u256(0)
        self.evidence_replacements[bounty_id] = u256(0)
        return int(bounty_id)

    @gl.public.write
    def submit_work(self, bounty_id: u256, evidence_url: str):
        assert self.status.get(bounty_id, "") == "OPEN", "bounty not open"
        assert gl.message.sender_address != self.poster[bounty_id], "poster cannot claim own bounty"
        assert evidence_url.startswith("https://"), "evidence must be a public https URL"
        assert len(evidence_url) <= 500, "evidence URL too long"
        self.worker[bounty_id] = gl.message.sender_address
        self.evidence_url[bounty_id] = evidence_url
        self.status[bounty_id] = "CLAIMED"
        self.claim_deadline[bounty_id] = u256(_now() + int(self.claim_window[bounty_id]))
        self.fetch_failures[bounty_id] = u256(0)

    @gl.public.write
    def replace_evidence(self, bounty_id: u256, new_evidence_url: str):
        """The claiming worker may swap in a working evidence URL while
        the bounty is CLAIMED (e.g. the first URL turned out to be
        unreachable). The claim deadline does not move, so replacement
        cannot stall the poster indefinitely; the fetch-failure counter
        resets for the new URL."""
        assert self.status.get(bounty_id, "") == "CLAIMED", "only claimed bounties can replace evidence"
        assert gl.message.sender_address == self.worker[bounty_id], "only the claiming worker can replace evidence"
        assert new_evidence_url.startswith("https://"), "evidence must be a public https URL"
        assert len(new_evidence_url) <= 500, "evidence URL too long"
        self.evidence_url[bounty_id] = new_evidence_url
        self.fetch_failures[bounty_id] = u256(0)
        self.evidence_replacements[bounty_id] = (
            self.evidence_replacements.get(bounty_id, u256(0)) + u256(1)
        )
        self.verdict_reason[bounty_id] = "Evidence URL replaced by worker; awaiting verification."

    @gl.public.write
    def cancel_bounty(self, bounty_id: u256):
        assert self.status.get(bounty_id, "") == "OPEN", "only open bounties can be cancelled"
        assert gl.message.sender_address == self.poster[bounty_id], "only poster can cancel"
        self.status[bounty_id] = "REFUNDED"
        poster = self.poster[bounty_id]
        self.claimable[poster] = self.claimable.get(poster, u256(0)) + self.amount[bounty_id]
        self.verdict_reason[bounty_id] = "Cancelled by poster before any submission."

    @gl.public.write
    def cancel_claimed(self, bounty_id: u256):
        """Poster exit for a CLAIMED bounty whose claim deadline has
        passed without settlement (worker stalled, vanished, or never
        produced reachable evidence). Refunds the full escrow."""
        assert self.status.get(bounty_id, "") == "CLAIMED", "only claimed bounties use cancel_claimed"
        assert gl.message.sender_address == self.poster[bounty_id], "only poster can cancel"
        assert _now() > int(self.claim_deadline[bounty_id]), "claim deadline not reached yet"
        self.status[bounty_id] = "REFUNDED"
        poster = self.poster[bounty_id]
        self.claimable[poster] = self.claimable.get(poster, u256(0)) + self.amount[bounty_id]
        self.verdict_reason[bounty_id] = "Claim deadline passed without settlement; escrow refunded to poster."

    @gl.public.write
    def verify(self, bounty_id: u256):
        assert self.status.get(bounty_id, "") == "CLAIMED", "no submission to judge"
        criteria = self.criteria[bounty_id]
        url = self.evidence_url[bounty_id]

        def judge() -> str:
            try:
                resp = gl.nondet.web.get(url)
                status = int(getattr(resp, "status", 200))
                page = resp.body.decode("utf-8", errors="ignore")
            except Exception:
                return json.dumps({
                    "fetch_failed": True, "met": False,
                    "reason": "Evidence fetch failed (network error).",
                })
            if status != 200 or len(page.strip()) == 0:
                return json.dumps({
                    "fetch_failed": True, "met": False,
                    "reason": f"Evidence fetch failed (HTTP {status}).",
                })
            task = (
                "You are judging whether a bounty submission meets the poster's "
                "public acceptance criteria, using only the evidence page below.\n"
                f"Acceptance criteria: {criteria}\n"
                f"Evidence page ({url}):\n{page[:6000]}\n"
                'Answer with JSON only: {"met": true or false, "reason": "<one sentence>"}'
            )
            raw = gl.nondet.exec_prompt(task, response_format="json")
            verdict = json.loads(raw) if isinstance(raw, str) else raw
            if not isinstance(verdict, dict):
                return json.dumps({
                    "fetch_failed": False, "met": False,
                    "reason": "Judge returned a malformed verdict.",
                    "malformed": True,
                })
            verdict["fetch_failed"] = False
            return json.dumps(verdict)

        raw = gl.eq_principle.prompt_comparative(
            judge,
            principle=(
                "Two answers are equivalent only if their 'fetch_failed' booleans "
                "are identical and their 'met' booleans are identical. "
                "The 'reason' wording may differ."
            ),
        )
        verdict = json.loads(raw) if isinstance(raw, str) else raw
        assert isinstance(verdict, dict), "validator verdict must be an object"
        fetch_failed = verdict.get("fetch_failed")
        assert isinstance(fetch_failed, bool), "validator verdict fetch_failed must be boolean"
        if fetch_failed:
            failures = int(self.fetch_failures.get(bounty_id, u256(0))) + 1
            self.fetch_failures[bounty_id] = u256(failures)
            if failures >= MAX_FETCH_FAILURES:
                self.status[bounty_id] = "REFUNDED"
                poster = self.poster[bounty_id]
                self.claimable[poster] = (
                    self.claimable.get(poster, u256(0)) + self.amount[bounty_id]
                )
                self.verdict_reason[bounty_id] = (
                    f"Evidence unreachable after {MAX_FETCH_FAILURES} fetch attempts; "
                    "escrow refunded to poster."
                )
            else:
                self.verdict_reason[bounty_id] = (
                    f"Evidence fetch failed (attempt {failures}/{MAX_FETCH_FAILURES}); "
                    "worker may replace the evidence URL."
                )
            return
        assert not verdict.get("malformed"), "validator verdict was malformed"
        met_value = verdict.get("met")
        assert isinstance(met_value, bool), "validator verdict met must be boolean"
        met = met_value
        self.verdict_reason[bounty_id] = str(verdict.get("reason", ""))[:280]
        if met:
            self.status[bounty_id] = "PAID"
            worker = self.worker[bounty_id]
            self.claimable[worker] = self.claimable.get(worker, u256(0)) + self.amount[bounty_id]
        else:
            self.status[bounty_id] = "REFUNDED"
            poster = self.poster[bounty_id]
            self.claimable[poster] = self.claimable.get(poster, u256(0)) + self.amount[bounty_id]

    @gl.public.write
    def withdraw(self):
        sender = gl.message.sender_address
        owed = self.claimable.get(sender, u256(0))
        assert owed > u256(0), "nothing claimable"
        self.claimable[sender] = u256(0)
        gl.get_contract_at(sender).emit_transfer(value=owed)

    @gl.public.view
    def get_bounty(self, bounty_id: u256) -> dict:
        return {
            "id": int(bounty_id),
            "poster": str(self.poster.get(bounty_id, Address(b"\x00" * 20))),
            "criteria": self.criteria.get(bounty_id, ""),
            "amount": int(self.amount.get(bounty_id, u256(0))),
            "status": self.status.get(bounty_id, "NONE"),
            "worker": str(self.worker.get(bounty_id, Address(b"\x00" * 20))),
            "evidence_url": self.evidence_url.get(bounty_id, ""),
            "verdict_reason": self.verdict_reason.get(bounty_id, ""),
            "claim_window_seconds": int(self.claim_window.get(bounty_id, u256(0))),
            "claim_deadline": int(self.claim_deadline.get(bounty_id, u256(0))),
            "fetch_failures": int(self.fetch_failures.get(bounty_id, u256(0))),
            "evidence_replacements": int(self.evidence_replacements.get(bounty_id, u256(0))),
        }

    @gl.public.view
    def board_size(self) -> int:
        return int(self.next_id) - 1

    @gl.public.view
    def claimable_of(self, who: Address) -> int:
        return int(self.claimable.get(who, u256(0)))
