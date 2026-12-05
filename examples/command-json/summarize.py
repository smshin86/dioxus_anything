import json
import sys

text = sys.stdin.read()
if not text.strip():
    print(json.dumps({"error": "text is required"}))
    raise SystemExit(2)
print(json.dumps({"text": text, "words": len(text.split())}))
