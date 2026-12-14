"""
Executable tests for the Abstract Test Suite (Annex A) of OGC API - Features -
Part 7: Geometry Simplification.

The tests of the Conformance Class "Geometry Simplification" are generic; they
are executed with the input of the Conformance Class "Geometry Simplification
(Features)", that is, on the Features resource and on a Feature resource of
each feature collection, with GeoJSON. The test /conf/zoom-level-features/request
reports the result of the generic tests (and executes those that have not been
executed, for example with --only).

The deviation of a simplified geometry from the original geometry is the
Hausdorff distance between the two geometries on the ground (for polygons,
between their rings). It is computed from the coordinates in CRS84 with the
distances on a sphere; the tests allow a tolerance of 10 % for the
approximation. A part of the original geometry (a ring or a line string) whose
extent does not exceed the maximum deviation may be omitted.

Test parameters (see README):

    zoom-levels   the zoom levels at which the tests "deviation",
                  "geometry-type" and "subset" request the resources
                  (default: [0, 6, 12, 12.5])
"""

import json
import math

import core
from core import ats, check, step, require, Skip, Fail, GEOJSON, JSON

PART = {
    "number": 7,
    "title": "OGC API - Features - Part 7: Geometry Simplification",
    "standard": "ogcapi-features-7",
    "version": "1.0",
    "classes": {
        "zoom-level": "Geometry Simplification",
        "zoom-level-features": "Geometry Simplification (Features)",
    },
}

ZOOM_LEVELS = [0, 6, 12, 12.5]
INVALID = ["-1", "25", "abc"]
UNSUCCESSFUL = (400,)   # acceptable status codes for an invalid zoom level (Features)
SCALE_0 = 559082264.028717   # scale denominator of zoom level 0
PIXEL = 0.00028              # size of a standardized rendering pixel in metres
TOLERANCE = 0.1              # tolerance for the approximation of distances on the ground

# state shared by the tests
RESOURCES = []  # dicts: label, cid, url, collection (bool)
PASSED = set()  # names of the tests that passed
GENERIC_RESULTS = {}  # name of a generic test -> "PASS", "FAIL: ...", "SKIP: ..."
GENERIC_TESTS = []    # (name, function) of the generic tests, in Annex A order
_FETCHED = {}         # url -> response document (GET with GeoJSON)


# ------------------------------------------------------------------ helpers

def generic_test(name, purpose, requirements=()):
    """Registers a test of the Conformance Class "Geometry Simplification" and
    records its result for /conf/zoom-level-features/request."""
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
        return ats(7, "zoom-level", name, purpose, requirements)(run)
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


def max_deviation(z):
    """The maximum deviation at zoom level z in metres: the size of a
    standardized rendering pixel at the scale 1:s of the zoom level."""
    return SCALE_0 / 2 ** z * PIXEL


def zoom_text(z):
    return f"{z:g}"


def zoom_levels(cid=None):
    levels = core.param("zoom-levels", cid, ZOOM_LEVELS)
    check(isinstance(levels, list) and levels and all(isinstance(z, (int, float)) for z in levels),
          f"test parameter zoom-levels: {levels!r} is not a list of numbers")
    return levels


def resources():
    """The resources that support the query parameter "zoom-level": the
    Features resource and the Feature resource of the first feature of each
    feature collection (the input of the Conformance Class "Geometry
    Simplification (Features)")."""
    if not RESOURCES:
        for coll in core.feature_collections():
            cid = coll["id"]
            url = core.items_url(cid)
            RESOURCES.append({"label": f"{cid}/items", "cid": cid, "url": url, "collection": True})
            step(f"{cid}: retrieve the first feature")
            doc = fetch(core.items_url(cid, limit=1))
            if doc["features"] and doc["features"][0].get("id") is not None:
                fid = doc["features"][0]["id"]
                RESOURCES.append({"label": f"{cid}/items/{fid}", "cid": cid,
                                  "url": core.feature_url(cid, fid), "collection": False})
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


