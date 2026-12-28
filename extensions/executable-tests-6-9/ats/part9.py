"""
Executable tests for the Abstract Test Suite (Annex A) of OGC API - Features -
Part 9: Text Search.

The tests of the Conformance Classes "Text Search" and "Required and Excluded
Terms" are generic; they are executed with the input of the Conformance Class
"Features Text Search", that is, on the Features resources of the feature
collections, with GeoJSON. The tests /conf/features-text-search/text-search-on-items
and /conf/features-text-search/required-excluded-terms report the results of
these tests (and execute those that have not been executed, for example with
--only).

Test parameters (see README), per collection; the generic tests are executed
on the collections for which all of them are given:

    text-fields   the names of all feature properties that q searches
    word1, word2  two words that occur in the text fields and that are not
                  part of each other
    words         two or more words, separated by a single space, that occur
                  together in a text field
    nomatch       a word that does not occur in the text fields, not even as
                  part of a longer word
"""

import re
from urllib.parse import quote

import core
from core import ats, check, step, require, Skip, Fail, GEOJSON, JSON

PART = {
    "number": 9,
    "title": "OGC API - Features - Part 9: Text Search",
    "standard": "ogcapi-features-9",
    "version": "1.0",
    "classes": {
        "text-search": "Text Search",
        "required-excluded-terms": "Required and Excluded Terms",
        "features-text-search": "Features Text Search",
    },
}

SUCCESS = (200,)        # acceptable status codes for a successful text search execution (Features)
UNSUCCESSFUL = (400,)   # acceptable status codes for an unsuccessful execution (Features)
INPUT = ("text-fields", "word1", "word2", "words", "nomatch")

# the whitespace characters (Unicode property White_Space)
WS = "[\t-\r \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]"

# state shared by the tests
PASSED = set()  # (class, name) of the tests that passed
RESULTS = {}    # (class, name) of a generic test -> "PASS", "FAIL: ...", "SKIP: ..."
GENERIC = []    # (class, name, function) of the generic tests, in Annex A order


# ------------------------------------------------------------------ helpers

def generic_test(cls, name, purpose, requirements=()):
    """Registers a test of a generic conformance class and records its result
    for the tests of the Conformance Class "Features Text Search"."""
    def deco(fn):
        def run():
            try:
                fn()
            except Skip as e:
                RESULTS[(cls, name)] = f"SKIP: {e}"
                raise
            except Fail as e:
                RESULTS[(cls, name)] = f"FAIL: {e}"
                raise
            except Exception as e:
                RESULTS[(cls, name)] = f"ERROR: {type(e).__name__}: {e}"
                raise
            RESULTS[(cls, name)] = "PASS"
            PASSED.add((cls, name))
        GENERIC.append((cls, name, run))
        return ats(9, cls, name, purpose, requirements)(run)
    return deco


def given(cls, name):
    require((cls, name) in PASSED, f"test \"/conf/{cls}/{name}\" was not successful")


def report(errors):
    check(not errors, "; ".join(errors))


def resources():
    """The searchable resources: collection id -> input, for the feature
    collections for which all test parameters are given."""
    result = {}
    for coll in core.feature_collections():
        values = {k: core.param(k, coll["id"]) for k in INPUT}
        if all(values.values()):
            result[coll["id"]] = values
    require(result, "no feature collection with the test parameters " + ", ".join(INPUT))
    return result


def q_url(cid, q):
    """The URL of the Features resource with the percent-encoded value q."""
    return f"{core.items_url(cid)}?q={q}"


def search(cid, q, what=None):
    """The features on all pages of the response to q (percent-encoded), keyed
    by id; asserts a successful execution."""
    url = first = q_url(cid, q)
    step(f"{cid}: {what}" if what else None)
    features = []
    seen = set()
    while url and url not in seen:
        check(len(seen) < core.CFG.max_pages, f"GET {first}: more than {core.CFG.max_pages} "
              "pages (raise the limit with --max-pages)")
        seen.add(url)
        r = core.get(url, GEOJSON)
        check(r.status in SUCCESS, f"GET {url}: status {r.status}, expected "
              f"{' or '.join(map(str, SUCCESS))}", r)
        check(r.media_type() == GEOJSON,
              f"GET {url}: Content-Type {r.header('Content-Type')}, expected {GEOJSON}", r)
        doc = r.json()
        check(isinstance(doc.get("features"), list), f"GET {url}: no member \"features\"", r)
        features += doc["features"]
        url = core.link(doc, "next")
    return core.by_id(features)


def contains(feature, fields, text):
    """Whether a text field of the feature contains the text, ignoring case;
    a space in the text represents one or more whitespace characters."""
    pattern = f"{WS}+".join(re.escape(word) for word in text.split(" "))
    for name in fields:
        value = (feature.get("properties") or {}).get(name)
        for v in value if isinstance(value, list) else [value]:
            if isinstance(v, str) and re.search(pattern, v, re.IGNORECASE):
                return True
    return False


