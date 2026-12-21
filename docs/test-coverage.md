# Test coverage

91 test methods in 8 files, run with `python3 -B -W always::ResourceWarning -m unittest discover -s tests`.

| File | Methods | What it covers |
|---|---|---|
| test_oracle.py | 2 | the frozen 119-case oracle and its loader |
| test_protocol.py | 32 | HTTP bytes, sockets, response rules, trust boundary, pagination, retry, event delivery, snapshot and reconciliation |
| test_validation.py | 6 | the closed schema, whole-document rejection and no socket before validation |
| test_json.py | 8 | strict JSON and Unicode |
| test_cli_io.py | 10 | bounded reading, arguments, input and output failures, interruption |
| test_isolation.py | 6 | parallel runs, hash seeds, no echo, an audit hook on writes, network and processes |
| test_demo_docs.py | 23 | demonstrations, their failure handling and the documents |
| test_regressions.py | 4 | non-blocking input and the v0.1.0 audit findings |

Results on the delivered candidate are recorded outside the repository with the exact tree they ran on. A pass count is not a status count: the demo's FORBIDDEN, CONFLICT, DRIFT, CURSOR_ERROR and RETRY_EXHAUSTED answers are expected and count as passes. Three tests skip on systems without `/dev/full`, and one skips without `/proc/self/fd`.
