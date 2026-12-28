import argparse
import json
import sys

from .forkserver import serve
from .ipc import RuntimeConfig

parser = argparse.ArgumentParser()
parser.add_argument("socket")
parser.add_argument("--workers", type=int, required=True)
args = parser.parse_args()
if args.workers < 1:
    parser.error("expected a positive worker count")
with sys.stdin:
    raw = json.load(sys.stdin)
config = RuntimeConfig(**raw) if raw is not None else None
serve(args.socket, args.workers, config)
