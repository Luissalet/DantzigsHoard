import argparse
import uvicorn

from .agent_bridge import token

parser = argparse.ArgumentParser()
parser.add_argument("--port", type=int, default=5241)
args = parser.parse_args()
token()      # the Hub reads this file before its first call
uvicorn.run("dantzig.app:app", host="127.0.0.1", port=args.port)
