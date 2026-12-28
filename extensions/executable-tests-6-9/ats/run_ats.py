#!/usr/bin/env python3
"""
Executable tests for the Abstract Test Suites (Annex A) of OGC API - Features -
Parts 6 to 9 (Property Selection, Geometry Simplification, Sorting, Text
Search).

The tests of each part are in a module partN.py in this directory; the shared
code is in core.py. The runner loads the modules that exist, retrieves the
conformance declaration of the Web API under test and executes the tests of
every declared conformance class, part by part, in the order of Annex A. Only
the Python 3 standard library is required.

The Web API under test is identified by its landing page URI. The tests run
on all feature collections of the API, unless --collection restricts them.
Test parameters that the Abstract Test Suites list (for example the
properties that a text search covers) are given in a JSON file
(--parameters):

    {
      "<parameter>": <value for all collections>,
      "collections": {
        "<collectionId>": {"<parameter>": <value for this collection>}
      }
    }

The tests named "test-data" compare responses with the expected results for
the test dataset in ../data; they are skipped unless --test-data is given,
since they only apply to an API that publishes that dataset.
"""

import argparse
import glob
import importlib
import os
import sys

import core

HERE = os.path.dirname(os.path.abspath(__file__))


def load_modules(parts):
    """Imports the modules partN.py (all, or the parts given) in the order
    of the part numbers."""
    sys.path.insert(0, HERE)
    found = []
    for path in glob.glob(os.path.join(HERE, "part*.py")):
        name = os.path.splitext(os.path.basename(path))[0]
        number = name[4:]
        if number.isdigit():
            found.append((int(number), name))
    for number, name in sorted(found):
        if parts and number not in parts:
            continue
        module = importlib.import_module(name)
        part = module.PART
        if part["number"] != number:
            raise SystemExit(f"{name}.py declares Part {part['number']}")
        core.PARTS[number] = part
    for test in core.TESTS:
        part, cls = test[0], test[1]
        if part not in core.PARTS or cls not in core.PARTS[part]["classes"]:
            raise SystemExit(f"test /conf/{cls}/{test[2]} of Part {part}: unknown conformance class")
    # tests of a part in the order of its conformance classes, then in registration order
    order = {(p, c): i for p in core.PARTS for i, c in enumerate(core.PARTS[p]["classes"])}
    core.TESTS.sort(key=lambda t: (t[0], order[(t[0], t[1])]))


def selected(part, cls, name):
    test_id = f"/conf/{cls}/{name}"
    return core.CFG.only is None or any(o in test_id for o in core.CFG.only)


def list_tests():
    for number, part in core.PARTS.items():
        print(f"{part['title']} ({core.SPEC}/{part['standard']}/{part['version']})")
        for cls, label in part["classes"].items():
            print(f"  /conf/{cls} — {label}")
            for p, c, name, _, purpose, reqs in core.TESTS:
                if (p, c) == (number, cls) and selected(p, c, name):
                    print(f"    /conf/{c}/{name}: {purpose}")
                    for req in reqs:
                        print(f"        {req}")
    if not core.PARTS:
        print("No test modules (ats/partN.py) found.")


