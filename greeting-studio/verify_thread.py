"""Verify the fix: read a real thread end-to-end. Read-only, sends nothing."""
import sys
from app.browser_assist import read_thread_messages

code = sys.argv[1] if len(sys.argv) > 1 else "HMKS5MDFYR"
msgs = read_thread_messages(code)
print("CODE:", code, "-> guest messages found:", len(msgs), flush=True)
for m in msgs:
    print("  *", m.replace("\n", " / ")[:160], flush=True)
print("DONE", flush=True)
