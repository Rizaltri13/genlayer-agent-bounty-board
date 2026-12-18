# { "Depends": "py-genlayer:1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6" }

from genlayer import *
import json


class AgentBountyBoard(gl.Contract):
    """A bounty board whose payouts are judged by GenLayer validators.

    A poster locks GEN in escrow together with public acceptance criteria
    (the bounty's "genesis prompt": what good work looks like, stated up
    front). A worker claims the bounty and submits a public evidence URL.
    Anyone can then trigger verification: validators fetch the evidence
    page themselves and judge, under the Equivalence Principle, whether
    the submission meets the criteria. A consensus "met" verdict pays the
    worker; a "not met" verdict refunds the poster. Settlement never
    trusts a caller-supplied verdict, so agent-to-agent deals get a fair,
    neutral judge instead of the poster's say-so. A poster cannot claim
    their own bounty, and an unclaimed bounty can be cancelled by its
    poster for a full escrow refund, so escrow never locks forever.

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
    claimable: TreeMap[Address, u256]

    def __init__(self):
        self.next_id = u256(1)
        self.poster = TreeMap()
        self.criteria = TreeMap()
        self.amount = TreeMap()
        self.status = TreeMap()
        self.worker = TreeMap()
        self.evidence_url = TreeMap()
        self.verdict_reason = TreeMap()
        self.claimable = TreeMap()

    @gl.public.write.payable
    def post_bounty(self, criteria: str) -> int:
        assert gl.message.value > u256(0), "escrow GEN with the bounty"
        assert len(criteria.strip()) >= 20, "criteria too vague to judge"
        assert len(criteria) <= 1000, "criteria too long"
        bounty_id = self.next_id
        self.next_id = bounty_id + u256(1)
        self.poster[bounty_id] = gl.message.sender_address
        self.criteria[bounty_id] = criteria
        self.amount[bounty_id] = gl.message.value
        self.status[bounty_id] = "OPEN"
        self.evidence_url[bounty_id] = ""
        self.verdict_reason[bounty_id] = ""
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

    @gl.public.write
    def cancel_bounty(self, bounty_id: u256):
        assert self.status.get(bounty_id, "") == "OPEN", "only open bounties can be cancelled"
        assert gl.message.sender_address == self.poster[bounty_id], "only poster can cancel"
        self.status[bounty_id] = "REFUNDED"
        poster = self.poster[bounty_id]
        self.claimable[poster] = self.claimable.get(poster, u256(0)) + self.amount[bounty_id]
        self.verdict_reason[bounty_id] = "Cancelled by poster before any submission."

    @gl.public.write
    def verify(self, bounty_id: u256):
        assert self.status.get(bounty_id, "") == "CLAIMED", "no submission to judge"
        criteria = self.criteria[bounty_id]
        url = self.evidence_url[bounty_id]

        def judge() -> str:
            page = gl.nondet.web.get(url).body.decode("utf-8", errors="ignore")
            task = (
                "You are judging whether a bounty submission meets the poster's "
                "public acceptance criteria, using only the evidence page below.\n"
                f"Acceptance criteria: {criteria}\n"
                f"Evidence page ({url}):\n{page[:6000]}\n"
                'Answer with JSON only: {"met": true or false, "reason": "<one sentence>"}'
            )
            return gl.nondet.exec_prompt(task, response_format="json")

        raw = gl.eq_principle.prompt_comparative(
            judge,
            principle=(
                "Two answers are equivalent only if their 'met' booleans are identical. "
                "The 'reason' wording may differ."
            ),
        )
        verdict = json.loads(raw) if isinstance(raw, str) else raw
        assert isinstance(verdict, dict), "validator verdict must be an object"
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
        }

    @gl.public.view
    def board_size(self) -> int:
        return int(self.next_id) - 1

    @gl.public.view
    def claimable_of(self, who: Address) -> int:
        return int(self.claimable.get(who, u256(0)))