class Requests:
    """Executes the requests of a test for one collection and collects the
    errors."""

    def __init__(self, cid, values, errors):
        self.cid = cid
        self.fields = values["text-fields"]
        self.errors = errors
        self.results = {}

    def get(self, q, what=None):
        """The features of the response to q, None if the request failed."""
        if q not in self.results:
            try:
                self.results[q] = search(self.cid, q, what)
            except Fail as e:
                self.errors.append(str(e))
                self.results[q] = None
        return self.results[q]

    def every(self, q, what, condition):
        """Asserts that every feature in the response to q meets the condition."""
        features = self.get(q, what)
        wrong = [fid for fid, f in (features or {}).items()
                 if not condition(lambda text, f=f: contains(f, self.fields, text))]
        if wrong:
            self.errors.append(f"{self.cid}, q={q} ({what}): {len(wrong)} of {len(features)} "
                               f"features do not match, for example {', '.join(wrong[:5])}")

    def same(self, q1, q2, what):
        """Asserts that both requests return the same features."""
        a, b = self.get(q1, what), self.get(q2, what)
        if a is not None and b is not None and set(a) != set(b):
            self.errors.append(f"{self.cid}: q={q1} ({len(a)} features) and q={q2} ({len(b)} "
                               f"features) do not return the same features ({what})")

    def rejected(self, q, what):
        """Asserts that the value is rejected."""
        url = q_url(self.cid, q)
        step(f"{self.cid}: q={q} ({what}) is rejected")
        r = core.get(url, GEOJSON)
        if r.status not in UNSUCCESSFUL:
            self.errors.append(f"GET {url} ({what}): status {r.status}, expected "
                               f"{' or '.join(map(str, UNSUCCESSFUL))}")


def for_each_resource(fn):
    """Calls fn(requests, input) for every searchable resource; the search
    terms are given as text (input) and percent-encoded (requests.e)."""
    errors = []
    for cid, values in resources().items():
        requests = Requests(cid, values, errors)
        requests.e = {k: quote(values[k], safe="") for k in INPUT[1:]}
        fn(requests, values)
    report(errors)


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
    uris = [core.conformance_uri(9, cls)] + [core.conformance_uri(9, cls, v)
                                              for v in core.CFG.accept_version]
    check(any(u in conforms for u in uris), f"$.conformsTo does not include {uris[0]}")


# --------------------------------------------- Conformance Class "Text Search"

@generic_test("text-search", "get-conformance",
              "Check that the API declares support for the conformance class")
def text_search_get_conformance():
    conformance_test("text-search")


@generic_test("text-search", "q-param",
              "Check that the query parameter q is supported and that only matching resources are returned",
              ["/req/text-search/q-definition", "/req/text-search/q-response"])
def q_param():
    given("text-search", "get-conformance")

    def run(r, v):
        w1, w2, words, nomatch = (r.e[k] for k in ("word1", "word2", "words", "nomatch"))
        r.every(w1, "one word", lambda has: has(v["word1"]))
        r.every(words, "several words", lambda has: has(v["words"]))
        r.every(f"{w1},{w2}", "two search items", lambda has: has(v["word1"]) or has(v["word2"]))
        r.every(nomatch, "a word that does not occur", lambda has: False)
        r.same(quote(v["word1"].upper(), safe=""), quote(v["word1"].lower(), safe=""),
               "upper and lower case")
    for_each_resource(run)


@generic_test("text-search", "q-parsing",
              "Check that the value of q is split at unencoded commas before percent-decoding and "
              "that leading and trailing whitespace is removed",
              ["/req/text-search/q-parsing", "/req/text-search/q-response"])
def q_parsing():
    given("text-search", "q-param")

    def run(r, v):
        w1, w2, nomatch = (r.e[k] for k in ("word1", "word2", "nomatch"))
        literal = f"{v['word1']}, {v['word2']}"
        r.every(f"{w1}%2C%20{w2}", "a literal comma", lambda has: has(literal))
        r.every(f"{w1}%2C%20{w2},{nomatch}", "a literal comma and a separator",
                lambda has: has(literal))
        r.same(w1, f"%20{w1}%09", "leading and trailing whitespace")
        r.same(f"{w1},{w2}", f"{w1}%20,%20{w2}", "whitespace around the separator")
    for_each_resource(run)


@generic_test("text-search", "invalid-value", "Check that empty search items are rejected",
              ["/req/text-search/invalid-value"])
