import argparse

from .forkserver import serve

parser = argparse.ArgumentParser()
parser.add_argument("socket")
parser.add_argument("--workers", type=int, required=True)
args = parser.parse_args()
if args.workers < 1:
    parser.error("expected a positive worker count")
serve(args.socket, args.workers)
