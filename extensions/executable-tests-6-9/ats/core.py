"""
Shared core of the executable tests for the Abstract Test Suites (Annex A) of
OGC API - Features - Parts 6 to 9: HTTP layer, test registry, conformance
declaration, test parameters, test dataset and helpers that the tests of more
than one part use. Only the Python 3 standard library is required.

The tests of a part are in a module `partN.py` next to this file. A module
declares the part in the variable PART and registers its tests with the
decorator `ats`, in the order of Annex A:

    from core import ats, check, step, rq, Skip

    PART = {
        "number": 8,
        "title": "OGC API - Features - Part 8: Sorting",
        "standard": "ogcapi-features-8",
        "version": "1.0",
        "classes": {                      # conformance classes, in Annex A order
            "sorting": "Sorting",
            "features-sorting": "Features",
        },
    }

    @ats(8, "sorting", "sortby-param", "Validate the definition of the parameter sortby",
         requirements=["/req/sorting/sortby-param"])
    def test_sortby_param():
        ...

A test passes if it returns, fails if it raises Fail (usually via check()),
and is skipped if a condition in its "Condition" row is not met (Skip).
"""

import json
import os
import re
from http.client import HTTPConnection, HTTPSConnection
from urllib.parse import urlsplit, quote, urljoin

GEOJSON = "application/geo+json"
JSONFG = "application/vnd.ogc.fg+json"
JSON = "application/json"
SCHEMA_JSON = "application/schema+json"
OPENAPI_JSON = "application/vnd.oai.openapi+json;version=3.0"
ACCEPT_FEATURES = "application/geo+json,application/json;q=0.8"
CRS84 = "http://www.opengis.net/def/crs/OGC/1.3/CRS84"
SPEC = "http://www.opengis.net/spec"

REL_SCHEMA = "http://www.opengis.net/def/rel/ogc/1.0/schema"
REL_QUERYABLES = "http://www.opengis.net/def/rel/ogc/1.0/queryables"
REL_SORTABLES = "http://www.opengis.net/def/rel/ogc/1.0/sortables"

CFG = None          # argparse namespace, set by run_ats.py
CONFORMS = []       # declared conformance class URIs
PARAMETERS = {}     # test parameters (--parameters)
NOTES = []          # informational findings
STEP = None         # description of what the next request tests (verbose output)
_CACHE = {}         # responses of GET requests that tests only read (collections, schemas, ...)


# ---------------------------------------------------------------- HTTP layer

class Response:
    def __init__(self, method, url, status, reason, headers, body):
        self.method = method
        self.url = url
        self.status = status
        self.reason = reason
        self.headers = headers  # list of (name, value)
        self.body = body

    def header(self, name):
        values = [v for k, v in self.headers if k.lower() == name.lower()]
        return ", ".join(values) if values else None

    def media_type(self):
        value = self.header("Content-Type") or ""
        return value.split(";")[0].strip().lower()

    def json(self):
        try:
            return json.loads(self.body)
        except ValueError as e:
            raise Fail(f"the response of {self.method} {self.url} is not valid JSON ({e}); "
                       f"the body starts with: {self.body[:200]!r}")

    def summary(self):
        body = re.sub(r"\s+", " ", self.body[:500].decode("utf-8", "replace")).strip()
        return f"[{self.status} {self.reason}] {body[:250]}"


def rq(method, url, body=None, ctype=None, headers=None, accept=None):
    """Sends a request without implicit headers and returns the Response."""
    parts = urlsplit(url)
    conn_cls = HTTPSConnection if parts.scheme == "https" else HTTPConnection
    conn = conn_cls(parts.hostname, parts.port, timeout=CFG.timeout)
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    hdrs = {}
    if accept:
        hdrs["Accept"] = accept
    if ctype:
        hdrs["Content-Type"] = ctype
    if headers:
        hdrs.update(headers)
    if isinstance(body, (dict, list)):
        body = json.dumps(body).encode("utf-8")
    try:
        conn.request(method, path, body=body, headers=hdrs)
        r = conn.getresponse()
        resp = Response(method, url, r.status, r.reason, r.getheaders(), r.read())
    finally:
        conn.close()
    if CFG.verbose:
        global STEP
        if STEP:
            print(f"      · {STEP}")
            STEP = None
        print(f"      > {method} {url} -> {resp.status}")
    return resp


