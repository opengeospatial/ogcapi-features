"""
Executable tests for the Abstract Test Suite (Annex A) of OGC API - Features -
Part 8: Sorting.

The tests of the Conformance Class "Sorting" are generic; they are executed
with the input of the Conformance Class "Features Sorting", that is, on the
Features resources of the feature collections, with GeoJSON. The test
/conf/features-sorting/sortby reports the result of the Sorting tests (and
executes those that have not been executed, for example with --only).

Test parameters (see README):

    sortby-invalid   an invalid sortby expression
                     (default: "THIS IS NOT A SORTBY EXPRESSION")
"""

import re
from datetime import date, datetime, timezone
from itertools import product

import core
from core import ats, check, step, require, Skip, Fail, GEOJSON, JSON, SCHEMA_JSON, REL_SORTABLES

PART = {
    "number": 8,
    "title": "OGC API - Features - Part 8: Sorting",
    "standard": "ogcapi-features-8",
    "version": "1.0",
    "classes": {
        "sorting": "Sorting",
        "features-sorting": "Features Sorting",
    },
}

SORTBY_INVALID = "THIS IS NOT A SORTBY EXPRESSION"
SUCCESS = (200,)        # acceptable status codes for a successful sortby execution (Features)
UNSUCCESSFUL = (400,)   # acceptable status codes for an unsuccessful sortby execution (Features)

# state shared by the tests
RES = {}        # collection id -> {"sortables_url", "default", "sortables", "additional",
                #                   "unsorted", "checkable"}
PASSED = set()  # names of the tests that passed
SORTING_RESULTS = {}  # name of a Sorting test -> "PASS", "FAIL: ...", "SKIP: ..."
SORTING_TESTS = []    # (name, function) of the Sorting tests, in Annex A order


# ------------------------------------------------------------------ helpers

def sorting_test(name, purpose, requirements=()):
    """Registers a test of the Conformance Class "Sorting" and records its
    result for /conf/features-sorting/sortby."""
    def deco(fn):
        def run():
            try:
                fn()
            except Skip as e:
                SORTING_RESULTS[name] = f"SKIP: {e}"
                raise
            except Fail as e:
                SORTING_RESULTS[name] = f"FAIL: {e}"
                raise
            except Exception as e:
                SORTING_RESULTS[name] = f"ERROR: {type(e).__name__}: {e}"
                raise
            SORTING_RESULTS[name] = "PASS"
            PASSED.add(name)
        SORTING_TESTS.append((name, run))
        return ats(8, "sorting", name, purpose, requirements)(run)
    return deco


def given(test):
    require(test in PASSED, f"test \"{test}\" was not successful")


def collect(errors, fn, *args):
    """Calls fn and adds the message of a Fail to errors."""
    try:
        return fn(*args)
    except Fail as e:
        errors.append(str(e))
        return None


def report(errors):
    check(not errors, "; ".join(errors))


def resources():
    """The sortable resources: the Features resources of the feature
    collections, with the URI of their Sortables resource and their default
    sort order (the input of the Conformance Class "Features Sorting")."""
    if not RES:
        for coll in core.feature_collections():
            cid = coll["id"]
            doc = core.collection(cid)
            RES[cid] = {
                "sortables_url": core.link(doc, REL_SORTABLES),
                "default": doc.get("defaultSortOrder"),
            }
    return RES


def fetch(cid, params=None, what=None):
    """GET on the Features resource with GeoJSON; asserts a successful
    execution and returns the response document."""
    if what:
        step(what)
    url = core.items_url(cid, params)
    r = core.get(url, GEOJSON)
    check(r.status in SUCCESS, f"GET {url}: status {r.status}, expected "
          f"{' or '.join(map(str, SUCCESS))}", r)
    check(r.media_type() == GEOJSON,
          f"GET {url}: Content-Type {r.header('Content-Type')}, expected {GEOJSON}", r)
    doc = r.json()
    check(isinstance(doc.get("features"), list), f"GET {url}: no member \"features\"", r)
    doc["_url"] = url
    return doc


def with_next_page(doc):
    """The features of the response followed by those of the next page, if
    there is a link with the relation type "next"."""
    features = list(doc["features"])
    href = core.link(doc, "next")
    if href:
        step("retrieve the next page to check the order across pages")
        r = core.get(href, GEOJSON)
        check(r.status == 200, f"GET {href} (next): status {r.status}, expected 200", r)
        features += r.json().get("features", [])
    return features


