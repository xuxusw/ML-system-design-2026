import sys
from pathlib import Path

# чтобы импортировался src/parity.py
sys.path.insert(0, str(Path(__file__).parent / "src"))

import parity

data_dir = Path(__file__).parent / "data"
events, items, requests, vocab, online = parity.load(data_dir)
offline = parity.batch_features(events, items, requests, vocab)
report = parity.parity_report(offline, online)

print("=== mismatches_by_field ===")
print(report["mismatches_by_field"])
print()
print("=== max_abs_error ===")
print(report["max_abs_error"])
print()
print("=== examples ===")
for ex in report["examples"]:
    print(ex)