def text_search_invalid_value():
    given("text-search", "get-conformance")

    def run(r, v):
        w1, w2 = r.e["word1"], r.e["word2"]
        for q, what in (("", "an empty value"), ("%20", "only whitespace"),
                        (f"{w1},", "a trailing comma"), (f",{w1}", "a leading comma"),
                        (f"{w1},,{w2}", "consecutive commas"),
                        (f"{w1},%20,{w2}", "only whitespace between commas")):
            r.rejected(q, what)
    for_each_resource(run)


@generic_test("text-search", "single-term", "Check that + and - are literal characters",
              ["/req/text-search/single-term"])
def single_term():
    given("text-search", "get-conformance")
    require(not core.declares(9, "required-excluded-terms"),
            "the API declares the conformance class \"Required and Excluded Terms\"")

    def run(r, v):
        w1, w2 = r.e["word1"], r.e["word2"]
        r.every(f"{w1}%20-{w2}", "a literal -", lambda has: has(f"{v['word1']} -{v['word2']}"))
        r.every(f"{w1}%20%2B{w2}", "a literal +", lambda has: has(f"{v['word1']} +{v['word2']}"))
    for_each_resource(run)


# ----------------------------- Conformance Class "Required and Excluded Terms"

@generic_test("required-excluded-terms", "get-conformance",
              "Check that the API declares support for the conformance class")
def required_excluded_get_conformance():
    conformance_test("required-excluded-terms")


@generic_test("required-excluded-terms", "q-parsing-and-response",
              "Check that + and - at the beginning of a word are processed as operators and all "
              "other + and - as literal characters",
              ["/req/required-excluded-terms/q-parsing", "/req/required-excluded-terms/response"])
def required_excluded_q_parsing_and_response():
    given("required-excluded-terms", "get-conformance")

    def run(r, v):
        w1, w2, words, nomatch = (r.e[k] for k in ("word1", "word2", "words", "nomatch"))
        t1, t2 = v["word1"], v["word2"]
        for q in (f"%2B{w1}%20%2B{w2}", f"{w1}%20%2B{w2}"):
            r.every(q, "two required terms", lambda has: has(t1) and has(t2))
        r.same(f"%2B{w1}%20%2B{w2}", f"{w1}%20%2B{w2}", "first term with and without an operator")
        for q in (f"{w1}%20-{w2}", f"{nomatch},{w1}%20-{w2}"):
            r.every(q, "a required and an excluded term", lambda has: has(t1) and not has(t2))
        r.every(f"-{w1}", "only an excluded term", lambda has: not has(t1))
        for q in (f"%2B{words}", words):
            r.every(q, "a required term with several words", lambda has: has(v["words"]))
        r.same(f"%2B{words}", words, "several words with and without an operator")
        r.every(f"{w1}-{w2}", "a literal -", lambda has: has(f"{t1}-{t2}"))
        r.every(f"{w1}%2B{w2}", "a literal +", lambda has: has(f"{t1}+{t2}"))
    for_each_resource(run)


@generic_test("required-excluded-terms", "invalid-value",
              "Check that operators without a search term are rejected",
              ["/req/required-excluded-terms/invalid-value"])
def required_excluded_invalid_value():
    given("required-excluded-terms", "get-conformance")

    def run(r, v):
        w1, w2 = r.e["word1"], r.e["word2"]
        for q, what in (("%2B", "only the operator +"), ("-", "only the operator -"),
                        (f"{w1}%20-", "an operator at the end"),
                        (f"{w1}%20%2B%20{w2}", "an operator followed by whitespace"),
                        (f"--{w1}", "two operators"),
                        (f"{w1},-", "a search item with only an operator")):
            r.rejected(q, what)
    for_each_resource(run)


# ------------------------------------ Conformance Class "Features Text Search"

@ats(9, "features-text-search", "get-conformance",
     "Check that the API declares support for the conformance class")
def features_get_conformance():
    conformance_test("features-text-search")
    PASSED.add(("features-text-search", "get-conformance"))


@ats(9, "features-text-search", "get-collections",
     "Retrieve the list of feature collections provided by the API")
def get_collections():
    given("features-text-search", "get-conformance")
    url = f"{core.CFG.landing_page}/collections"
    step("retrieve the collections")
    r = core.get(url, JSON)
    check(r.status == 200 and r.media_type() == JSON,
          f"GET {url}: status {r.status}, Content-Type {r.header('Content-Type')}, "
          f"expected 200 and {JSON}", r)
    check(isinstance(r.json().get("collections"), list), "$.collections is not an array", r)
    require(core.feature_collections(), "the API has no feature collections")
    PASSED.add(("features-text-search", "get-collections"))