def get(url, accept=JSON):
    return rq("GET", url, accept=accept)


def get_json(url, accept=JSON, what=None, cache=False):
    """GET that requires status 200 and a JSON body; returns the parsed body."""
    if cache and (url, accept) in _CACHE:
        return _CACHE[(url, accept)]
    step_default(f"retrieve {what}" if what else None)
    r = get(url, accept)
    check(r.status == 200, f"GET {url} returned {r.status}, expected 200", r)
    doc = r.json()
    if cache:
        _CACHE[(url, accept)] = doc
    return doc


def url_with(url, params=None, **kwargs):
    """Sets query parameters of a URL, from the dict params (names as is)
    and from keyword arguments ('_' in a name stands for '-', zoom_level=12).
    A value None removes the parameter, "" gives an empty value. Values are
    percent-encoded, except ',' (the separator of list values)."""
    parts = urlsplit(url)
    query = [(k, v) for k, v in (p.split("=", 1) if "=" in p else (p, "")
                                 for p in parts.query.split("&") if p)]
    merged = dict(params or {})
    merged.update({k.replace("_", "-"): v for k, v in kwargs.items()})
    for name, value in merged.items():
        query = [(k, v) for k, v in query if k != name]
        if value is not None:
            query.append((name, quote(str(value), safe=",")))
    return parts._replace(query="&".join(f"{k}={v}" for k, v in query)).geturl()


# ------------------------------------------------------------ test framework

class Skip(Exception):
    """A condition of the test is not met."""


class Fail(Exception):
    """An assertion of the test is not met."""


PARTS = {}   # number -> PART declaration of a module
TESTS = []   # (part, class, name, function, purpose, requirements), in registration order


def ats(part, cls, name, purpose="", requirements=()):
    """Registers an abstract test /conf/<cls>/<name> of Part <part>."""
    def deco(fn):
        TESTS.append((part, cls, name, fn, purpose, list(requirements)))
        return fn
    return deco


def step(msg):
    """Describes what the next request tests (shown with --verbose)."""
    global STEP
    STEP = msg


def step_default(msg):
    """Describes the next request, unless the test already described it."""
    global STEP
    if STEP is None and msg:
        STEP = msg


def check(cond, msg, resp=None):
    if not cond:
        raise Fail(msg + (f" — {resp.summary()}" if resp is not None else ""))


def check_status(resp, expected, what=None):
    expected = (expected,) if isinstance(expected, int) else tuple(expected)
    check(resp.status in expected,
          f"{what or resp.method + ' ' + resp.url}: status {resp.status}, expected "
          f"{' or '.join(map(str, expected))}", resp)


def note(msg):
    NOTES.append(msg)
    print(f"      NOTE: {msg}")


# ------------------------------------------------- conformance and parameters

def conformance_uri(part, cls, version=None):
    p = PARTS[part]
    return f"{SPEC}/{p['standard']}/{version or p['version']}/conf/{cls}"


def declares(part, cls):
    """Whether the API declares the conformance class <cls> of Part <part>
    (or --assume treats it as declared). With --accept-version, the URI with
    that version (of a draft) counts as well."""
    if cls in CFG.assume or f"/conf/{cls}" in CFG.assume:
        return True
    versions = [None] + list(CFG.accept_version)
    return any(conformance_uri(part, cls, v) in CONFORMS for v in versions)


def declares_uri(uri):
    """Whether the API declares a conformance class of another standard."""
    return uri in CONFORMS


def require(cond, reason):
    """Skips the test if a condition is not met."""
    if not cond:
        raise Skip(reason)


def require_test_data():
    """Skips a "test-data" test unless the API publishes the test dataset."""
    require(CFG.test_data, "the API does not publish the test dataset (run with --test-data)")


