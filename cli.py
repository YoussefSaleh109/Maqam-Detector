"""Command line: python cli.py <audio file or YouTube link> [--json out.json]"""
import argparse
import json
import tempfile

from maqam_detector import engine


def main():
    ap = argparse.ArgumentParser(description="Find the maqam of a song.")
    ap.add_argument("source", help="audio file or YouTube link")
    ap.add_argument("--json", help="also save the full result to this file")
    a = ap.parse_args()
    result, _ = engine.analyze(a.source, tempfile.mkdtemp(prefix="maqam-"), model="tiny",
                               progress=lambda s, p: print(f"\r{s}… {int(p * 100)}%   ", end="", flush=True))
    r = result.to_dict()
    print(f"\n\n{r['title']}\nMain maqam: {r['name']} ({r['name_ar']}) on {r['tonic']}  [{r['confidence']}, {int(r['probability'] * 100)}%]")
    same = r["same_notes"]
    if same:
        print(f"  same notes, could also be: {same['name']} on {same['tonic']}")
    for c in r["candidates"][1:3]:
        if same and c["maqam"] == same["maqam"]:
            continue
        print(f"  also possible: {c['name']} on {c['tonic']}")
    print("\nTimeline:")
    for s in r["timeline"]:
        label = f"{s['name']} on {s['tonic']} [{s['confidence']}]" if s["maqam"] else "(no clear melody)"
        print(f"  {int(s['start'] // 60)}:{int(s['start'] % 60):02d}  {label}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