def objects(doc):
    """The features of a response: the members of a feature collection or
    the feature itself."""
    return doc.get("features", []) if doc.get("type") == "FeatureCollection" else [doc]


def zoomed(res, z):
    step(f"{res['label']}: zoom-level={zoom_text(z)}")
    return fetch(core.url_with(res["url"], {"zoom-level": zoom_text(z)}))


def unzoomed(res):
    step(f"{res['label']}: without zoom-level")
    return fetch(res["url"])


# ---------------------------------------------------- distances on the ground

R = 6371008.8   # mean radius of the earth in metres
DEG = math.pi / 180


def wrap(dlon):
    return (dlon + 180.0) % 360.0 - 180.0


def hav(a, b):
    """The distance between two positions (longitude, latitude) on a sphere."""
    p1, p2 = a[1] * DEG, b[1] * DEG
    h = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(wrap(b[0] - a[0]) * DEG / 2) ** 2)
    return 2 * R * math.asin(min(1.0, math.sqrt(h)))


def seg_dist(p, a, b):
    """The distance from p to the segment a-b. The segment is a straight line
    in longitude and latitude (RFC 7946); the closest position is determined
    in an equirectangular projection centred on p, its distance on the
    sphere."""
    c = math.cos(p[1] * DEG)
    ax, ay = wrap(a[0] - p[0]) * c, a[1] - p[1]
    bx, by = wrap(b[0] - p[0]) * c, b[1] - p[1]
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / l2))
    return hav(p, (a[0] + t * wrap(b[0] - a[0]), a[1] + t * (b[1] - a[1])))


def midpoint(a, b):
    return (wrap(a[0] + wrap(b[0] - a[0]) / 2), (a[1] + b[1]) / 2)


def positions(coords, what):
    result = []
    for c in coords:
        check(isinstance(c, list) and len(c) >= 2 and all(isinstance(v, (int, float)) for v in c[:2]),
              f"{what}: invalid position {json.dumps(c)}")
        result.append((float(c[0]), float(c[1])))
    return result


def parts(geom, what):
    """The parts of a GeoJSON geometry as (kind, positions, omittable): kind
    is "point", "line" (a line string) or "ring" (a ring of a polygon);
    omittable parts are the polygons of a multi-polygon (their rings), the
    interior rings of a polygon and the line strings of a multi-line string."""
    t = geom.get("type")
    c = geom.get("coordinates")
    if t == "Point":
        return [("point", positions([c], what), False)]
    if t == "MultiPoint":
        return [("point", positions([p], what), False) for p in c]
    if t == "LineString":
        return [("line", positions(c, what), False)]
    if t == "MultiLineString":
        return [("line", positions(line, what), True) for line in c]
    if t == "Polygon":
        return [("ring", positions(ring, what), i > 0) for i, ring in enumerate(c)]
    if t == "MultiPolygon":
        return [("ring", positions(ring, what), True) for poly in c for ring in poly]
    if t == "GeometryCollection":
        return [p for g in geom.get("geometries", []) for p in parts(g, what)]
    raise Fail(f"{what}: unknown geometry type {t!r}")


def segments(part_list):
    result = []
    for _, ps, _ in part_list:
        if len(ps) == 1:
            result.append((ps[0], ps[0]))
        else:
            result.extend(zip(ps, ps[1:]))
    return result


def exceeds(ps, length):
    """Whether the extent of a part (the largest distance between two of its
    positions) exceeds the length."""
    m0 = max(hav(ps[0], p) for p in ps)
    if m0 > length:
        return True
    if 2 * m0 <= length:
        return False
    return any(hav(ps[i], ps[j]) > length for i in range(len(ps)) for j in range(i + 1, len(ps)))


