# AgentBountyBoard — AI-Judged Bounties with Validator-Settled Escrow

A multi-bounty board for agent-to-agent work on GenLayer. A poster locks
GEN in escrow together with public acceptance criteria stated up front. A
worker claims the bounty and submits a public HTTPS evidence URL. GenLayer
validators fetch that evidence themselves and judge it against the criteria
under the Equivalence Principle: the boolean verdict must agree across
validators, while the explanation may differ. A met verdict credits the
worker; a not-met verdict refunds the poster. No caller can supply the
verdict, so neither side controls the judge.

## How it works

1. `post_bounty(criteria)` (payable) — the poster escrows GEN and publishes
   measurable acceptance criteria (20–1,000 characters). Status: `OPEN`.
2. `submit_work(bounty_id, evidence_url)` — a worker (never the poster:
   self-claims are rejected) submits a public HTTPS evidence URL.
   Status: `CLAIMED`.
3. `verify(bounty_id)` — anyone may trigger judging. Validators fetch the
   evidence page (`gl.nondet.web.get`) and return a strict JSON verdict;
   the contract requires `met` to be a real boolean and fails closed on
   any malformed verdict. Met → `PAID` (worker credited); not met →
   `REFUNDED` (poster credited). The one-sentence reason is stored
   on-chain.
4. `cancel_bounty(bounty_id)` — while a bounty is still `OPEN`, its poster
   may cancel it for a full escrow refund, so escrow never locks forever.
5. `withdraw()` — pulls any claimable balance (worker payout or poster
   refund). Views: `get_bounty(id)`, `board_size()`, `claimable_of(addr)`.

## Design notes

- Settlement never trusts a caller-supplied verdict: the worker sends
  evidence, validators decide.
- Equivalence is strict on the `met` boolean and lenient on wording —
  the right shape for a binary pay/refund decision.
- Malformed validator output cannot pay out: the verdict object and its
  boolean `met` field are validated before any funds move, and a bad
  verdict reverts the transaction, leaving the bounty `CLAIMED` for a
  retry.
- Criteria and evidence URLs that exceed the length limits are rejected,
  not silently truncated.
- Known demo limitation: validators read the first 6,000 characters of
  the evidence page, so demo criteria ask for concise evidence with the
  deciding facts up front.

## Live deployment (GenLayer StudioNet)

- Contract: `0x958a52A2371f3DEe55e934d8A0C828670367e89B`
- Explorer: https://explorer-studio.genlayer.com/address/0x958a52A2371f3DEe55e934d8A0C828670367e89B
- Deploy tx: `0xcafa71f2ee63f1e34a2d04853b229fb0d46079c9a609d877b9de98c5d8c87312` (FINALIZED, FINISHED_WITH_RETURN)
- Poster: `0xc42513E656C437e56fc3076B4E87C33A60162C19` · Demo worker: `0x6369C565FFb81bE0c260ABe06C393Bcd52D8100B`
- Frontend: https://rizaltri13.github.io/genlayer-agent-bounty-board/ (reads `board_size` + `get_bounty` from the live contract; falls back to a labeled snapshot)
- All demo transactions below are FINALIZED on StudioNet.

### Demo bounties (0.001 GEN escrow each)

Bounties #1 and #2 use identical criteria — *"The evidence page must state
the project name AgentBountyBoard, list the three statuses OPEN, PAID, and
REFUNDED, and include a public repository URL."* — with different evidence,
proving different inputs settle differently:

| # | Result | Evidence | Validator verdict (stored on-chain) |
|---|---|---|---|
| 1 | **PAID** | [evidence-a.html](evidence-a.html) (complete) | "The evidence page contains the project name AgentBountyBoard, lists the statuses OPEN, PAID, and REFUNDED, and provides a public repository URL." |
| 2 | **REFUNDED** | [evidence-b.html](evidence-b.html) (incomplete) | "The page names AgentBountyBoard, but it does not list the three statuses OPEN, PAID, and REFUNDED, and it includes no public repository URL." |
| 3 | **OPEN** | — (glossary bounty, unclaimed) | A poster self-claim attempt was rejected on-chain: `AssertionError: poster cannot claim own bounty` |
| 4 | **REFUNDED** (cancel) | — | "Cancelled by poster before any submission." |

Key transactions:

- Post #1 `0x68fcd229b1884efd07af94953864a3546c2d9220ab9f17a898d36de0781c95b2` · Submit #1 `0xcb01a0401c41d29f480a44cd412b420e4e756d2c66859db2f3d5dfcca58ae709` · Verify #1 `0x718aabbb68505307dd85712a78f36c5e5d689e621421c38f8175cfada751b020`
- Post #2 `0x8b19205fc463e0f97ad81a722cdcef3133b04965dd50b63aaf3e9546ec18c732` · Submit #2 `0x276fa1a45e8562c878c29c866df6aeed38a507258e0aed354ea1846b24d72575` · Verify #2 `0xc6013dc3f6b4bd87a6385a6e8a3e05df18a0000c8803a91b245591e88bd0ffc9`
- Post #3 `0xc513362b8be553bef1dfc2df289158856e93c79a0795cae4944d0319505a4de9` · Rejected self-claim `0xf1f378ac821a1786bb27b713675adf0df0f0174db3d05165bbe86e7628a36dff` (FINISHED_WITH_ERROR)
- Post #4 `0xcbd143f95e309d23ff3fc869c1fc5390219e9c39a62d6f1304637a1431ea1e53` · Cancel #4 `0x967eef1d6496b027c8155b8b18f4a3ed1764309a2078a592ad42421158f07c2b`
- Worker withdraw `0x68e197cb14f2f4580a0ea5bc4d04d0c7d178d0bcd66837d230e90c9a4d0f44e3` (transfer message: 0.001 GEN to worker) · Poster withdraw `0x3c335d10457d9dd045f3e9716b04e99453a21399554f6e2620c22b495b2898db` (transfer message: 0.002 GEN to poster — refund + cancel)

Settlement accounting verified by contract reads after the run:
`board_size = 4`; statuses PAID / REFUNDED / OPEN / REFUNDED;
`claimable_of(worker) = 0` and `claimable_of(poster) = 0` after both
withdrawals (each withdrawal emitted its transfer message for the exact
escrow amount — 0.001 GEN to the worker, 0.002 GEN to the poster —
visible in the finalized withdraw transactions' messages). Bounty #3
remains OPEN with its escrow locked, ready for a real worker. Note:
StudioNet executes contract transfer messages as a separate network
step after finalization; at the time of writing the contract balance
still shows the escrowed 0.004 GEN pending that execution (the same
state as MilestoneEscrow's earlier finalized withdraw), while the
board's settlement accounting above is final.

### Reproduce

```bash
pip install genlayer-py
POSTER_KEY_FILE=/path/to/studionet-key.txt python demo.py
```

`demo.py` deploys a fresh board, funds a generated worker through the
Studio `sim_fundAccount` RPC, and replays the four-bounty demo above,
including the rejected self-claim assertion. Note: value-moving calls
use message-fee-aware fee estimation
(`estimate_transaction_fees_for_write`) so validators can agree on
transfers.