def value(feature, name):
    """The value of the property in a GeoJSON feature; None if missing or null."""
    props = feature.get("properties") or {}
    return props.get(name)


def kind_of(schema):
    """The kind of values of an order-checkable sortable per its schema."""
    if not isinstance(schema, dict):
        return None
    if schema.get("type") in ("integer", "number"):
        return "number"
    if schema.get("type") == "string" and schema.get("format") in ("date", "date-time"):
        return schema["format"]
    return None


def parse(kind, v):
    """A comparable value; raises ValueError if the value does not match the
    kind."""
    if kind == "number":
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError(f"not a number: {v!r}")
        return v
    if not isinstance(v, str):
        raise ValueError(f"not a string: {v!r}")
    if kind == "date":
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise ValueError(f"not a date: {v!r}")
        return date.fromisoformat(v)
    t = datetime.fromisoformat(v.replace("z", "Z"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def checkable_sortables(cid):
    """The order-checkable sortables of a collection, from its Sortables
    resource and the responses of the test "sortby-param" (the unsorted
    result and the responses to sortby=x and sortby=-x): name -> kind."""
    res = RES[cid]
    result = {}
    for name, schema in res["sortables"].items():
        kind = kind_of(schema)
        if kind is None:
            continue
        features = res["unsorted"]["features"] + res["sorted"].get(name, [])
        values = [value(f, name) for f in features]
        values = [v for v in values if v is not None]
        if not values:
            continue
        try:
            for v in values:
                parse(kind, v)
        except ValueError:
            continue
        result[name] = kind
    return result


def parse_keys(expression):
    """[(name, descending)] of a sortby expression given as a list of strings."""
    keys = []
    for item in expression:
        if item.startswith("-"):
            keys.append((item[1:], True))
        elif item.startswith("+"):
            keys.append((item[1:], False))
        else:
            keys.append((item, False))
    return keys


def _cmp(a, b, desc, nulls_first):
    if a is None and b is None:
        return 0
    if a is None:
        return -1 if nulls_first else 1
    if b is None:
        return 1 if nulls_first else -1
    if a == b:
        return 0
    r = -1 if a < b else 1
    return -r if desc else r


def order_violation(features, keys, kinds):
    """None if the features match the order of the sort keys (see the terms
    in the Conformance Class "Sorting"), otherwise a description of the first
    violation. Only the sort keys up to the first one that is not
    order-checkable are compared; resources without a value precede or follow
    all resources with a value, per sort key."""
    compared = []
    for name, desc in keys:
        if name not in kinds:
            break
        compared.append((name, desc))
    if not compared:
        return None
    rows = []
    for f in features:
        row = []
        for name, _ in compared:
            v = value(f, name)
            try:
                row.append(None if v is None else parse(kinds[name], v))
            except ValueError as e:
                return f"feature {f.get('id')}: {name}: {e}"
        rows.append((f.get("id"), row))
    first = None
    for nulls in product((True, False), repeat=len(compared)):
        violation = None
        for (id_a, a), (id_b, b) in zip(rows, rows[1:]):
            for i, (name, desc) in enumerate(compared):
                c = _cmp(a[i], b[i], desc, nulls[i])
                if c < 0:
                    break
                if c > 0:
                    violation = (f"feature {id_a} ({name}={a[i]}) precedes feature {id_b} "
                                 f"({name}={b[i]})")
                    break
            if violation:
                break
        if violation is None:
            return None
        first = first or violation
    return first


def expression(keys):
    return ",".join(("-" if desc else "+") + name for name, desc in keys)


def assert_order(errors, cid, features, keys, kinds, request):
    violation = order_violation(features, keys, kinds)
    if violation:
        errors.append(f"{cid}, {request}: the features do not match the order of "
                      f"{expression(keys)}: {violation}")


def conformance_test(cls):
    url = f"{core.CFG.landing_page}/conformance"
    step("retrieve the conformance declaration")
    r = core.get(url, JSON)
    check(r.status == 200, f"GET {url}: status {r.status}, expected 200", r)
    check(r.media_type() == JSON, f"GET {url}: Content-Type {r.header('Content-Type')}, "
          f"expected {JSON}", r)
    conforms = r.json().get("conformsTo")
    check(isinstance(conforms, list) and all(isinstance(c, str) for c in conforms),
          "$.conformsTo is not a string array")
    uris = [core.conformance_uri(8, cls)] + [core.conformance_uri(8, cls, v)
                                              for v in core.CFG.accept_version]
    check(any(u in conforms for u in uris), f"$.conformsTo does not include {uris[0]}")


# ------------------------------------------------- Conformance Class "Sorting"

@sorting_test("get-conformance", "Check that the API declares support for the conformance class")
def sorting_get_conformance():
    conformance_test("sorting")


@sorting_test("get-sortables", "Retrieve the sortables of every sortable resource")
def get_sortables():
    errors = []
    res = resources()
    require(res, "the API has no feature collections")
    for cid, r in res.items():
        url = r["sortables_url"]
        if not url:
            errors.append(f"{cid}: the collection has no link with the relation type "
                          f"{REL_SORTABLES}")
            continue
        step(f"retrieve the sortables of {cid}")
        resp = core.get(url, SCHEMA_JSON)
        if resp.status != 200 or resp.media_type() != SCHEMA_JSON:
            errors.append(f"GET {url}: status {resp.status}, Content-Type "
                          f"{resp.header('Content-Type')}, expected 200 and {SCHEMA_JSON}")
            continue
        doc = resp.json()
        props = doc.get("properties")
        if not isinstance(props, dict):
            errors.append(f"{url}: no member \"properties\"")
            continue
        r["sortables"] = props
        r["additional"] = doc.get("additionalProperties", True)
    report(errors)


@sorting_test("sortby-param", "Check that the query parameter sortby is supported for every sortable",
              ["/req/sorting/sortby-definition"])
def sortby_param():
    given("get-sortables")
    errors = []
    for cid, r in RES.items():
        r["unsorted"] = collect(errors, fetch, cid, None, f"{cid}: unsorted result")
        if r["unsorted"] is None:
            continue
        r["sorted"] = {}
        for name in r["sortables"]:
            for expr in (name, "-" + name):
                doc = collect(errors, fetch, cid, {"sortby": expr},
                              f"{cid}: sortby={expr} is supported")
                if doc is not None:
                    r["sorted"].setdefault(name, []).extend(doc["features"])
        r["checkable"] = checkable_sortables(cid)
    report(errors)


@sorting_test("sortby-order", "Check that the resources in a response are in the order of the sortby expression",
              ["/req/sorting/sortby-definition", "/req/sorting/sortby-response"])
def sortby_order():
    given("sortby-param")
    targets = {cid: r for cid, r in RES.items() if r.get("checkable")}
    require(targets, "no sortable resource has an order-checkable sortable")
    errors = []
    for cid, r in targets.items():
        kinds = r["checkable"]
        for name in kinds:
            for expr in (name, "+" + name, "-" + name):
                doc = collect(errors, fetch, cid, {"sortby": expr},
                              f"{cid}: order of sortby={expr} (including the next page)")
                if doc is None:
                    continue
                features = collect(errors, with_next_page, doc)
                if features is not None:
                    assert_order(errors, cid, features, parse_keys([expr]), kinds,
                                 f"sortby={expr}")
        if len(kinds) >= 2:
            # the first key with the most repeated values, so that the second key matters
            def repeats(name):
                values = [value(f, name) for f in r["unsorted"]["features"]]
                values = [repr(v) for v in values if v is not None]
                return len(values) - len(set(values))
            first = max(kinds, key=repeats)
            second = next(n for n in kinds if n != first)
            expr = f"{first},-{second}"
            doc = collect(errors, fetch, cid, {"sortby": expr}, f"{cid}: order of sortby={expr}")
            if doc is not None:
                assert_order(errors, cid, doc["features"], parse_keys([first, "-" + second]),
                             kinds, f"sortby={expr}")
    report(errors)


@sorting_test("sortby-invalid", "Check that an invalid value of the query parameter sortby is rejected",
              ["/req/sorting/sortby-definition", "/req/sorting/sortby-response"])
def sortby_invalid():
    given("get-sortables")
    errors = []
    for cid, r in RES.items():
        sortable = next(iter(r["sortables"]), "id")
        invalid = core.param("sortby-invalid", cid, SORTBY_INVALID)
        for expr, what in ((invalid, "an invalid sortby expression"),
                           ("", "an empty list"),
                           (f"{sortable},,{sortable}", "a list with an empty item")):
            url = core.items_url(cid, {"sortby": expr})
            step(f"{cid}: sortby={expr} ({what}) is rejected")
            resp = core.get(url, GEOJSON)
            if resp.status not in UNSUCCESSFUL:
                errors.append(f"GET {url} ({what}): status {resp.status}, expected "
                              f"{' or '.join(map(str, UNSUCCESSFUL))}")
    report(errors)


@sorting_test("sortby-order-default", "Check that the default sort order is supported",
              ["/req/sorting/default-sort-order"])
def sortby_order_default():
    given("sortby-param")
    targets = {cid: r for cid, r in RES.items() if r.get("default") is not None}
    require(targets, "no sortable resource has a declared default sort order")
    errors = []
    for cid, r in targets.items():
        default = r["default"]
        if not (isinstance(default, list) and all(isinstance(s, str) for s in default)):
            errors.append(f"{cid}: the default sort order is not an array of strings: {default!r}")
            continue
        unknown = [s for s in default if s.lstrip("+-") not in r["sortables"]
                   or len(s) - len(s.lstrip("+-")) > 1]
        if unknown:
            errors.append(f"{cid}: not a sortable, optionally preceded by + or -, in the default "
                          f"sort order: {', '.join(unknown)}")
        plain = collect(errors, fetch, cid, None, f"{cid}: default sort order without sortby")
        explicit = collect(errors, fetch, cid, {"sortby": ",".join(default)},
                           f"{cid}: the default sort order as the sortby expression")
        if plain is None or explicit is None:
            continue
        a, b = plain["features"], explicit["features"]
        if len(a) != len(b):
            errors.append(f"{cid}: {len(a)} features without sortby, {len(b)} with "
                          f"sortby={','.join(default)}")
            continue
        for name, _ in parse_keys(default):
            if any(value(f, name) is not None for f in a + b):
                if [value(f, name) for f in a] != [value(f, name) for f in b]:
                    errors.append(f"{cid}: the values of {name} differ between the responses "
                                  f"without sortby and with sortby={','.join(default)}")
        assert_order(errors, cid, a, parse_keys(default), r.get("checkable", {}),
                     "without sortby")
    report(errors)


@sorting_test("unknown-sortable", "Check that unknown sortables are rejected, if this is declared in the Sortables resource",
              ["Part 5: /req/sortables/response"])
def unknown_sortable():
    given("get-sortables")
    targets = {cid: r for cid, r in RES.items() if r.get("additional") is False}
    require(targets, "no Sortables resource has additionalProperties: false")
    errors = []
    for cid, r in targets.items():
        unknown = "this_is_not_a_sortable"
        while unknown in r["sortables"]:
            unknown += "_"
        url = core.items_url(cid, {"sortby": unknown})
        step(f"{cid}: sortby with a name that is not a sortable is rejected")
        resp = core.get(url, GEOJSON)
        if resp.status not in UNSUCCESSFUL:
            errors.append(f"GET {url}: status {resp.status}, expected "
                          f"{' or '.join(map(str, UNSUCCESSFUL))}")
    report(errors)


# ---------------------------------------- Conformance Class "Features Sorting"

@ats(8, "features-sorting", "get-conformance",
     "Check that the API declares support for the conformance class")
def features_get_conformance():
    conformance_test("features-sorting")
    PASSED.add("features/get-conformance")


@ats(8, "features-sorting", "get-collections",
     "Retrieve the list of feature collections provided by the API")
def get_collections():
    given("features/get-conformance")
    url = f"{core.CFG.landing_page}/collections"
    step("retrieve the collections")
    r = core.get(url, JSON)
    check(r.status == 200 and r.media_type() == JSON,
          f"GET {url}: status {r.status}, Content-Type {r.header('Content-Type')}, "
          f"expected 200 and {JSON}", r)
    check(isinstance(r.json().get("collections"), list), "$.collections is not an array", r)
    require(core.feature_collections(), "the API has no feature collections")
    PASSED.add("features/get-collections")


@ats(8, "features-sorting", "get-collection",
     "Retrieve the URI of the Sortables resource and the default sort order of every feature collection",
     ["/req/features-sorting/default-sort-order"])
def get_collection():
    given("features/get-collections")
    errors = []
    for coll in core.feature_collections():
        cid = coll["id"]
        url = f"{core.CFG.landing_page}/collections/{cid}"
        step(f"retrieve the collection {cid}")
        r = core.get(url, JSON)
        if r.status != 200 or r.media_type() != JSON:
            errors.append(f"GET {url}: status {r.status}, Content-Type "
                          f"{r.header('Content-Type')}, expected 200 and {JSON}")
            continue
        if not core.link(r.json(), REL_SORTABLES):
            errors.append(f"{cid}: no link with the relation type {REL_SORTABLES}")
    report(errors)
    PASSED.add("features/get-collection")


@ats(8, "features-sorting", "sortby", "Check that the API supports sorting on the Features resource",
     ["/req/features-sorting/sortby-param", "/req/features-sorting/response",
      "/req/features-sorting/default-sort-order"])
def features_sortby():
    given("features/get-collection")
    for name, fn in SORTING_TESTS:
        if name not in SORTING_RESULTS:
            try:
                fn()
            except (Skip, Fail):
                pass
            except Exception:  # noqa: BLE001 - recorded in SORTING_RESULTS
                pass
    failed = [f"/conf/sorting/{n}: {SORTING_RESULTS[n]}" for n, _ in SORTING_TESTS
              if not SORTING_RESULTS[n].startswith(("PASS", "SKIP"))]
    check(not failed, "the tests of the Conformance Class \"Sorting\" failed: " + "; ".join(failed))


# Test dataset: (collection, query parameters, expected ids, sort key or None).
# With a sort key, only the features with a value for it are listed; all
# features are retrieved and the order of those features is compared.
TEST_DATA = [
    ("ne_110m_populated_places_simple", {"sortby": "-pop_max", "limit": 5}, [234, 219, 225, 235, 240], None),
    ("ne_110m_populated_places_simple", {"limit": 5}, [234, 219, 225, 235, 240], None),
    ("ne_110m_populated_places_simple", {"sortby": "pop_max", "limit": 5}, [10, 1, 6, 8, 9], None),
    ("ne_110m_populated_places_simple", {"sortby": "+pop_max", "limit": 5}, [10, 1, 6, 8, 9], None),
    ("ne_110m_populated_places_simple", {"sortby": "date"}, [168, 205, 198], "date"),
    ("ne_110m_populated_places_simple", {"sortby": "start"}, [168, 198, 205], "start"),
    ("ne_110m_populated_places_simple", {"sortby": "-end"}, [198, 205, 168], "end"),
    ("ne_110m_admin_0_countries", {"sortby": "CONTINENT,-POP_EST", "limit": 5}, [57, 166, 164, 12, 26], None),
    ("ne_110m_admin_0_countries", {"sortby": "NAME", "limit": 5}, [104, 126, 83, 75, 160], None),
    ("ne_110m_rivers_lake_centerlines", {"sortby": "-name", "limit": 4}, [13, 4, 6, 3], None),
    ("ne_10m_admin_0_countries", {"sortby": "-POP_EST"}, [1, 2], None),
]


@ats(8, "features-sorting", "test-data", "Test sorting against the test dataset",
     ["/req/features-sorting/sortby-param", "/req/features-sorting/response",
      "/req/features-sorting/default-sort-order", "/req/sorting/sortby-definition",
      "/req/sorting/sortby-response", "/req/sorting/default-sort-order"])
def test_data():
    core.require_test_data()
    given("features/get-collection")
    errors = []
    default = core.collection("ne_110m_populated_places_simple").get("defaultSortOrder")
    if default != ["-pop_max"]:
        errors.append(f"ne_110m_populated_places_simple: defaultSortOrder is {default!r}, "
                      f"expected [\"-pop_max\"]")
    for cid, params, expected, key in TEST_DATA:
        request = "&".join(f"{k}={v}" for k, v in params.items())
        expected = [str(i) for i in expected]
        if key is None:
            doc = collect(errors, fetch, cid, params, f"{cid}: {request}")
            if doc is None:
                continue
            actual = [str(f.get("id")) for f in doc["features"]]
        else:
            step(f"{cid}: {request} (all pages)")
            features = collect(errors, core.all_features, core.items_url(cid, params), GEOJSON)
            if features is None:
                continue
            actual = [str(f.get("id")) for f in features if value(f, key) is not None]
        if actual != expected:
            errors.append(f"{cid}, {request}: ids {', '.join(actual)}, expected "
                          f"{', '.join(expected)}")
    report(errors)