class Index:
    """A bounding volume hierarchy of segments in longitude and latitude."""
    LEAF = 8

    def __init__(self, segs):
        self.segs = segs
        items = [(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]), i)
                 for i, (a, b) in enumerate(segs)]
        self.root = self._build(items, 0) if items else None

    def _build(self, items, axis):
        box = (min(i[0] for i in items), min(i[1] for i in items),
               max(i[2] for i in items), max(i[3] for i in items))
        if len(items) <= self.LEAF:
            return box + (None, [i[4] for i in items])
        items.sort(key=lambda i: i[axis] + i[axis + 2])
        m = len(items) // 2
        return box + ((self._build(items[:m], 1 - axis), self._build(items[m:], 1 - axis)), None)

    def _query(self, x0, y0, x1, y1, out):
        stack = [self.root]
        while stack:
            n = stack.pop()
            if n is None or n[0] > x1 or n[2] < x0 or n[1] > y1 or n[3] < y0:
                continue
            if n[5] is not None:
                out.extend(n[5])
            else:
                stack.extend(n[4])

    def near(self, a, b, dist):
        """The segments that can be within dist of the segment a-b."""
        dlat = dist / (R * DEG)
        y0, y1 = min(a[1], b[1]) - dlat, max(a[1], b[1]) + dlat
        c = math.cos(min(90.0, max(abs(y0), abs(y1))) * DEG)
        dlon = 360.0 if c * R * DEG * 180 <= dist else dist / (c * R * DEG)
        out = []
        if dlon >= 180 or abs(wrap(b[0] - a[0])) + 2 * dlon >= 360:
            self._query(-180.0, y0, 180.0, y1, out)
        else:
            lo = min(a[0], a[0] + wrap(b[0] - a[0])) - dlon
            hi = max(a[0], a[0] + wrap(b[0] - a[0])) + dlon
            self._query(max(lo, -180.0), y0, min(hi, 180.0), y1, out)
            if lo < -180:
                self._query(lo + 360, y0, 180.0, y1, out)
            if hi > 180:
                self._query(-180.0, y0, hi - 360, y1, out)
        return [self.segs[i] for i in set(out)]


def nearest(index, p, dist):
    """The distance from p to the closest segment of the index and the
    segments of the index within that search radius; math.inf, if no segment
    is within dist."""
    r = dist / 64
    while True:
        found = [(seg_dist(p, *c), c) for c in index.near(p, p, r)]
        m = min((d for d, _ in found), default=math.inf)
        if m <= r or r >= dist:
            return (m if m <= dist else math.inf), [c for d, c in found if d <= dist]
        r = min(dist, r * 4)


def directed(pieces, index, dist):
    """Checks that every point of the segments pieces is within dist of the
    segments in the index. Returns (largest distance found, None) or
    (distance, position) for a point farther than dist.

    A segment a-b is within dist of the index, if
    - both ends are within dist of the same segment of the index (the
      distance to a segment is convex along a segment), or
    - the larger distance of its ends plus half its length does not exceed
      dist (the distance to the index changes by at most the distance
      travelled);
    otherwise it is split in two, until it is shorter than dist / 64."""
    largest = 0.0
    cache = {}

    def near(p):
        if p not in cache:
            cache[p] = nearest(index, p, dist)
        return cache[p]

    for a, b in pieces:
        stack = [(a, b, 0)]
        while stack:
            a, b, depth = stack.pop()
            (da, ca), (db, _) = near(a), near(b)
            if da > dist:
                return da, a
            if db > dist:
                return db, b
            largest = max(largest, da, db)
            if a == b:
                continue
            length = hav(a, b)
            if (max(da, db) + length / 2 <= dist or length <= dist / 64 or depth > 50
                    or any(seg_dist(b, *c) <= dist for c in ca)):
                continue
            m = midpoint(a, b)
            stack.append((a, m, depth + 1))
            stack.append((m, b, depth + 1))
    return largest, None


def fmt_pos(p):
    return f"({p[0]:.6f}, {p[1]:.6f})" if p else ""


def fmt_dist(far, dist):
    return f"{far:.1f} m" if math.isfinite(far) else f"more than {dist:.1f} m"


