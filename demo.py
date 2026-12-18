"""Reproduce the AgentBountyBoard v2 StudioNet demo end to end.

Deploys a fresh AgentBountyBoard and runs six bounties (0.001 GEN each):
  #1 PAID      - reviewer stuck-claim scenario, recovered: worker claims
                 with an unreachable evidence URL, two verify() calls count
                 fetch failures without bricking the bounty, the worker
                 replace_evidence()s a valid page, verify() settles PAID
  #2 REFUNDED  - claim deadline: cancel_claimed before the deadline reverts;
                 after it, the poster reclaims the full escrow
  #3 REFUNDED  - unreachable evidence: the third failed fetch auto-refunds
  #4 REFUNDED  - same criteria as #1, incomplete evidence
  #5 OPEN      - left open; proves the poster cannot claim it
  #6 REFUNDED  - cancelled by the poster before any submission
Then both withdrawals zero the claimable balances.

Requirements: pip install genlayer-py. Set POSTER_KEY_FILE to a file
containing a StudioNet private key with test GEN (poster). The worker
account is generated and funded through the Studio sim_fundAccount RPC.
Evidence pages are the public files in this repository.
"""
import json, os, time, datetime
from eth_account import Account
from genlayer_py import create_client, create_account, studionet
from genlayer_py.types.calldata import CalldataAddress

POSTER_KEY = os.environ["POSTER_KEY_FILE"]
CODE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent_bounty_board.py")
OUT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo-result.json")
EVIDENCE_A = "https://raw.githubusercontent.com/Rizaltri13/genlayer-agent-bounty-board/main/evidence-a.html"
EVIDENCE_B = "https://raw.githubusercontent.com/Rizaltri13/genlayer-agent-bounty-board/main/evidence-b.html"
BAD_URL = "https://evidence.invalid.example/agent-bounty-board/evidence.html"
CRITERIA = ("The evidence page must state the project name AgentBountyBoard, "
            "list the three statuses OPEN, PAID, and REFUNDED, and include a "
            "public repository URL.")
OPEN_CRITERIA = ("Publish a one-page GenLayer glossary with at least five terms "
                 "and one public source link for each term.")
CANCEL_CRITERIA = ("Write a short summary of GenLayer validator judging for "
                   "agent work, at least three sentences, on a public page.")
ESCROW = 10 ** 15  # 0.001 GEN
WEEK = 7 * 86400
SHORT_WINDOW = 150  # seconds, for the deadline scenario

