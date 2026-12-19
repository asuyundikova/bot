from fu import status


def test_key_dumps_never_reach_report():
    log = ("Closing session: SessionEntry {\n  currentRatchet: {\n    ephemeralKeyPair: {\n"
           "      privKey: <Buffer f0 8a 52>\n    },\n    rootKey: <Buffer f7 70>\n  },\n  indexInfo: {\n    used: 1\n  }\n}\n"
           "connection closed: code=500 registered=true\n")
    out = status.mask(log)
    assert "Buffer" not in out and "privKey" not in out and "rootKey" not in out
    assert "connection closed: code=500" in out