def param(key, collection=None, default=None):
    """A test parameter: the value for the collection, if given there,
    otherwise the API-wide value, otherwise the default."""
    if collection is not None:
        value = PARAMETERS.get("collections", {}).get(collection, {}).get(key)
        if value is not None:
            return value
    value = PARAMETERS.get(key)
    return default if value is None else value


def load_parameters(path):
    global PARAMETERS
    if path:
        with open(path, encoding="utf-8") as f:
            PARAMETERS = json.load(f)


# ------------------------------------------------------------ test dataset

_DATASET = {}


def dataset(collection):
    """The features of a collection in the test dataset (--data-dir), keyed
    by the feature id as a string; None if the dataset has no such file."""
    if collection not in _DATASET:
        path = os.path.join(CFG.data_dir, collection + ".geojson")
        if not os.path.exists(path):
            _DATASET[collection] = None
        else:
            with open(path, encoding="utf-8") as f:
                features = json.load(f)["features"]
            _DATASET[collection] = {str(f["id"]): f for f in features}
    return _DATASET[collection]


# ------------------------------------------------------- resources of the API

def landing_page():
    return get_json(CFG.landing_page, what="the landing page", cache=True)


def link(doc, rel, media_type=None):
    """The href of the first link with the relation type (and media type), or None."""
    for lnk in doc.get("links", []):
        if lnk.get("rel") == rel and (media_type is None or lnk.get("type") in (None, media_type)):
            return lnk.get("href")
    return None


def collections():
    """The collection descriptions of the API (all pages)."""
    url = f"{CFG.landing_page}/collections"
    result = []
    seen = set()
    while url and url not in seen:
        seen.add(url)
        doc = get_json(url, what="the collections", cache=True)
        result.extend(doc.get("collections", []))
        url = link(doc, "next")
    return result


def is_feature_collection(coll):
    return coll.get("itemType", "feature") in ("feature", "record")


def feature_collections():
    """The feature collections under test: all collections with the item
    type "feature" (the default) or "record", restricted to --collection if given."""
    result = [c for c in collections() if is_feature_collection(c)]
    if CFG.collection:
        known = {c["id"] for c in result}
        missing = [c for c in CFG.collection if c not in known]
        if missing:
            raise Fail(f"--collection {', '.join(missing)}: not a feature collection of the API")
        result = [c for c in result if c["id"] in CFG.collection]
    return result


def collection(coll_id):
    return get_json(f"{CFG.landing_page}/collections/{quote(coll_id, safe='')}",
                    what=f"the collection {coll_id}", cache=True)


def items_url(coll_id, params=None, **kwargs):
    return url_with(f"{CFG.landing_page}/collections/{quote(coll_id, safe='')}/items",
                    params, **kwargs)


def feature_url(coll_id, fid, params=None, **kwargs):
    return url_with(f"{CFG.landing_page}/collections/{quote(coll_id, safe='')}/items/"
                    f"{quote(str(fid), safe='')}", params, **kwargs)


def features_pages(url, accept=ACCEPT_FEATURES, max_pages=None):
    """Follows the "next" links from url; returns the list of feature
    collection documents (one per page)."""
    max_pages = max_pages or CFG.max_pages
    pages = []
    seen = set()
    while url and url not in seen:
        check(len(pages) < max_pages,
              f"more than {max_pages} pages from {url} (raise the limit with --max-pages)")
        seen.add(url)
        r = get(url, accept)
        check_status(r, 200)
        doc = r.json()
        check(isinstance(doc.get("features"), list), f"GET {url}: no member \"features\"", r)
        pages.append(doc)
        url = link(doc, "next")
    return pages


def all_features(url, accept=ACCEPT_FEATURES, max_pages=None):
    return [f for page in features_pages(url, accept, max_pages) for f in page["features"]]


def by_id(features):
    """Features keyed by their id as a string; fails on a missing or
    duplicate id."""
    result = {}
    for f in features:
        fid = f.get("id")
        check(fid is not None, "a feature in the response has no id")
        check(str(fid) not in result, f"the id {fid} occurs more than once in the response")
        result[str(fid)] = f
    return result