result = {"started_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "txs": {}}
try:
    with open(OUT_PATH) as f:
        _prev = json.load(f)
    if _prev.get("contract"):
        result = _prev
        result.setdefault("txs", {})
        result.setdefault("done", [])
        print("resuming previous result with contract", _prev.get("contract"), flush=True)
except Exception:
    pass

def log(*a):
    print(datetime.datetime.now(datetime.timezone.utc).strftime("%H:%M:%SZ"), *a, flush=True)

def save():
    with open(OUT_PATH, "w") as f:
        json.dump(result, f, indent=2, default=str)

def tx_info(client, tx):
    t = client.get_transaction(transaction_hash=tx)
    st = ""
    try:
        lc = client.get_transaction_lifecycle(transaction_hash=tx)
        st = lc.get("stored_status_name") or ""
    except Exception:
        pass
    if not st:
        state = ((t.get("lifecycle") or {}).get("state") or "").lower()
        st = {"finalized": "Finalized", "accepted": "Accepted"}.get(state, state)
    return st, (t.get("txExecutionResultName") or ""), t

def genvm_error(t):
    try:
        lr = (t.get("consensus_data") or {}).get("leader_receipt") or []
        for r in lr:
            err = ((r.get("genvm_result") or {}).get("stderr") or "")
            if err:
                return err[-600:]
    except Exception:
        pass
    return ""

def wait_final(client, tx, label, timeout_s=1500):
    start = time.time()
    st = ex = ""
    while time.time() - start < timeout_s:
        try:
            st, ex, _ = tx_info(client, tx)
        except Exception as e:
            log(label, "status poll error", type(e).__name__)
            time.sleep(5)
            continue
        if st == "Finalized":
            log(label, "Finalized exec", ex)
            return st, ex
        if st == "Accepted" and ex:
            log(label, "Accepted exec", ex, "(proceeding; final sweep rechecks)")
            return st, ex
        time.sleep(6)
    log(label, "TIMEOUT waiting, last", st, ex)
    return st, ex

def fees_for(client, addr, fn, args, value=0):
    try:
        return client.estimate_transaction_fees_for_write(
            address=addr, function_name=fn, args=args, value=value)
    except Exception as e:
        log("fee estimate fallback for", fn, type(e).__name__)
        return {"distribution": client.estimate_fees_distribution()}

def write(client, addr, fn, args, label, value=0, allow_error=False):
    if label in result.get("done", []):
        log(label, "already done, skipping")
        return result["txs"].get(label), result["txs"].get(label + "_exec")
    tx = client.write_contract(address=addr, function_name=fn, args=args,
                               value=value, fees=fees_for(client, addr, fn, args, value))
    txh = tx.hex() if hasattr(tx, "hex") else str(tx)
    if not txh.startswith("0x"):
        txh = "0x" + txh
    result["txs"][label] = txh
    save()
    log(label, "tx", txh)
    st, ex = wait_final(client, tx, label)
    result["txs"][label + "_status"] = st
    result["txs"][label + "_exec"] = ex
    if ex == "FINISHED_WITH_ERROR":
        _, _, t = tx_info(client, tx)
        err = genvm_error(t)
        result["txs"][label + "_error"] = err
        save()
        log(label, "EXEC ERROR:", err[-300:])
        if not allow_error:
            raise RuntimeError(f"{label} finished with error: {err[-300:]}")
    result.setdefault("done", []).append(label)
    save()
    return txh, ex

def read(client, addr, fn, args):
    last = None
    for _ in range(8):
        try:
            return client.read_contract(address=addr, function_name=fn, args=args)
        except Exception as e:
            last = e
            time.sleep(8)
    raise last

PRE_DONE = set(result.get("done", []))

def snap(pc, addr, bid, label):
    b = read(pc, addr, "get_bounty", [bid])
    log(label, json.dumps(b, default=str)[:700])
    result[label] = b
    save()
    return b

def main():
    poster = create_account(open(POSTER_KEY).read().strip())
    worker = create_account(Account.create().key.hex())
    pc = create_client(chain=studionet, account=poster)
    wc = create_client(chain=studionet, account=worker)
    pc.provider.make_request("sim_fundAccount", [worker.address, 10 ** 18])
    result["poster"] = poster.address
    result["worker"] = worker.address
    log("poster", poster.address, "balance", pc.get_balance(poster.address))
    log("worker", worker.address, "balance", wc.get_balance(worker.address))

    code = open(CODE_PATH).read()
    addr = result.get("contract")
    if addr:
        try:
            log("resuming with contract", addr, "board_size", read(pc, addr, "board_size", []))
        except Exception:
            addr = None
    if not addr:
        tx = pc.deploy_contract(code=code, args=[],
                                fees={"distribution": pc.estimate_fees_distribution()})
        txh = tx.hex() if hasattr(tx, "hex") else str(tx)
        if not txh.startswith("0x"):
            txh = "0x" + txh
        result["txs"]["deploy"] = txh
        save()
        log("deploy tx", txh)
        st, ex = wait_final(pc, tx, "deploy")
        result["txs"]["deploy_status"] = st
        result["txs"]["deploy_exec"] = ex
        if ex == "FINISHED_WITH_ERROR":
            _, _, t = tx_info(pc, tx)
            err = genvm_error(t)
            result["txs"]["deploy_error"] = err
            save()
            raise RuntimeError(f"deploy finished with error: {err[-400:]}")
        t = pc.get_transaction(transaction_hash=tx)
        addr = t.get("to_address") if isinstance(t, dict) else getattr(t, "to_address", None)
        log("contract", addr)
        result["contract"] = addr
        result.setdefault("done", []).append("deploy")
        save()
    assert addr, "no contract address from deploy tx"
    log("board_size", read(pc, addr, "board_size", []))

    # Post six bounties: 1 recovery-PAID, 2 deadline, 3 fetch-cap,
    # 4 regression REFUNDED, 5 stays OPEN, 6 cancel OPEN.
    write(pc, addr, "post_bounty", [CRITERIA, WEEK], "post_1_recovery", value=ESCROW)
    write(pc, addr, "post_bounty", [CRITERIA, SHORT_WINDOW], "post_2_deadline", value=ESCROW)
    write(pc, addr, "post_bounty", [CRITERIA, WEEK], "post_3_fetchcap", value=ESCROW)
    write(pc, addr, "post_bounty", [CRITERIA, WEEK], "post_4_refunded", value=ESCROW)
    write(pc, addr, "post_bounty", [OPEN_CRITERIA, WEEK], "post_5_open", value=ESCROW)
    write(pc, addr, "post_bounty", [CANCEL_CRITERIA, WEEK], "post_6_cancel", value=ESCROW)
    log("board_size after posts", read(pc, addr, "board_size", []))

    # --- Scenario 1: reviewer stuck-claim, recovered via replace_evidence
    write(wc, addr, "submit_work", [1, BAD_URL], "s1_submit_bad_url")
    b = snap(pc, addr, 1, "s1_after_bad_submit")
    write(pc, addr, "verify", [1], "s1_verify_fetchfail_1")
    b = snap(pc, addr, 1, "s1_after_fetchfail_1")
    assert ("s1_verify_fetchfail_1" in PRE_DONE) or (b["status"] == "CLAIMED" and int(b["fetch_failures"]) == 1), f"s1 fetchfail1 unexpected: {b}"
    write(pc, addr, "verify", [1], "s1_verify_fetchfail_2")
    b = snap(pc, addr, 1, "s1_after_fetchfail_2")
    assert ("s1_verify_fetchfail_2" in PRE_DONE) or (b["status"] == "CLAIMED" and int(b["fetch_failures"]) == 2), f"s1 fetchfail2 unexpected: {b}"
    write(wc, addr, "replace_evidence", [1, EVIDENCE_A], "s1_replace_evidence")
    b = snap(pc, addr, 1, "s1_after_replace")
    assert ("s1_replace_evidence" in PRE_DONE) or (int(b["fetch_failures"]) == 0 and int(b["evidence_replacements"]) == 1), f"s1 replace unexpected: {b}"
    write(pc, addr, "verify", [1], "s1_verify_paid")
    b = snap(pc, addr, 1, "s1_after_verify_paid")
    assert ("s1_verify_paid" in PRE_DONE) or (b["status"] == "PAID"), f"s1 expected PAID: {b}"

    # --- Scenario 2: claim deadline refund
    write(wc, addr, "submit_work", [2, EVIDENCE_A], "s2_submit")
    b = snap(pc, addr, 2, "s2_after_submit")
    deadline = int(b["claim_deadline"])
    log("s2 claim_deadline", deadline, "now", int(time.time()))
    txh, ex = write(pc, addr, "cancel_claimed", [2], "s2_cancel_early_attempt", allow_error=True)
    result["s2_cancel_early"] = {"tx": txh, "exec": ex}
    save()
    assert ("s2_cancel_early_attempt" in PRE_DONE) or (ex == "FINISHED_WITH_ERROR", f"s2 early cancel should revert, got {ex}")
    wait_s = deadline - int(time.time()) + 20
    if wait_s > 0:
        log("s2 waiting for deadline", wait_s, "s")
        time.sleep(wait_s)
    write(pc, addr, "cancel_claimed", [2], "s2_cancel_after_deadline")
    b = snap(pc, addr, 2, "s2_after_cancel")
    assert ("s2_cancel_after_deadline" in PRE_DONE) or (b["status"] == "REFUNDED", f"s2 expected REFUNDED: {b}")

    # --- Scenario 3: fetch-failure cap auto-refunds
    write(wc, addr, "submit_work", [3, BAD_URL], "s3_submit_bad_url")
    write(pc, addr, "verify", [3], "s3_verify_fetchfail_1")
    write(pc, addr, "verify", [3], "s3_verify_fetchfail_2")
    write(pc, addr, "verify", [3], "s3_verify_fetchfail_3")
    b = snap(pc, addr, 3, "s3_after_fetchcap")
    assert ("s3_verify_fetchfail_3" in PRE_DONE) or (b["status"] == "REFUNDED" and int(b["fetch_failures"]) == 3), f"s3 expected auto REFUNDED: {b}"

    # --- Scenario 4: regression REFUNDED (incomplete evidence)
    write(wc, addr, "submit_work", [4, EVIDENCE_B], "s4_submit")
    write(pc, addr, "verify", [4], "s4_verify")
    b = snap(pc, addr, 4, "s4_after_verify")
    assert ("s4_verify" in PRE_DONE) or (b["status"] == "REFUNDED", f"s4 expected REFUNDED: {b}")

    # --- Scenario 5: regression OPEN + self-claim rejected
    txh, ex = write(pc, addr, "submit_work", [5, EVIDENCE_A], "s5_poster_self_claim_attempt", allow_error=True)
    result["s5_self_claim_attempt"] = {"tx": txh, "exec": ex}
    save()
    b = snap(pc, addr, 5, "s5_after_self_claim")
    assert ("s5_poster_self_claim_attempt" in PRE_DONE) or (b["status"] == "OPEN", f"s5 expected OPEN: {b}")

    # --- Scenario 6: regression cancel OPEN
    write(pc, addr, "cancel_bounty", [6], "s6_cancel_open")
    b = snap(pc, addr, 6, "s6_after_cancel")
    assert ("s6_cancel_open" in PRE_DONE) or (b["status"] == "REFUNDED", f"s6 expected REFUNDED: {b}")

    for who, name in [(worker.address, "worker"), (poster.address, "poster")]:
        c = read(pc, addr, "claimable_of", [CalldataAddress(who)])
        log("claimable", name, c)
        result[f"claimable_{name}_pre_withdraw"] = c
    save()

    bal_w0 = wc.get_balance(worker.address)
    bal_p0 = pc.get_balance(poster.address)
    write(wc, addr, "withdraw", [], "worker_withdraw")
    write(pc, addr, "withdraw", [], "poster_withdraw")
    result["worker_balance_delta"] = wc.get_balance(worker.address) - bal_w0
    result["poster_balance_delta"] = pc.get_balance(poster.address) - bal_p0
    log("worker balance delta", result["worker_balance_delta"])
    log("poster balance delta", result["poster_balance_delta"])

    final = {}
    for i in (1, 2, 3, 4, 5, 6):
        final[str(i)] = read(pc, addr, "get_bounty", [i])
        log(f"final bounty{i}", json.dumps(final[str(i)], default=str)[:700])
    result["final_bounties"] = final
    result["board_size_final"] = read(pc, addr, "board_size", [])
    for who, name in [(worker.address, "worker"), (poster.address, "poster")]:
        result[f"claimable_{name}_post_withdraw"] = read(pc, addr, "claimable_of", [CalldataAddress(who)])

    sweep = {}
    for label, txh in list(result["txs"].items()):
        if label.endswith(("_status", "_exec", "_error")) or not isinstance(txh, str) or not txh.startswith("0x"):
            continue
        try:
            st, ex, _ = tx_info(pc, txh)
        except Exception as e:
            st, ex = f"err {type(e).__name__}", ""
        sweep[label] = {"status": st, "exec": ex}
        log("sweep", label, st, ex)
    result["final_sweep"] = sweep
    result["finished_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    save()
    log("DEMO V2 DONE contract", addr)

if __name__ == "__main__":
    main()
