"""One stdio connector answers many conversations: what one of them proposes waits, and only for that one."""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_a_proposal_takes_the_writes_of_its_conversation_and_of_no_other(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("HOARD_")}
    env.update({"DANTZIG_DATA": str(tmp_path / "data"), "PYTHONPATH": str(ROOT), "HOARD_HUB_URL": "http://127.0.0.1:9"})
    program = subprocess.Popen([sys.executable, "-m", "dantzig.mcp_server"], cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
    sent = 0

    def ask(method, params):
        nonlocal sent
        sent += 1
        program.stdin.write(json.dumps({"jsonrpc": "2.0", "id": sent, "method": method, "params": params}) + "\n")
        program.stdin.flush()
        while True:
            line = program.stdout.readline()
            assert line, "the connector closed"
            answer = json.loads(line)
            if answer.get("id") == sent:
                return answer["result"]

    def call(tool, arguments, talk=""):
        done = ask("tools/call", {"name": tool, "arguments": arguments, **({"_meta": {"hoard/agent": "faustus", "hoard/session": talk}} if talk else {})})
        assert not done.get("isError"), done
        return json.loads(done["content"][0]["text"])

    try:
        ask("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
        program.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        saved = call("dantzig_save_problem", {"problem": call("dantzig_example", {})})["id"]
        now = lambda: (lambda r: (r.get("input") or r)["name"])(call("dantzig_record", {"record_id": saved}))
        write = lambda name, talk: call("dantzig_edit_plan", {"plan_id": saved, "changes": {"name": name}}, talk)
        before = now()
        opened = call("proposal_open", {"uri": f"hoard://dantzig/plan/{saved}", "request": "Otro nombre"}, "talk-1")
        assert opened["session"] == "talk-1"
        assert write("Propuesto", "talk-1")["proposal"]["id"] == opened["id"] and now() == before
        write("Directo", "talk-2")
        assert now() == "Directo"
    finally:
        program.stdin.close()
        program.wait(20)