def deviation(simplified, original, d, what):
    """Asserts that the deviation of the simplified geometry from the original
    geometry does not exceed d (plus the tolerance). Parts of the original
    geometry whose extent does not exceed d may be omitted. Returns the
    largest distance found."""
    dist = d * (1 + TOLERANCE)
    if original is None:
        check(simplified is None, f"{what}: the original geometry is null, the simplified "
              f"geometry is not")
        return 0.0
    oparts = parts(original, what)
    # the parts that cannot be omitted
    required = [p for p in oparts if not p[2] or exceeds(p[1], dist)]
    if simplified is None:
        check(not required, f"{what}: the simplified geometry is null, but the original "
              f"geometry has parts that cannot be omitted")
        return 0.0
    sparts = parts(simplified, what)
    check(sparts or not required, f"{what}: the simplified geometry is empty")
    largest = 0.0
    if sparts:
        far, where = directed(segments(sparts), Index(segments(oparts)), dist)
        check(where is None, f"{what}: the position {fmt_pos(where)} of the simplified geometry "
              f"is {fmt_dist(far, dist)} from the original geometry; maximum deviation {d:.1f} m")
        largest = far
    if required:
        check(sparts, f"{what}: the simplified geometry is empty")
        far, where = directed(segments(required), Index(segments(sparts)), dist)
        check(where is None, f"{what}: the position {fmt_pos(where)} of the original geometry "
              f"is {fmt_dist(far, dist)} from the simplified geometry; maximum deviation {d:.1f} m")
        largest = max(largest, far)
    return largest


def compare(errors, z, simplified_doc, original_doc, label):
    """Compares the features of a response with zoom-level with the features
    of the same id in the response without zoom-level. Returns the number of
    features compared."""
    originals = {}
    for f in objects(original_doc):
        if f.get("id") is not None:
            originals[str(f["id"])] = f
    n = 0
    d = max_deviation(z)
    for f in objects(simplified_doc):
        fid = f.get("id")
        if fid is None or str(fid) not in originals:
            continue
        n += 1
        what = f"{label}, zoom-level={zoom_text(z)}, feature {fid}"
        collect(errors, deviation, f.get("geometry"), originals[str(fid)].get("geometry"), d, what)
    return n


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
    uris = [core.conformance_uri(7, cls)] + [core.conformance_uri(7, cls, v)
                                              for v in core.CFG.accept_version]
    check(any(u in conforms for u in uris), f"$.conformsTo does not include {uris[0]}")


# ------------------------------------ Conformance Class "Geometry Simplification"

@generic_test("get-conformance", "Check that the API declares support for the conformance class")
def generic_get_conformance():
    conformance_test("zoom-level")


@generic_test("api-definition",
              "Check that the query parameter zoom-level is defined in the API definition",
              ["/req/zoom-level/parameter"])
def api_definition():
    doc = core.api_definition()
    require(core.is_openapi30(doc), "the API definition is not available in OpenAPI 3.0")
    res = resources()
    require(res, "the API has no feature collections")
    errors = []
    for r in res:
        path = core.api_path(r["url"])
        p = core.parameter(doc, path, "zoom-level")
        if p is None:
            errors.append(f"GET {path}: no query parameter zoom-level in the API definition")
            continue
        s = p.get("schema") or {}
        if p.get("required", False) is not False:
            errors.append(f"GET {path}: zoom-level: required is {p.get('required')!r}, expected false")
        if p.get("style", "form") != "form":
            errors.append(f"GET {path}: zoom-level: style is {p.get('style')!r}, expected form")
        if s.get("type") != "number":
            errors.append(f"GET {path}: zoom-level: the schema type is {s.get('type')!r}, "
                          f"expected number")
        if s.get("minimum") != 0 or s.get("maximum") != 24:
            errors.append(f"GET {path}: zoom-level: minimum {s.get('minimum')!r} and maximum "
                          f"{s.get('maximum')!r}, expected 0 and 24")
    report(errors)


@generic_test("invalid", "Check that an invalid zoom level is rejected",
              ["/req/zoom-level/parameter", "/req/core/query-param-invalid"])