def collection_schema(coll_id, rel, path):
    """A schema of the collection (Part 5): the link with the relation type
    rel in the collection description, otherwise the path below the
    collection. Returns None if there is no such resource."""
    href = link(collection(coll_id), rel)
    url = href or f"{CFG.landing_page}/collections/{quote(coll_id, safe='')}/{path}"
    key = (url, SCHEMA_JSON)
    if key not in _CACHE:
        step_default(f"retrieve the {path} of the collection {coll_id}")
        r = get(url, f"{SCHEMA_JSON},{JSON};q=0.9")
        _CACHE[key] = r.json() if r.status == 200 else None
    return _CACHE[key]


def returnables(coll_id):
    return collection_schema(coll_id, REL_SCHEMA, "schema")


def queryables(coll_id):
    return collection_schema(coll_id, REL_QUERYABLES, "queryables")


def sortables(coll_id):
    return collection_schema(coll_id, REL_SORTABLES, "sortables")


def property_with_role(schema, role):
    """The name of the property with the role (x-ogc-role) in a Part 5
    schema, or None."""
    for name, prop in (schema or {}).get("properties", {}).items():
        if isinstance(prop, dict) and prop.get("x-ogc-role") == role:
            return name
    return None


# ------------------------------------------------------------ API definition

def api_definition():
    """The OpenAPI 3.0 definition of the API in JSON, from the link with the
    relation type service-desc; None if there is none."""
    key = ("service-desc", OPENAPI_JSON)
    if key not in _CACHE:
        href = link(landing_page(), "service-desc", OPENAPI_JSON) or link(landing_page(),
                                                                           "service-desc")
        doc = None
        if href:
            step_default("retrieve the API definition")
            r = get(urljoin(CFG.landing_page + "/", href), f"{OPENAPI_JSON},{JSON};q=0.9")
            if r.status == 200:
                try:
                    doc = json.loads(r.body)
                except ValueError:
                    doc = None
        _CACHE[key] = doc
    return _CACHE[key]


def is_openapi30(doc):
    return isinstance(doc, dict) and str(doc.get("openapi", "")).startswith("3.0")


def resolve(doc, obj):
    """Resolves a local $ref ("#/components/...") in the API definition."""
    seen = set()
    while isinstance(obj, dict) and "$ref" in obj:
        ref = obj["$ref"]
        check(ref.startswith("#/"), f"only local references are supported: {ref}")
        check(ref not in seen, f"circular reference: {ref}")
        seen.add(ref)
        obj = doc
        for token in ref[2:].split("/"):
            obj = obj[token.replace("~1", "/").replace("~0", "~")]
    return obj


def path_matches(template, path):
    """Whether an OpenAPI path template (/collections/{collectionId}/items)
    matches a path (/collections/countries/items)."""
    regex = "^" + re.sub(r"\\\{[^/]+?\\\}", "[^/]+", re.escape(template)) + "$"
    return re.match(regex, path) is not None


def operation(doc, path, method="get"):
    """The operation object for a concrete path, or None."""
    for template, item in doc.get("paths", {}).items():
        if path_matches(template, path):
            item = resolve(doc, item)
            if method in item:
                return item, resolve(doc, item[method])
    return None


def parameter(doc, path, name, method="get", location="query"):
    """The parameter object (resolved) of the operation for a concrete path,
    or None."""
    op = operation(doc, path, method)
    if op is None:
        return None
    item, op_obj = op
    for p in list(op_obj.get("parameters", [])) + list(item.get("parameters", [])):
        p = resolve(doc, p)
        if p.get("name") == name and p.get("in") == location:
            if isinstance(p.get("schema"), dict):
                p = dict(p, schema=resolve(doc, p["schema"]))
            return p
    return None


def api_path(url):
    """The path of a URL of the API relative to the server URL of the API
    definition, e.g. /collections/countries/items."""
    path = urlsplit(url).path
    base = urlsplit(CFG.landing_page).path.rstrip("/")
    return path[len(base):] if base and path.startswith(base) else path
