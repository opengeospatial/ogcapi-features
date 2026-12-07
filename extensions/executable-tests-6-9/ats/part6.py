"""
Executable tests for the Abstract Test Suite (Annex A) of OGC API - Features -
Part 6: Property Selection.

The tests of the Conformance Class "Property Selection" are generic; they are
executed with the input of the Conformance Class "Property Selection
(Features)", that is, on the Features resource and on a Feature resource of
each feature collection, with GeoJSON. The test
/conf/properties-features/request reports the result of the generic tests (and
executes those that have not been executed, for example with --only).

The tests compare responses with a reference response, the response to the
same request with "exclude-properties=" (no property is excluded); features
are matched by their id. "Properties" are the properties of the feature (as
in Part 6 and Part 5), not the GeoJSON member "properties": the members of
"properties" and, if its name is known, the primary geometry (if the
"geometry" member is not null); a property with the value null is treated as
not present. The feature id ("id" member) is a required property
(/req/properties-features/feature-id) and not compared.

Test parameters (see README), per collection or for all collections:

    geometry-property   the name of the property of the primary geometry
                        (default: the property with the role
                        "primary-geometry" in the schema of the collection)
    id-property         the name of the property of the feature id
                        (default: the property with the role "id" in the
                        schema of the collection)
"""

import json
import xml.etree.ElementTree as ET

import core
from core import ats, check, step, require, Skip, Fail, GEOJSON, JSON

PART = {
    "number": 6,
    "title": "OGC API - Features - Part 6: Property Selection",
    "standard": "ogcapi-features-6",
    "version": "1.0",
    "classes": {
        "properties": "Property Selection",
        "properties-features": "Property Selection (Features)",
    },
}

UNSUCCESSFUL = (400,)   # acceptable status codes for an invalid request (Features)
UNKNOWN = "unknown-property"
GML = "application/gml+xml;version=3.2"
GML_CLASSES = ["http://www.opengis.net/spec/ogcapi-features-1/1.0/conf/gmlsf0",
               "http://www.opengis.net/spec/ogcapi-features-1/1.0/conf/gmlsf2"]
SF_NS = "http://www.opengis.net/ogcapi-features-1/1.0/sf"
GML_NS = "http://www.opengis.net/gml/3.2"

# state shared by the tests
RESOURCES = []  # dicts: label, cid, url, collection (bool), geometry, id (property names or None)
PASSED = set()  # names of the tests that passed
GENERIC_RESULTS = {}  # name of a generic test -> "PASS", "FAIL: ...", "SKIP: ..."
GENERIC_TESTS = []    # (name, function) of the generic tests, in Annex A order
_FETCHED = {}         # url -> response document (GET with GeoJSON)


# ------------------------------------------------------------------ helpers

def generic_test(name, purpose, requirements=()):
    """Registers a test of the Conformance Class "Property Selection" and
    records its result for /conf/properties-features/request."""
    def deco(fn):
        def run():
            try:
                fn()
            except Skip as e:
                GENERIC_RESULTS[name] = f"SKIP: {e}"
                raise
            except Fail as e:
                GENERIC_RESULTS[name] = f"FAIL: {e}"
                raise
            except Exception as e:
                GENERIC_RESULTS[name] = f"ERROR: {type(e).__name__}: {e}"
                raise
            GENERIC_RESULTS[name] = "PASS"
            PASSED.add(name)
        GENERIC_TESTS.append((name, run))
        return ats(6, "properties", name, purpose, requirements)(run)
    return deco


def given(test):
    require(test in PASSED, f"test \"{test}\" was not successful")


def collect(errors, fn, *args, **kwargs):
    """Calls fn and adds the message of a Fail to errors."""
    try:
        return fn(*args, **kwargs)
    except Fail as e:
        errors.append(str(e))
        return None


def report(errors):
    check(not errors, "; ".join(errors))


def resolve_schema(schema, node):
    """Resolves local references ("#/$defs/...") in a JSON Schema."""
    seen = set()
    while isinstance(node, dict) and isinstance(node.get("$ref"), str) and node["$ref"].startswith("#/"):
        ref = node["$ref"]
        if ref in seen:
            break
        seen.add(ref)
        target = schema
        for token in ref[2:].split("/"):
            target = target.get(token.replace("~1", "/").replace("~0", "~"), {}) \
                if isinstance(target, dict) else {}
        node = dict(target, **{k: v for k, v in node.items() if k != "$ref"})
    return node