def run_tests():
    results = []
    current = None
    enabled = False
    for part, cls, name, fn, purpose, _ in core.TESTS:
        test_id = f"/conf/{cls}/{name}"
        if not selected(part, cls, name):
            continue
        if (part, cls) != current:
            if part != (current or (None,))[0]:
                print(f"=== {core.PARTS[part]['title']} ===")
            current = (part, cls)
            enabled = core.declares(part, cls)
            how = "declared" if enabled else "NOT declared, tests skipped"
            if enabled and core.conformance_uri(part, cls) not in core.CONFORMS:
                how += " (via --assume or --accept-version)"
            print(f"== /conf/{cls} — {core.PARTS[part]['classes'][cls]}: {how} ==")
        full_id = f"Part {part} {test_id}"
        if not enabled:
            results.append((full_id, "SKIP", "conformance class not declared"))
            print(f"  SKIP {test_id}")
            continue
        if core.CFG.verbose:
            print(f"  ---- {test_id}: {purpose}")
        core.STEP = None
        try:
            fn()
            results.append((full_id, "PASS", ""))
            print(f"  PASS {test_id}")
        except core.Skip as e:
            results.append((full_id, "SKIP", str(e)))
            print(f"  SKIP {test_id}\n       condition not met: {e}")
        except core.Fail as e:
            results.append((full_id, "FAIL", str(e)))
            print(f"  FAIL {test_id}\n       {e}")
        except Exception as e:  # noqa: BLE001 - report and continue with the next test
            results.append((full_id, "ERROR", f"{type(e).__name__}: {e}"))
            print(f"  ERROR {test_id}\n       {type(e).__name__}: {e}")
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("--landing-page", required=True, help="landing page URI of the Web API under test")
    ap.add_argument("--collection", action="append", default=[], metavar="ID",
                    help="run the tests only on this feature collection (repeatable)")
    ap.add_argument("--parameters", metavar="FILE", help="JSON file with the test parameters")
    ap.add_argument("--test-data", action="store_true",
                    help="the API publishes the test dataset: run the \"test-data\" tests")
    ap.add_argument("--data-dir", default=os.path.join(HERE, "..", "data"),
                    help="directory of the test dataset (default: ../data)")
    ap.add_argument("--part", action="append", type=int, default=[], metavar="N",
                    help="run only the tests of Part N (repeatable)")
    ap.add_argument("--only", action="append", metavar="ID",
                    help="run only the tests whose id contains this string, e.g. /conf/sorting "
                         "or /conf/sorting/sortby-param (repeatable)")
    ap.add_argument("--assume", action="append", default=[], metavar="CLASS",
                    help="treat a conformance class (e.g. sorting) as declared")
    ap.add_argument("--accept-version", action="append", default=[], metavar="VERSION",
                    help="also accept conformance class URIs with this version, e.g. 0.0 for an "
                         "implementation of a draft (repeatable)")
    ap.add_argument("--max-pages", type=int, default=100,
                    help="maximum number of pages to follow with \"next\" links (default: 100)")
    ap.add_argument("--timeout", type=int, default=60, help="timeout of a request in seconds")
    ap.add_argument("--list", action="store_true", help="list the tests and exit")
    ap.add_argument("--verbose", action="store_true", help="log every request and what it tests")
    cfg = ap.parse_args()
    cfg.landing_page = cfg.landing_page.rstrip("/")
    core.CFG = cfg
    core.load_parameters(cfg.parameters)
    load_modules(cfg.part)

    if cfg.list:
        list_tests()
        return 0

    r = core.get(f"{cfg.landing_page}/conformance", core.JSON)
    if r.status != 200:
        print(f"FATAL: GET {cfg.landing_page}/conformance returned {r.status}", file=sys.stderr)
        return 2
    core.CONFORMS = r.json().get("conformsTo", [])
    print(f"API under test: {cfg.landing_page}")
    print(f"Declared conformance classes ({len(core.CONFORMS)}):")
    for uri in core.CONFORMS:
        print(f"  {uri}")
    print()
    if not core.PARTS:
        print("No test modules (ats/partN.py) found.")
        return 0

    results = run_tests()

    print()
    n = {s: sum(1 for _, st, _ in results if st == s) for s in ("PASS", "FAIL", "ERROR", "SKIP")}
    print(f"Summary: {n['PASS']} passed, {n['FAIL']} failed, {n['ERROR']} errors, "
          f"{n['SKIP']} skipped (of {len(results)} tests)")
    for test_id, status, msg in results:
        if status in ("FAIL", "ERROR"):
            print(f"  {status} {test_id}: {msg[:300]}")
    if core.NOTES:
        print(f"Notes: {len(core.NOTES)}")
        for msg in core.NOTES:
            print(f"  {msg}")
    return 1 if (n["FAIL"] or n["ERROR"]) else 0


if __name__ == "__main__":
    sys.exit(main())
