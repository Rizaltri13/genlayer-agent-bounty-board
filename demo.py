"""Reproduce the AgentBountyBoard StudioNet demo end to end.

Deploys a fresh AgentBountyBoard, posts four bounties, and settles them:
  #1 PAID      - worker evidence meets the criteria, validators pay worker
  #2 REFUNDED  - same criteria, incomplete evidence, validators refund poster
  #3 OPEN      - left open; also proves the poster cannot claim it
  #4 REFUNDED  - cancelled by the poster before any submission

Requirements: pip install genlayer-py. Set POSTER_KEY_FILE to a file
containing a StudioNet private key with test GEN (poster). The worker
account is generated and funded through the Studio sim_fundAccount RPC.
Evidence pages are the public files in this repository.
"""
import json, os, time
from eth_account import Account
from genlayer_py import create_client, create_account, studionet

EVIDENCE_A = "https://raw.githubusercontent.com/Rizaltri13/genlayer-agent-bounty-board/main/evidence-a.html"
EVIDENCE_B = "https://raw.githubusercontent.com/Rizaltri13/genlayer-agent-bounty-board/main/evidence-b.html"
CRITERIA = ("The evidence page must state the project name AgentBountyBoard, "
            "list the three statuses OPEN, PAID, and REFUNDED, and include a "
            "public repository URL.")
ESCROW = 10 ** 15  # 0.001 GEN


def wait(client, tx, label):
    while True:
        lc = client.get_transaction_lifecycle(transaction_hash=tx)
        t = client.get_transaction(transaction_hash=tx)
        ex = t.get("txExecutionResultName") or ""
        if lc.get("stored_status_name") == "Finalized" or (lc.get("stored_status_name") == "Accepted" and ex):
            print(label, lc.get("stored_status_name"), ex)
            return ex
        time.sleep(5)


def write(client, addr, fn, args, label, value=0):
    try:
        fees = client.estimate_transaction_fees_for_write(
            address=addr, function_name=fn, args=args, value=value)
    except Exception:
        fees = {"distribution": client.estimate_fees_distribution()}
    tx = client.write_contract(address=addr, function_name=fn, args=args,
                               value=value, fees=fees)
    print(label, "tx", tx.hex() if hasattr(tx, "hex") else tx)
    return wait(client, tx, label)


def main():
    poster = create_account(open(os.environ["POSTER_KEY_FILE"]).read().strip())
    worker = Account.create()
    pc = create_client(chain=studionet, account=poster)
    wc = create_client(chain=studionet, account=worker)
    pc.provider.make_request("sim_fundAccount", [worker.address, 10 ** 18])
    print("poster", poster.address, "worker", worker.address)

    code = open(os.path.join(os.path.dirname(__file__), "agent_bounty_board.py")).read()
    tx = pc.deploy_contract(code=code, args=[],
                            fees={"distribution": pc.estimate_fees_distribution()})
    wait(pc, tx, "deploy")
    addr = pc.get_transaction(transaction_hash=tx)["to_address"]
    print("contract", addr)

    write(pc, addr, "post_bounty", [CRITERIA], "post #1", ESCROW)
    write(pc, addr, "post_bounty", [CRITERIA], "post #2", ESCROW)
    write(pc, addr, "post_bounty",
          ["Publish a one-page GenLayer glossary with at least five terms "
           "and one public source link for each term."], "post #3", ESCROW)
    write(pc, addr, "post_bounty",
          ["Write a short summary of GenLayer validator judging for agent "
           "work, at least three sentences, on a public page."], "post #4", ESCROW)

    ex = write(pc, addr, "submit_work", [3, EVIDENCE_A], "poster self-claim (must fail)")
    assert ex == "FINISHED_WITH_ERROR", "poster self-claim was not rejected"

    write(wc, addr, "submit_work", [1, EVIDENCE_A], "worker submit #1")
    write(wc, addr, "submit_work", [2, EVIDENCE_B], "worker submit #2")
    write(pc, addr, "verify", [1], "verify #1")
    write(pc, addr, "verify", [2], "verify #2")
    write(pc, addr, "cancel_bounty", [4], "cancel #4")
    write(wc, addr, "withdraw", [], "worker withdraw")
    write(pc, addr, "withdraw", [], "poster withdraw")

    for i in (1, 2, 3, 4):
        b = pc.read_contract(address=addr, function_name="get_bounty", args=[i])
        print(f"bounty #{i}:", json.dumps(b, default=str))
    print("explorer: https://explorer-studio.genlayer.com/address/" + addr)


if __name__ == "__main__":
    main()