def resources():
    """The resources that support the query parameters: the Features resource
    and the Feature resource of the first feature of each feature collection
    (the input of the Conformance Class "Property Selection (Features)"),
    with the names of the properties behind the GeoJSON members "geometry"
    and "id"."""
    if not RESOURCES:
        for coll in core.feature_collections():
            cid = coll["id"]
            schema = core.returnables(cid)
            geometry = core.param("geometry-property", cid) or core.property_with_role(schema, "primary-geometry")
            ident = core.param("id-property", cid) or core.property_with_role(schema, "id")
            common = {"cid": cid, "geometry": geometry, "id": ident}
            url = core.items_url(cid)
            RESOURCES.append(dict(common, label=f"{cid}/items", url=url, collection=True))
            step(f"{cid}: retrieve the first feature")
            doc = fetch(core.items_url(cid, limit=1))
            if doc["features"] and doc["features"][0].get("id") is not None:
                fid = doc["features"][0]["id"]
                RESOURCES.append(dict(common, label=f"{cid}/items/{fid}",
                                      url=core.feature_url(cid, fid), collection=False))
    return RESOURCES


def fetch(url):
    """GET with GeoJSON; asserts a successful execution and returns the
    response document (cached)."""
    if url not in _FETCHED:
        r = core.get(url, GEOJSON)
        check(r.status == 200, f"GET {url}: status {r.status}, expected 200", r)
        check(r.media_type() == GEOJSON,
              f"GET {url}: Content-Type {r.header('Content-Type')}, expected {GEOJSON}", r)
        doc = r.json()
        check(isinstance(doc, dict) and doc.get("type") in ("FeatureCollection", "Feature"),
              f"GET {url}: not a GeoJSON feature or feature collection", r)
        _FETCHED[url] = doc
    return _FETCHED[url]


def request(res, **params):
    """GET on the resource with the query parameters (names with "_" for "-")."""
    params = {k.replace("_", "-"): v for k, v in params.items()}
    text = "&".join(f"{k}={v}" for k, v in params.items()) or "no query parameters"
    step(f"{res['label']}: {text}")
    return fetch(core.url_with(res["url"], params))


def reference(res):
    return request(res, exclude_properties="")


def objects(doc):
    return doc.get("features", []) if doc.get("type") == "FeatureCollection" else [doc]


