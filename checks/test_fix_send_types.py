"""Test _send type checking (fix for issue 5 in REVIEW-kael.md).
_send should reject N: 2.0 (float) and T: true (bool) because the car might read them as 0.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import car as C

fails = 0

def check(name, ok, detail=""):
    global fails
    status = "PASS" if ok else "FAIL"
    msg = f"{status:4} {name}"
    if detail:
        msg += f"  ({detail})"
    print(msg)
    if not ok:
        fails += 1

print("Testing _send type checking (issue 5)")
print("=" * 60)

# Create a mock car for testing _send directly
bare = C.Car.__new__(C.Car)
bare._moving = False
bare._send_lock = __import__('threading').Lock()
sent = []
bare._raw = lambda t: sent.append(__import__('json').loads(t))

# Case 1: Valid N (int 2) and valid T (int 100)
print("\n1. Valid: N=2 (int), T=100 (int)")
sent.clear()
try:
    bare._send({"N": 2, "T": 100})
    check("accepts int N and int T", True)
except (ValueError, TypeError) as e:
    check("accepts int N and int T", False, str(e))

# Case 2: N as float (2.0) - should reject
print("\n2. Invalid: N=2.0 (float)")
sent.clear()
try:
    bare._send({"N": 2.0, "T": 100})
    check("rejects float N", False, "should have raised ValueError")
except (ValueError, TypeError) as e:
    check("rejects float N", "2.0" in str(e) or "float" in str(e) or "type" in str(e).lower(), str(e))

# Case 3: T as bool (True) - should reject
print("\n3. Invalid: T=True (bool)")
sent.clear()
try:
    bare._send({"N": 2, "T": True})
    check("rejects bool T", False, "should have raised ValueError")
except (ValueError, TypeError) as e:
    check("rejects bool T", "true" in str(e).lower() or "bool" in str(e) or "type" in str(e).lower(), str(e))

# Case 4: Both N and T as float/bool - should reject
print("\n4. Invalid: N=2.0 (float) and T=True (bool)")
sent.clear()
try:
    bare._send({"N": 2.0, "T": True})
    check("rejects both float N and bool T", False, "should have raised ValueError")
except (ValueError, TypeError) as e:
    check("rejects both float N and bool T", True, str(e))

# Case 5: T as string (should reject for move)
print("\n5. Invalid: T='100' (string) for move")
sent.clear()
try:
    bare._send({"N": 2, "T": "100"})
    check("rejects string T", False, "should have raised ValueError or TypeError")
except (ValueError, TypeError) as e:
    check("rejects string T", True, str(e))

# Case 6: Valid move with correct types
print("\n6. Valid: move with N=2, T=800 (both int)")
sent.clear()
try:
    bare._send({"N": 2, "T": 800, "D1": 3, "D2": 120})
    check("accepts valid move", len(sent) == 1 and sent[0]["T"] == 800)
except (ValueError, TypeError) as e:
    check("accepts valid move", False, str(e))

# Case 7: Head turn (N=5) with no T - should be OK
print("\n7. Valid: head turn N=5 (no T required)")
sent.clear()
try:
    bare._send({"N": 5, "D1": 1, "D2": 90})
    check("accepts N=5 without T", len(sent) == 1)
except (ValueError, TypeError) as e:
    check("accepts N=5 without T", False, str(e))

print("\n" + "=" * 60)
print("all good" if not fails else f"{fails} failed")
print()
sys.exit(1 if fails else 0)
