"""Command-line interface (works with or without the API running; both share the same database).

  python -m app.cli bootstrap              # reset DB, load Data_Pack baseline, generate history, run invalid-ingest test
  python -m app.cli replay B               # replay scenario A–E (prints rank changes)
  python -m app.cli ingest <file.csv|json> # ingest any Data_Pack-format file (entity inferred from header)
  python -m app.cli holdout [--apply]      # holdout self-test
  python -m app.cli queue                  # print the current ranked queue
"""
import json
import sys
from pathlib import Path

from .logging_setup import setup_logging


def main(argv):
    setup_logging()
    import logging
    logging.getLogger("aqua").setLevel(logging.WARNING)
    from . import pipeline, scenarios
    from .main import ingest_path
    if not argv:
        print(__doc__)
        return 1
    cmd = argv[0]
    if cmd == "bootstrap":
        r = scenarios.bootstrap()
        print(json.dumps({k: v for k, v in r.items() if k != "invalid_ingest_test"} | {"invalid_rejected": r["invalid_ingest_test"]["rejected"]}, indent=2))
    elif cmd == "replay":
        r = scenarios.replay(argv[1])
        print(f"Scenario {r['scenario']}: {r['name']}\nExpected: {r['expect']}\nas_of: {r['as_of']}")
        for c in r["changes"]:
            b, a = c["before"], c["after"]
            print(f"  {c['dma_id']}: rank {b.get('rank')} → {a['rank']}  score {b.get('score')} → {a['score']}  conf {b.get('band')} → {a['band']}  {a['hypotheses']}  action={a['action']}")
    elif cmd == "ingest":
        print(json.dumps(ingest_path(Path(argv[1]), source=f"cli:{Path(argv[1]).name}"), indent=2, ensure_ascii=False))
    elif cmd == "holdout":
        print(json.dumps(scenarios.holdout_selftest(apply="--apply" in argv), indent=2))
    elif cmd == "queue":
        res = pipeline.compute()
        print(f"as_of {res['as_of']}  mode={res['mode']}  policy={res['policy_version']}  model={res['model_version']}")
        for it in res["items"]:
            print(f"#{it['rank']:<2} {it['dma_id']}  score {it['priority_score']:5.1f}  conf {it['confidence']:.2f} ({it['confidence_band']:<6}) "
                  f"{'REVIEW ' if it['review_required'] else '       '}{','.join(it['hypotheses'])}  → {it['action_label']}")
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