def generic_results(cls):
    """Reports the results of the tests of a generic conformance class."""
    given("features-text-search", "get-collections")
    resources()
    tests = [(name, fn) for c, name, fn in GENERIC if c == cls]
    for name, fn in tests:
        if (cls, name) not in RESULTS:
            try:
                fn()
            except Exception:  # noqa: BLE001 - recorded in RESULTS
                pass
    failed = [f"/conf/{cls}/{name}: {RESULTS[(cls, name)]}" for name, _ in tests
              if not RESULTS[(cls, name)].startswith(("PASS", "SKIP"))]
    check(not failed, f"the tests of the Conformance Class \"{PART['classes'][cls]}\" failed: "
          + "; ".join(failed))


@ats(9, "features-text-search", "text-search-on-items",
     "Check that the API supports text searching on the Features resource",
     ["/req/features-text-search/q-param", "/req/features-text-search/response"])
def text_search_on_items():
    generic_results("text-search")


@ats(9, "features-text-search", "required-excluded-terms",
     "Check that the API supports required and excluded search terms on the Features resource",
     ["/req/features-text-search/required-excluded-terms"])
def required_excluded_terms():
    require(core.declares(9, "required-excluded-terms"),
            "the conformance class \"Required and Excluded Terms\" is not declared")
    generic_results("required-excluded-terms")


COUNTRIES = "ne_110m_admin_0_countries"
COUNTRIES_10M = "ne_10m_admin_0_countries"
PLACES = "ne_110m_populated_places_simple"
RIVERS = "ne_110m_rivers_lake_centerlines"

# Test dataset: (collection, value of q as sent, expected ids in any order)
TEST_DATA = [
    (COUNTRIES, "canada", [4]),
    (COUNTRIES, "fiji,kenya", [1, 14]),
    (COUNTRIES, "ira", [85, 88, 108]),
    (COUNTRIES, "arab%20republic", [109, 164]),
    (COUNTRIES, "fiji%20republic", []),
    (COUNTRIES, "south%20%20africa", [26]),
    (COUNTRIES, "south%C2%A0africa", [26]),
    (COUNTRIES, "guinea-bissau", [63]),
    (COUNTRIES, "c%C3%B4te", [61]),
    (COUNTRIES, "C%C3%94TE", [61]),
    (PLACES, "s%C3%A3o", [136, 240]),
    (PLACES, "los%20angeles,washington%2C%20d.c.", [217, 218]),
    (PLACES, "new%20york%2C%20d.c.", []),
    (PLACES, "l_ndon", []),
    (PLACES, "%25", []),
    (RIVERS, "yangtze", [9, 13]),
    (COUNTRIES_10M, "republic", [1]),
]

TEST_DATA_OPERATORS = [
    (COUNTRIES, "%2Bguinea%20%2Brepublic", [62, 63, 70]),
    (COUNTRIES, "guinea%20%2Brepublic", [62, 63, 70]),
    (COUNTRIES, "guinea%20-republic", [8]),
    (COUNTRIES, "guinea%20-guinea-bissau", [8, 62, 70]),
    (COUNTRIES, "%2Bdemocratic%20republic", [3, 12, 25, 83, 93, 166]),
    (COUNTRIES, "democratic%20republic%20-congo", [3, 25, 83, 93, 166]),
    (COUNTRIES, "fiji,guinea%20-republic", [1, 8]),
    (COUNTRIES, "fiji,guinea%20%2Bstate", [1, 8]),
    (COUNTRIES, "korea%20-north,sudan%20-south", [15, 97]),
    (COUNTRIES_10M, "-republic", [2]),
    (COUNTRIES_10M, "italy,-republic", [1, 2]),
]


def compare_with_dataset(rows):
    core.require_test_data()
    given("features-text-search", "get-collections")
    errors = []
    for cid, q, expected in rows:
        try:
            actual = search(cid, q, f"q={q} against the test dataset")
        except Fail as e:
            errors.append(str(e))
            continue
        expected = {str(i) for i in expected}
        if set(actual) != expected:
            def ids(values):
                values = sorted(values, key=lambda i: (len(i), i))
                return ", ".join(values[:12]) + (", ..." if len(values) > 12 else "") or "none"
            errors.append(f"{cid}, q={q}: ids {ids(actual)}, expected {ids(expected)}")
    report(errors)


@ats(9, "features-text-search", "test-data", "Test text searching against the test dataset",
     ["/req/features-text-search/q-param", "/req/features-text-search/response",
      "/req/text-search/q-definition", "/req/text-search/q-parsing",
      "/req/text-search/q-response"])
def test_data():
    compare_with_dataset(TEST_DATA)


@ats(9, "features-text-search", "test-data-required-excluded-terms",
     "Test required and excluded search terms against the test dataset",
     ["/req/features-text-search/required-excluded-terms",
      "/req/required-excluded-terms/q-parsing", "/req/required-excluded-terms/response"])
def test_data_required_excluded_terms():
    require(core.declares(9, "required-excluded-terms"),
            "the conformance class \"Required and Excluded Terms\" is not declared")
    compare_with_dataset(TEST_DATA_OPERATORS)
