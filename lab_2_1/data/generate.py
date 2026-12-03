import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

SEED = 42
N_EVENTS = 1000
ERROR_SHARE = 0.2
WINDOW_HOURS = 20

def main():
    random.seed(SEED)
    now = datetime.now(timezone.utc) # от реального now
    base = now
    out = Path(__file__).parent / "generated.jsonl"
    with open(out, "w", encoding="utf-8") as f:
        for i in range(N_EVENTS):
            ts = base - timedelta(minutes=random.randint(0, 60 * WINDOW_HOURS))
            evt = {
                "event_id": f"evt-{i}",
                "timestamp": ts.isoformat().replace("+00:00", "Z"),
                "user_id": random.randint(1, 100),
                "item_id": random.randint(1, 100),
                "event_type": random.choice(["view", "click", "purchase"]),
            }
            if random.random() < ERROR_SHARE:
                choice = random.choice(["user_id", "timestamp", "event_type", "old"])
                if choice == "user_id":
                    evt["user_id"] = 0
                elif choice == "timestamp":
                    evt["timestamp"] = "not-a-date"
                elif choice == "event_type":
                    evt["event_type"] = "unknown"
                elif choice == "old":
                    # специально устаревшее - за пределами 24ч
                    old_ts = now - timedelta(hours=24 + random.randint(1, 48))
                    evt["timestamp"] = old_ts.isoformat().replace("+00:00", "Z")
            f.write(json.dumps(evt, ensure_ascii=False) + "\n")
    print(f"written {N_EVENTS} events to {out} (now={now.isoformat()})")

# def main():
#     random.seed(SEED)
#     base = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
#     out = Path(__file__).parent / "generated.jsonl"
#     with open(out, "w", encoding="utf-8") as f:
#         for i in range(N_EVENTS):
#             ts = base - timedelta(minutes=random.randint(0, 60 * 20))
#             evt = {
#                 "event_id": f"evt-{i}",
#                 "timestamp": ts.isoformat().replace("+00:00", "Z"),
#                 "user_id": random.randint(1, 100),
#                 "item_id": random.randint(1, 100),
#                 "event_type": random.choice(["view", "click", "purchase"]),
#             }
#             if random.random() < ERROR_SHARE:
#                 # портим запись
#                 choice = random.choice(["user_id", "timestamp", "event_type"])
#                 if choice == "user_id":
#                     evt["user_id"] = 0
#                 elif choice == "timestamp":
#                     evt["timestamp"] = "not-a-date"
#                 else:
#                     evt["event_type"] = "unknown"
#             f.write(json.dumps(evt, ensure_ascii=False) + "\n")
#     print(f"written {N_EVENTS} events to {out}")


if __name__ == "__main__":
    main()