def without_nulls(value):
    """The value without members whose value is null (a property with the
    value null is treated as not present)."""
    if isinstance(value, dict):
        return {k: without_nulls(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [without_nulls(v) for v in value]
    return value


def props(res, feature):
    """The properties of a GeoJSON feature: the members of "properties" and,
    if its name is known, the primary geometry, if it is not null."""
    p = feature.get("properties")
    p = dict(p) if isinstance(p, dict) else {}
    if res["geometry"] and feature.get("geometry") is not None:
        p[res["geometry"]] = feature["geometry"]
    return without_nulls(p)


def paths(value):
    """The names and paths of a parameter value as lists of names."""
    return [item.split(".") for item in value.split(",") if item != ""]


def select(value, selected):
    """The value restricted to the selected names and paths."""
    if isinstance(value, list):
        return [select(v, selected) for v in value]
    if not isinstance(value, dict):
        return value
    groups = {}
    for p in selected:
        groups.setdefault(p[0], []).append(p[1:])
    out = {}
    for name, rests in groups.items():
        if name in value:
            out[name] = value[name] if any(not r for r in rests) else select(value[name], rests)
    return out


def omit(value, excluded):
    """The value without the excluded names and paths."""
    if isinstance(value, list):
        return [omit(v, excluded) for v in value]
    if not isinstance(value, dict):
        return value
    groups = {}
    for p in excluded:
        groups.setdefault(p[0], []).append(p[1:])
    out = {}
    for name, v in value.items():
        rests = groups.get(name)
        if rests is None:
            out[name] = v
        elif not any(not r for r in rests):
            out[name] = omit(v, rests)
    return out


def describe(actual, expected):
    missing = sorted(set(expected) - set(actual))
    extra = sorted(set(actual) - set(expected))
    different = sorted(k for k in set(actual) & set(expected) if actual[k] != expected[k])
    parts = []
    if missing:
        parts.append(f"missing {', '.join(missing)}")
    if extra:
        parts.append(f"unexpected {', '.join(extra)}")
    if different:
        parts.append(f"different values of {', '.join(different)}")
    return "; ".join(parts)


def compare(errors, res, doc, ref_doc, expect, what):
    """Asserts that the properties of each feature of doc are expect(the
    properties of the feature with the same id in ref_doc)."""
    ref = {str(f["id"]): f for f in objects(ref_doc) if f.get("id") is not None}
    n = 0
    for f in objects(doc):
        if f.get("id") is None or str(f["id"]) not in ref:
            continue
        n += 1
        actual, expected = props(res, f), expect(props(res, ref[str(f["id"])]))
        if actual != expected:
            errors.append(f"{what}, feature {f['id']}: {describe(actual, expected)}")
    if n == 0:
        errors.append(f"{what}: no feature of the response is in the reference response")


def names(res):
    """The names of the properties of the first feature of the reference
    response that has properties, without the id property."""
    for f in objects(reference(res)):
        found = [n for n in props(res, f) if n != res["id"]]
        if found:
            return found
    return []


def unknown_name(res, existing=()):
    schema = core.returnables(res["cid"]) or {}
    known = set(schema.get("properties", {})) | set(existing)
    name, i = UNKNOWN, 1
    while name in known:
        i += 1
        name = f"{UNKNOWN}-{i}"
    return name


def status_of(res, **params):
    params = {k.replace("_", "-"): v for k, v in params.items()}
    url = core.url_with(res["url"], params)
    return core.get(url, GEOJSON).status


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
    uris = [core.conformance_uri(6, cls)] + [core.conformance_uri(6, cls, v)
                                              for v in core.CFG.accept_version]
    check(any(u in conforms for u in uris), f"$.conformsTo does not include {uris[0]}")


# ------------------------------------------ Conformance Class "Property Selection"

@generic_test("get-conformance", "Check that the API declares support for the conformance class")
def generic_get_conformance():
    conformance_test("properties")


@generic_test("api-definition",
              "Check that the query parameters properties and exclude-properties are defined in the "
              "API definition",
              ["/req/properties/parameter", "/req/properties/exclude-parameter",
               "/req/properties/exclusive-parameters"])
def api_definition():
    doc = core.api_definition()
    require(core.is_openapi30(doc), "the API definition is not available in OpenAPI 3.0")
    res = resources()
    require(res, "the API has no feature collections")
    issues = {}  # finding -> paths

    def issue(path, msg):
        issues.setdefault(msg, []).append(path)

    for r in res:
        path = core.api_path(r["url"])
        defaults = 0
        for name in ("properties", "exclude-properties"):
            p = core.parameter(doc, path, name)
            if p is None:
                issue(path, f"no query parameter {name} in the API definition")
                continue
            s = p.get("schema") or {}
            items = core.resolve(doc, s.get("items") or {})
            if p.get("required", False) is not False:
                issue(path, f"{name}: required is {p.get('required')!r}, expected false")
            if p.get("style", "form") != "form" or p.get("explode") is not False:
                issue(path, f"{name}: style {p.get('style')!r} and explode "
                      f"{p.get('explode')!r}, expected form and false")
            if s.get("type") != "array" or items.get("type") != "string":
                issue(path, f"{name}: the schema is not an array of strings")
            if s.get("minItems", 0) > 0:
                issue(path, f"{name}: minItems is {s['minItems']}, but an empty value "
                      f"is an empty list")
            if "default" in s:
                defaults += 1
        if defaults > 1:
            issue(path, "both query parameters have a default value")
    report([f"GET {ps[0]}" + (f" and {len(ps) - 1} other paths" if len(ps) > 1 else "") + f": {msg}"
            for msg, ps in issues.items()])


@generic_test("default", "Check the response without the query parameters",
              ["/req/properties/response", "/req/properties/exclude-parameter"])
def default():
    res = resources()
    require(res, "the API has no feature collections")
    doc = core.api_definition()
    errors = []
    for r in res:
        expected = collect(errors, reference, r)
        what = f"{r['label']}, without properties and exclude-properties"
        if core.is_openapi30(doc):
            path = core.api_path(r["url"])
            for name in ("properties", "exclude-properties"):
                p = core.parameter(doc, path, name) or {}
                dflt = (p.get("schema") or {}).get("default")
                if isinstance(dflt, list):
                    step(f"{r['label']}: the default value of {name}")
                    expected = collect(errors, fetch, core.url_with(r["url"], {name: ",".join(dflt)}))
                    what += f" (default {name}={','.join(dflt)})"
                    break
        actual = collect(errors, request, r)
        if actual is not None and expected is not None:
            compare(errors, r, actual, expected, lambda p: p, what)
    report(errors)


@generic_test("properties", "Check that only the selected properties are returned",
              ["/req/properties/parameter", "/req/properties/response"])
def properties():
    res = resources()
    require(res, "the API has no feature collections")
    errors = []
    tested = 0
    for r in res:
        ref = collect(errors, reference, r)
        found = names(r) if ref is not None else []
        if not found:
            continue
        tested += 1
        for value in dict.fromkeys([found[0], f"{found[0]},{found[-1]}"]):
            doc = collect(errors, request, r, properties=value)
            if doc is not None:
                compare(errors, r, doc, ref, lambda p, v=value: select(p, paths(v)),
                        f"{r['label']}, properties={value}")
    require(tested or errors, "no feature has properties")
    report(errors)


@generic_test("properties-empty", "Check that an empty value of properties selects no property",
              ["/req/properties/parameter", "/req/properties/response"])
def properties_empty():
    res = resources()
    require(res, "the API has no feature collections")
    errors = []
    for r in res:
        ref = collect(errors, reference, r)
        doc = collect(errors, request, r, properties="")
        if ref is not None and doc is not None:
            compare(errors, r, doc, ref, lambda p: {}, f"{r['label']}, properties=")
    report(errors)


@generic_test("exclude", "Check that the excluded properties are not returned and all others are",
              ["/req/properties/exclude-parameter", "/req/properties/exclude-response"])
def exclude():
    res = resources()
    require(res, "the API has no feature collections")
    errors = []
    for r in res:
        ref = collect(errors, reference, r)
        if ref is None:
            continue
        found = names(r)
        if found:
            for value in dict.fromkeys([found[0], f"{found[0]},{found[-1]}"]):
                doc = collect(errors, request, r, exclude_properties=value)
                if doc is not None:
                    compare(errors, r, doc, ref, lambda p, v=value: omit(p, paths(v)),
                            f"{r['label']}, exclude-properties={value}")
    report(errors)


@generic_test("exclusive", "Check that a request with both query parameters is rejected",
              ["/req/properties/exclusive-parameters"])
def exclusive():
    res = resources()
    require(res, "the API has no feature collections")
    errors = []
    for r in res:
        found = names(r)
        if not found:
            continue
        step(f"{r['label']}: properties and exclude-properties together")
        status = status_of(r, properties=found[0], exclude_properties=found[-1])
        if status not in UNSUCCESSFUL:
            errors.append(f"{r['label']}: properties={found[0]}&exclude-properties={found[-1]}: "
                          f"status {status}, expected {' or '.join(map(str, UNSUCCESSFUL))}")
    report(errors)


@generic_test("unknown", "Check that an unknown property name is rejected",
              ["/req/properties/unknown-properties"])
def unknown():
    res = resources()
    require(res, "the API has no feature collections")
    errors = []
    for r in res:
        name = unknown_name(r, names(r))
        for param in ("properties", "exclude-properties"):
            step(f"{r['label']}: {param}={name} is not a returnable")
            status = status_of(r, **{param.replace("-", "_"): name})
            if status not in UNSUCCESSFUL:
                errors.append(f"{r['label']}: {param}={name}: status {status}, expected "
                              f"{' or '.join(map(str, UNSUCCESSFUL))}")
    report(errors)


def object_properties(r):
    """The object-valued properties of a resource as (name, kind, member):
    kind is "object" or "array" (an array of objects), member the name of a
    property inside the objects. From the schema of the returnables, if
    available, otherwise from the reference response."""
    result = {}
    schema = core.returnables(r["cid"])
    if schema:
        for name, p in schema.get("properties", {}).items():
            p = resolve_schema(schema, p)
            if name == r["geometry"] or not isinstance(p, dict):
                continue
            if p.get("type") == "object" and p.get("properties"):
                result.setdefault("object", (name, "object", next(iter(p["properties"]))))
            elif p.get("type") == "array":
                items = resolve_schema(schema, p.get("items") or {})
                if items.get("type") == "object" and items.get("properties"):
                    result.setdefault("array", (name, "array", next(iter(items["properties"]))))
    if not result:
        for f in objects(reference(r)):
            for name, v in props(r, f).items():
                if name == r["geometry"]:
                    continue
                if isinstance(v, dict) and v:
                    result.setdefault("object", (name, "object", next(iter(v))))
                elif isinstance(v, list) and v and all(isinstance(x, dict) and x for x in v):
                    result.setdefault("array", (name, "array", next(iter(v[0]))))
    return list(result.values())


@generic_test("nested", "Check the selection of object-valued properties and of properties inside them",
              ["/req/properties/response", "/req/properties/exclude-response",
               "/req/properties/unknown-properties"])
def nested():
    res = resources()
    require(res, "the API has no feature collections")
    errors = []
    tested = 0
    for r in res:
        ref = collect(errors, reference, r)
        if ref is None:
            continue
        for name, kind, member in object_properties(r):
            tested += 1
            path = f"{name}.{member}"
            for param, value, expect in [
                    ("properties", name, lambda p, v=name: select(p, paths(v))),
                    ("properties", path, lambda p, v=path: select(p, paths(v))),
                    ("exclude-properties", path, lambda p, v=path: omit(p, paths(v))),
                    ("exclude-properties", name, lambda p, v=name: omit(p, paths(v)))]:
                doc = collect(errors, request, r, **{param.replace("-", "_"): value})
                if doc is not None:
                    compare(errors, r, doc, ref, expect, f"{r['label']}, {param}={value} ({kind})")
            bad = f"{name}.{UNKNOWN}"
            step(f"{r['label']}: properties={bad} is not a property inside {name}")
            status = status_of(r, properties=bad)
            if status not in UNSUCCESSFUL:
                errors.append(f"{r['label']}: properties={bad}: status {status}, expected "
                              f"{' or '.join(map(str, UNSUCCESSFUL))}")
    require(tested or errors, "no resource has an object-valued property")
    report(errors)


# ---------------------------------- Conformance Class "Property Selection (Features)"

@ats(6, "properties-features", "get-conformance",
     "Check that the API declares support for the conformance class")
def features_get_conformance():
    conformance_test("properties-features")
    PASSED.add("features/get-conformance")


@ats(6, "properties-features", "get-collections",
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


@ats(6, "properties-features", "request",
     "Check that the API supports the query parameters properties and exclude-properties on the "
     "Features and Feature resources", ["/req/properties-features/request"])
def features_request():
    given("features/get-collections")
    for name, fn in GENERIC_TESTS:
        if name not in GENERIC_RESULTS:
            try:
                fn()
            except (Skip, Fail):
                pass
            except Exception:  # noqa: BLE001 - recorded in GENERIC_RESULTS
                pass
    failed = [f"/conf/properties/{n}: {GENERIC_RESULTS[n]}" for n, _ in GENERIC_TESTS
              if not GENERIC_RESULTS[n].startswith(("PASS", "SKIP"))]
    check(not failed, "the tests of the Conformance Class \"Property Selection\" failed: "
          + "; ".join(failed))


@ats(6, "properties-features", "feature-id",
     "Check that each feature in a GeoJSON response includes the feature identifier",
     ["/req/properties-features/feature-id"])
def feature_id():
    given("features/get-collections")
    errors = []
    for r in resources():
        found = [n for n in names(r) if n != r["id"]]
        requests = []
        if found:
            requests.append({"properties": found[0]})
        if r["id"]:
            requests.append({"exclude-properties": r["id"]})
        for params in requests:
            text = "&".join(f"{k}={v}" for k, v in params.items())
            doc = collect(errors, request, r, **{k.replace("-", "_"): v for k, v in params.items()})
            for f in objects(doc or {}):
                if f.get("id") is None:
                    errors.append(f"{r['label']}, {text}: a feature has no \"id\" member")
                    break
    report(errors)


@ats(6, "properties-features", "feature-id-gml",
     "Check that each feature in a GML response includes the feature identifier",
     ["/req/properties-features/feature-id"])
def feature_id_gml():
    given("features/get-collections")
    require(any(core.declares_uri(u) for u in GML_CLASSES),
            "the API does not declare a GML conformance class of Part 1")
    errors = []
    for r in resources():
        found = [n for n in names(r) if n != r["id"]]
        if not found:
            continue
        url = core.url_with(r["url"], {"properties": found[0]})
        step(f"{r['label']}: properties={found[0]} in GML")
        resp = core.get(url, GML)
        if resp.status != 200:
            errors.append(f"GET {url} (GML): status {resp.status}, expected 200")
            continue
        try:
            root = ET.fromstring(resp.body)
        except ET.ParseError as e:
            errors.append(f"GET {url} (GML): not XML: {e}")
            continue
        if root.tag == f"{{{SF_NS}}}FeatureCollection":
            features = [m[0] for m in root.iter(f"{{{SF_NS}}}featureMember") if len(m)]
        else:
            features = [root]
        for f in features:
            if not f.get(f"{{{GML_NS}}}id"):
                errors.append(f"{r['label']}, properties={found[0]} (GML): the feature element "
                              f"{f.tag} has no gml:id attribute")
                break
    report(errors)


@ats(6, "properties-features", "geometry",
     "Check that the primary geometry is selected and excluded like any other property",
     ["/req/properties-features/request", "/req/properties/response",
      "/req/properties/exclude-response"])
def geometry():
    given("features/get-collections")
    res = [r for r in resources() if r["geometry"]]
    require(res, "the name of the primary geometry is not known for any collection")
    errors = []
    for r in res:
        ref = collect(errors, reference, r)
        if ref is None:
            continue
        geometries = {str(f.get("id")): f.get("geometry") for f in objects(ref)}
        other = [n for n in names(r) if n not in (r["geometry"], r["id"])]
        checks = [("properties", r["geometry"], True), ("exclude-properties", r["geometry"], False)]
        if other:
            checks.append(("properties", other[0], False))
        for param, value, included in checks:
            doc = collect(errors, request, r, **{param.replace("-", "_"): value})
            for f in objects(doc or {}):
                expected = geometries.get(str(f.get("id"))) if included else None
                if str(f.get("id")) in geometries and f.get("geometry") != expected:
                    errors.append(f"{r['label']}, {param}={value}, feature {f.get('id')}: the geometry "
                                  f"is {'not the geometry of the reference response' if included else 'not null'}")
                    break
    report(errors)


# Test dataset: (collection, path, query parameters, expected properties as a
# function of the properties in the test dataset, geometry expected).
TEST_DATA = [
    ("ne_110m_admin_0_countries", "items/57", "properties=NAME", ("select", "NAME"), False),
    ("ne_110m_admin_0_countries", "items/57", "properties=names", ("select", "names"), False),
    ("ne_110m_admin_0_countries", "items/57", "properties=names.en,NAME", ("select", "names.en,NAME"), False),
    ("ne_110m_admin_0_countries", "items/57", "properties=sources.year", ("select", "sources.year"), False),
    ("ne_110m_admin_0_countries", "items/57", "properties=geom", ("select", ""), True),
    ("ne_110m_admin_0_countries", "items/57", "properties=", ("select", ""), False),
    ("ne_110m_admin_0_countries", "items/57", "exclude-properties=names.de,sources,geom",
     ("omit", "names.de,sources"), False),
    ("ne_110m_admin_0_countries", "items/57", "exclude-properties=", ("omit", ""), True),
    ("ne_110m_admin_0_countries", "items", "properties=POP_EST&limit=3", ("select", "POP_EST"), False),
    ("ne_110m_rivers_lake_centerlines", "items", "exclude-properties=name_de,name_el&limit=3",
     ("omit", "name_de,name_el"), True),
]


@ats(6, "properties-features", "test-data", "Test property selection against the test dataset",
     ["/req/properties-features/request", "/req/properties-features/feature-id",
      "/req/properties/parameter", "/req/properties/response", "/req/properties/exclude-parameter",
      "/req/properties/exclude-response"])
def test_data():
    core.require_test_data()
    given("features/get-collections")
    errors = []
    for cid, path, query, (how, value), with_geometry in TEST_DATA:
        data = core.dataset(cid)
        if data is None:
            errors.append(f"{cid}: not in the test dataset directory")
            continue
        url = f"{core.CFG.landing_page}/collections/{cid}/{path}?{query}"
        step(f"{cid}/{path}?{query}")
        doc = collect(errors, fetch, url)
        if doc is None:
            continue
        for f in objects(doc):
            what = f"{cid}/{path}?{query}, feature {f.get('id')}"
            if f.get("id") is None or str(f["id"]) not in data:
                errors.append(f"{what}: no feature with this id in the test dataset")
                continue
            source = without_nulls(data[str(f["id"])].get("properties") or {})
            expected = select(source, paths(value)) if how == "select" else omit(source, paths(value))
            actual = without_nulls(f.get("properties") if isinstance(f.get("properties"), dict) else {})
            if actual != expected:
                errors.append(f"{what}: {describe(actual, expected)}")
            if (f.get("geometry") is not None) != with_geometry:
                errors.append(f"{what}: the geometry is {'null' if with_geometry else 'not null'}")
    report(errors)
