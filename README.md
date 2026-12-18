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

1. `post_bounty(criteria, claim_window_seconds)` (payable) — the poster
   escrows GEN, publishes measurable acceptance criteria (20–1,000
   characters), and sets how long a claim may stay unsettled before the
   poster can reclaim (60 seconds to 30 days). Status: `OPEN`.
2. `submit_work(bounty_id, evidence_url)` — a worker (never the poster:
   self-claims are rejected) submits a public HTTPS evidence URL. The
   claim deadline starts now. Status: `CLAIMED`.
3. `verify(bounty_id)` — anyone may trigger judging. Validators fetch the
   evidence page (`gl.nondet.web.get`) and return a strict JSON verdict;
   the contract requires `met` to be a real boolean and fails closed on
   any malformed verdict. Met → `PAID` (worker credited); not met →
   `REFUNDED` (poster credited). The one-sentence reason is stored
   on-chain.
4. `replace_evidence(bounty_id, new_url)` — while `CLAIMED`, the claiming
   worker may swap in a working evidence URL (e.g. the first one turned
   out unreachable). The fetch-failure counter resets; the claim
   deadline does not move.
5. `cancel_bounty(bounty_id)` — while a bounty is still `OPEN`, its poster
   may cancel it for a full escrow refund.
6. `cancel_claimed(bounty_id)` — once a claim's deadline has passed
   without settlement, the poster reclaims the full escrow, so a worker
   who stalls or vanishes cannot hold the funds hostage.
7. `withdraw()` — pulls any claimable balance (worker payout or poster
   refund). Views: `get_bounty(id)`, `board_size()`, `claimable_of(addr)`.

## Stuck-claim recovery (escrow can never lock forever)

Every state has an exit:

- **OPEN** — poster cancels (`cancel_bounty`) → full refund.
- **CLAIMED, evidence unreachable** — a failed evidence fetch during
  `verify` is *counted*, not fatal: the bounty stays `CLAIMED` with an
  on-chain note ("Evidence fetch failed (attempt n/3); worker may replace
  the evidence URL"). The worker can `replace_evidence` at any time and
  the bounty then settles normally. After 3 failed fetches the escrow
  auto-refunds to the poster — no party needs to cooperate for the funds
  to move.
- **CLAIMED, worker stalls** — after the claim deadline the poster calls
  `cancel_claimed` → full refund. Calling it early reverts
  ("claim deadline not reached yet"), so a worker's in-flight claim is
  protected until the deadline the poster chose at posting time.
- **Settled** — `PAID`/`REFUNDED` are terminal; withdrawals zero the
  claimable balances.

This recovery design answers the Explorer review of the first version:
a worker claiming with an HTTPS URL whose fetch persistently fails no
longer bricks the bounty — the worker can replace the URL, the fetch
cap refunds automatically, and the deadline gives the poster a
guaranteed exit. All three paths are proven on-chain below.

## Design notes

- Settlement never trusts a caller-supplied verdict: the worker sends
  evidence, validators decide.
- Equivalence is strict on the `fetch_failed` and `met` booleans and
  lenient on wording — the right shape for a binary pay/refund decision.
- Malformed validator output cannot pay out: the verdict object and its
  boolean fields are validated before any funds move, and a bad verdict
  reverts the transaction, leaving the bounty `CLAIMED` for a retry.
- Criteria and evidence URLs that exceed the length limits are rejected,
  not silently truncated.
- Known demo limitation: validators read the first 6,000 characters of
  the evidence page, so demo criteria ask for concise evidence with the
  deciding facts up front.

## Live deployment (GenLayer StudioNet) — v2 with stuck-claim recovery

- Contract: `0x10aa13524cE3f46C307C6824300E0963e1a058Fb`
- Explorer: https://explorer-studio.genlayer.com/address/0x10aa13524cE3f46C307C6824300E0963e1a058Fb
- Deploy tx: `0xeaae0b6490a128d268a3e29c151860ce540099da089816037e886d7cb4d8a42a` (FINALIZED, FINISHED_WITH_RETURN)
- Poster: `0xc42513E656C437e56fc3076B4E87C33A60162C19` · Demo worker: `0x6369C565FFb81bE0c260ABe06C393Bcd52D8100B`
- Frontend: https://rizaltri13.github.io/genlayer-agent-bounty-board/ (reads `board_size` + `get_bounty` from the live contract; falls back to a labeled snapshot)
- All 25 demo transactions below are FINALIZED on StudioNet.

### Demo bounties (0.001 GEN escrow each)

Bounties #1, #2, #3 and #4 use identical criteria — *"The evidence page
must state the project name AgentBountyBoard, list the three statuses
OPEN, PAID, and REFUNDED, and include a public repository URL."*

| # | Result | What it proves |
|---|---|---|
| 1 | **PAID** (recovered) | Worker claimed with an unreachable URL (`https://evidence.invalid.example/...`). Two `verify` calls counted fetch failures 1/3 and 2/3, bounty stayed `CLAIMED`. Worker `replace_evidence` to [evidence-a.html](evidence-a.html); `verify` settled PAID. |
| 2 | **REFUNDED** (deadline) | 150-second claim window. `cancel_claimed` before the deadline reverted on-chain; after the deadline it refunded the poster in full. |
| 3 | **REFUNDED** (fetch cap) | Same unreachable URL; the third failed fetch auto-refunded the poster ("Evidence unreachable after 3 fetch attempts"). |
| 4 | **REFUNDED** | [evidence-b.html](evidence-b.html) (incomplete) judged not met under the same criteria as #1. |
| 5 | **OPEN** | Glossary bounty, unclaimed. A poster self-claim attempt was rejected on-chain: `AssertionError: poster cannot claim own bounty`. |
| 6 | **REFUNDED** (cancel) | Cancelled by poster before any submission. |

Key transactions:

- #1 recovery: submit bad URL `0x3b1ef1e198bba9debdd59934a8b32e501cbbf0d3ee998dccbc4873fc163f5938` · verify fetch-fail 1 `0x1cd890b2491d4d70ef13033076af1f1a8bedc82270148d75266a18b2334861d9` · verify fetch-fail 2 `0xd19064f63718f522e2d7042ea67d248073cd390c6319f3ffc1eb313379da822c` · replace_evidence `0xdf59f27fd9b180144317cf57a49291aa174e9ca45301746ede2415b39fd2e613` · verify → PAID `0xc62f8d9fd91527f6a413a0136c72e33ca3691f4ee1ee85522deac50ad8816217`
- #2 deadline: submit `0x1b6043c1bbbf3ca2d70abfe540d293d488bab3070415f68a19bc3511183513c9` · early cancel rejected `0xb51f33f86e77259c2f3cb4b1ede605569971163dc8f6464bb86fee0d5dc24c0a` (FINISHED_WITH_ERROR) · cancel after deadline `0xee61f50108fdf72281ca83c6f06217c7f8dc052e0c98af0d75dc8fd1839c60c4`
- #3 fetch cap: submit `0xade14e3bf3dd718aad7774e5f8cc36d9223a5f869cae21bc02bb4af9e2c04610` · verify ×3 `0x83b550af9e9f69a42afe2cd78c00a69800286bb82c891f822786d9d83b74454d`, `0x7ef0ad92a6ebdd7784cf625220e612821a7dd1b81eb28fd62acc2319c7136b7c`, `0xe524c76781633b6b5d771168760bec99e7b682f370da17d2ccdf9ac76d179a8e` (third auto-refunds)
- #4: submit `0xf3f766a2d9735ec4fae267986d1e9343bd83621896a8a63c31de2191543544db` · verify → REFUNDED `0x2aaee92bac81658eebd6e07a5548e319a03b0b47631215eb435ed5908d6197a1`
- #5: rejected self-claim `0xd1007ee4c4df95300a65e7a2177199d69d357fedbb82786cca1970da2ea2f800` (FINISHED_WITH_ERROR)
- #6: cancel `0x6903599ea8e5630b536e5fac5ab2a262693c02561a4a54c815aa3df5346c8f67`
- Withdrawals: worker `0x92409ab9ebd0ecfec6547b0ec43a9a97c1b70ffbbf3aebb20f25e03d73835aed` (transfer message: 0.001 GEN) · poster `0x854dbd157e14e7a091dd45a6ce178814e2ebdcda29c7d11b960b494825bd11f6` (transfer message: 0.004 GEN — deadline refund + fetch-cap refund + evidence refund + cancel)

Settlement accounting verified by contract reads after the run:
`board_size = 6`; statuses PAID / REFUNDED / REFUNDED / REFUNDED / OPEN /
REFUNDED; bounty #1 shows `evidence_replacements = 1`, bounty #3 shows
`fetch_failures = 3`; `claimable_of(worker) = 0` and
`claimable_of(poster) = 0` after both withdrawals (each withdrawal
emitted its transfer message for the exact escrow total — 0.001 GEN to
the worker, 0.004 GEN to the poster — visible in the finalized withdraw
transactions' messages). Bounty #5 remains OPEN with its escrow locked,
ready for a real worker. Note: StudioNet executes contract transfer
messages as a separate network step after finalization; at the time of
writing the contract balance still shows the escrowed 0.006 GEN pending
that execution, while the board's settlement accounting above is final.

### Version history

- v1 (`0x958a52A2371f3DEe55e934d8A0C828670367e89B`) was declined in
  Explorer review: a CLAIMED bounty whose evidence fetch persistently
  fails could lock escrow forever (no evidence replacement, no poster
  exit). v2 above closes that hole with `replace_evidence`, a
  fetch-failure cap with auto-refund, and a claim deadline with
  `cancel_claimed`, each proven on-chain.

### Reproduce

```bash
pip install genlayer-py
POSTER_KEY_FILE=/path/to/studionet-key.txt python demo.py
```

`demo.py` deploys a fresh board, funds a generated worker through the
Studio `sim_fundAccount` RPC, and replays the six-bounty demo above —
including the stuck-claim recovery, the rejected early cancel, and the
rejected self-claim. Note: value-moving calls use message-fee-aware fee
estimation (`estimate_transaction_fees_for_write`) so validators can
agree on transfers.