def invalid():
    res = resources()
    require(res, "the API has no feature collections")
    errors = []
    for r in res:
        for value in INVALID:
            url = core.url_with(r["url"], {"zoom-level": value})
            step(f"{r['label']}: zoom-level={value} is invalid")
            resp = core.get(url, GEOJSON)
            if resp.status not in UNSUCCESSFUL:
                errors.append(f"{r['label']}: zoom-level={value}: status {resp.status}, expected "
                              f"{' or '.join(map(str, UNSUCCESSFUL))}")
    report(errors)


@generic_test("deviation",
              "Check that the simplified geometries do not deviate from the original geometries "
              "by more than the maximum deviation of the zoom level",
              ["/req/zoom-level/response"])
def deviation_test():
    res = resources()
    require(res, "the API has no feature collections")
    errors = []
    compared = 0
    for r in res:
        original = collect(errors, unzoomed, r)
        if original is None:
            continue
        for z in zoom_levels(r["cid"]):
            simplified = collect(errors, zoomed, r, z)
            if simplified is not None:
                compared += compare(errors, z, simplified, original, r["label"])
    report(errors)
    require(compared, "no feature occurs in the responses with and without zoom-level")


GEOMETRY_TYPES = {
    "geometry-point": {"Point"},
    "geometry-multipoint": {"MultiPoint"},
    "geometry-linestring": {"LineString"},
    "geometry-multilinestring": {"MultiLineString"},
    "geometry-polygon": {"Polygon"},
    "geometry-multipolygon": {"MultiPolygon"},
    "geometry-geometrycollection": {"GeometryCollection"},
    "geometry-point-or-multipoint": {"Point", "MultiPoint"},
    "geometry-linestring-or-multilinestring": {"LineString", "MultiLineString"},
    "geometry-polygon-or-multipolygon": {"Polygon", "MultiPolygon"},
}


@generic_test("geometry-type",
              "Check that the simplified geometries have a geometry type that the schema allows",
              ["/req/zoom-level/response"])
def geometry_type():
    res = resources()
    require(res, "the API has no feature collections")
    errors = []
    tested = 0
    for r in res:
        schema = core.returnables(r["cid"])
        prop = core.property_with_role(schema, "primary-geometry")
        fmt = (schema or {}).get("properties", {}).get(prop, {}).get("format") if prop else None
        if fmt is None or fmt == "geometry-any":
            continue
        if fmt not in GEOMETRY_TYPES:
            core.note(f"{r['cid']}: unknown geometry format {fmt!r}, not tested")
            continue
        allowed = GEOMETRY_TYPES[fmt]
        tested += 1
        for z in zoom_levels(r["cid"]):
            doc = collect(errors, zoomed, r, z)
            for f in objects(doc or {}):
                g = f.get("geometry")
                if g is not None and g.get("type") not in allowed:
                    errors.append(f"{r['label']}, zoom-level={zoom_text(z)}, feature {f.get('id')}: "
                                  f"geometry type {g.get('type')}, the schema allows "
                                  f"{', '.join(sorted(allowed))}")
    require(tested, "no resource has a schema that restricts the geometry type")
    report(errors)


@generic_test("subset",
              "Check that a collection of objects with zoom-level is a subset of the collection "
              "without zoom-level",
              ["/req/zoom-level/response"])
def subset():
    res = [r for r in resources() if r["collection"]]
    require(res, "the API has no resources that are collections of objects")
    errors = []
    for r in res:
        step(f"{r['label']}: all pages without zoom-level")
        everything = collect(errors, core.all_features, r["url"], GEOJSON)
        if everything is None:
            continue
        ids = {str(f.get("id")) for f in everything}
        for z in zoom_levels(r["cid"]):
            step(f"{r['label']}: all pages with zoom-level={zoom_text(z)}")
            features = collect(errors, core.all_features,
                               core.url_with(r["url"], {"zoom-level": zoom_text(z)}), GEOJSON)
            if features is None:
                continue
            extra = [str(f.get("id")) for f in features if str(f.get("id")) not in ids]
            if extra:
                errors.append(f"{r['label']}, zoom-level={zoom_text(z)}: features "
                              f"{', '.join(extra[:10])} are not in the response without zoom-level")
    report(errors)


