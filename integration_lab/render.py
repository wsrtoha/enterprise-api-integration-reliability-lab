"""The single output line: compact ASCII JSON, keys sorted at every level, one LF."""
import json


def line(body):
    return (json.dumps(body, separators=(",", ":"), sort_keys=True, ensure_ascii=True) + "\n").encode("ascii")