# ---------------------------- Conformance Class "Geometry Simplification (Features)"

@ats(7, "zoom-level-features", "get-conformance",
     "Check that the API declares support for the conformance class")
def features_get_conformance():
    conformance_test("zoom-level-features")
    PASSED.add("features/get-conformance")


@ats(7, "zoom-level-features", "get-collections",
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


@ats(7, "zoom-level-features", "request",
     "Check that the API supports the query parameter zoom-level on the Features and Feature "
     "resources", ["/req/zoom-level-features/request"])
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
    failed = [f"/conf/zoom-level/{n}: {GENERIC_RESULTS[n]}" for n, _ in GENERIC_TESTS
              if not GENERIC_RESULTS[n].startswith(("PASS", "SKIP"))]
    check(not failed, "the tests of the Conformance Class \"Geometry Simplification\" failed: "
          + "; ".join(failed))


# Test dataset: (collection, feature id or None for all features, zoom level,
# minimum number of polygons, minimum number of interior rings). The
# deviation is computed against the geometries of the test dataset.
TEST_DATA = [
    ("ne_10m_admin_0_countries", 2, 2, None, None),
    ("ne_10m_admin_0_countries", 2, 6, None, None),
    ("ne_10m_admin_0_countries", 2, 12, 120, None),
    ("ne_10m_admin_0_countries", 1, 3, None, None),
    ("ne_10m_admin_0_countries", 1, 6, None, 1),
    ("ne_10m_admin_0_countries", 1, 12, None, 2),
    ("ne_110m_admin_0_countries", None, 0, None, None),
    ("ne_110m_admin_0_countries", None, 4, None, None),
    ("ne_110m_rivers_lake_centerlines", None, 3, None, None),
    ("ne_110m_populated_places_simple", None, 0, None, None),
]


def count(geom, kind):
    if geom is None:
        return 0
    t = geom.get("type")
    if kind == "polygons":
        return {"Polygon": 1, "MultiPolygon": len(geom.get("coordinates", []))}.get(t, 0)
    polys = [geom["coordinates"]] if t == "Polygon" else geom.get("coordinates", []) \
        if t == "MultiPolygon" else []
    return sum(max(0, len(p) - 1) for p in polys)


@ats(7, "zoom-level-features", "test-data", "Test geometry simplification against the test dataset",
     ["/req/zoom-level-features/request", "/req/zoom-level/response"])
def test_data():
    core.require_test_data()
    given("features/get-collections")
    errors = []
    for cid, fid, z, polygons, holes in TEST_DATA:
        data = core.dataset(cid)
        if data is None:
            errors.append(f"{cid}: not in the test dataset directory")
            continue
        request = f"zoom-level={zoom_text(z)}"
        if fid is None:
            step(f"{cid}: {request} (all pages)")
            features = collect(errors, core.all_features,
                               core.items_url(cid, {"zoom-level": zoom_text(z)}), GEOJSON)
            if features is None:
                continue
        else:
            step(f"{cid}/items/{fid}: {request}")
            doc = collect(errors, fetch, core.feature_url(cid, fid, {"zoom-level": zoom_text(z)}))
            if doc is None:
                continue
            features = [doc]
        for f in features:
            key = str(f.get("id"))
            what = f"{cid}/items/{key}, {request}"
            if key not in data:
                errors.append(f"{what}: not in the test dataset")
                continue
            collect(errors, deviation, f.get("geometry"), data[key].get("geometry"), max_deviation(z), what)
            if polygons is not None and count(f.get("geometry"), "polygons") < polygons:
                errors.append(f"{what}: {count(f.get('geometry'), 'polygons')} polygons, "
                              f"expected at least {polygons}")
            if holes is not None and count(f.get("geometry"), "holes") < holes:
                errors.append(f"{what}: {count(f.get('geometry'), 'holes')} interior rings, "
                              f"expected at least {holes}")
    report(errors)
