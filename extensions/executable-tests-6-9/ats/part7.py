"""
Executable tests for the Abstract Test Suite (Annex A) of OGC API - Features -
Part 7: Geometry Simplification.

The tests of the Conformance Class "Geometry Simplification" are generic; they
are executed with the input of the Conformance Class "Geometry Simplification
(Features)", that is, on the Features resource and on a Feature resource of
each feature collection, with GeoJSON. The test /conf/geometry-simplification-features/zoom-level
reports the result of the generic tests (and executes those that have not been
executed, for example with --only).

The deviation of a simplified geometry from the original geometry is the
Hausdorff distance between the two geometries on the ground (for polygons,
between their rings). It is computed from the coordinates in CRS84 with the
distances on a sphere; the tests allow a tolerance of 10 % for the
approximation. A part of the original geometry (a ring or a line string) whose
extent does not exceed the maximum deviation may be omitted.

The tests of the Conformance Class "Geometry Clipping" are executed in the same
way; the test /conf/geometry-simplification-features/clip-box reports the result. The
clipped geometries are compared with the unclipped geometries: with a small
tolerance and, with zoom-level, with the maximum deviation of the zoom level.

Test parameters (see README):

    zoom-levels   the zoom levels at which the tests "deviation",
                  "geometry-type" and "subset" request the resources
                  (default: [0, 6, 12, 12.5])
    clip-boxes    the clip boxes (longitude and latitude) with which the tests
                  "clip", "clip-zoom-level", "selection" and "bbox-crs"
                  request the resources (default: for each resource, a box with
                  the centre of the extent of its geometries and half the width
                  and height)
    clip-tolerance  the tolerance for clipped geometries in metres (default: 1)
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
        "clip-box": "Geometry Clipping",
        "geometry-simplification-features": "Geometry Simplification (Features)",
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
GENERIC_RESULTS = {}  # (class, name) of a generic test -> "PASS", "FAIL: ...", "SKIP: ..."
GENERIC_TESTS = []    # (class, name, function) of the generic tests, in Annex A order
_FETCHED = {}         # url -> response document (GET with GeoJSON)


# ------------------------------------------------------------------ helpers

def generic_test(name, purpose, requirements=(), cls="zoom-level"):
    """Registers a test of a generic conformance class and records its result
    for the test of the parameter in the conformance class for Features."""
    def deco(fn):
        def run():
            try:
                fn()
            except Skip as e:
                GENERIC_RESULTS[(cls, name)] = f"SKIP: {e}"
                raise
            except Fail as e:
                GENERIC_RESULTS[(cls, name)] = f"FAIL: {e}"
                raise
            except Exception as e:
                GENERIC_RESULTS[(cls, name)] = f"ERROR: {type(e).__name__}: {e}"
                raise
            GENERIC_RESULTS[(cls, name)] = "PASS"
        GENERIC_TESTS.append((cls, name, run))
        return ats(7, cls, name, purpose, requirements)(run)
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


# ------------------------------------------ Conformance Class "Geometry Clipping"

CLIP_TOLERANCE = 1.0    # tolerance for clipped geometries in metres
CLIP_GRID = 10          # the tests use a grid of 10 x 10 test points in a clip box
CLIP_HEIGHTS = (-100000, 100000)   # a range of heights that includes all geometries
CLIP_INVALID = [("0,0,10", "three numbers"), ("0,0,0,10,10", "five numbers"),
                ("a,b,c,d", "not numbers"), ("0,10,10,0", "minimum latitude > maximum latitude"),
                ("0,0,10,10,10,0", "minimum height > maximum height")]
NO_CLIPPING = "the conformance class \"Geometry Clipping\" is not declared"
CRS_CLASS = "http://www.opengis.net/spec/ogcapi-features-2/1.0/conf/crs"
CRS_4326 = "http://www.opengis.net/def/crs/EPSG/0/4326"
CRS_UNKNOWN = "http://www.example.com/crs/unknown"
MULTI = {"LineString": "MultiLineString", "Polygon": "MultiPolygon"}


def fmt_box(box):
    return ",".join(f"{v:.10g}" for v in box)


def with_heights(box, lo, hi):
    """The clip box with six numbers."""
    return (box[0], box[1], lo, box[2], box[3], hi)


def horizontal(box):
    """The four horizontal numbers of a clip box with four or six numbers."""
    return tuple(box) if len(box) == 4 else (box[0], box[1], box[3], box[4])


def clip_tolerance(cid):
    return core.param("clip-tolerance", cid, CLIP_TOLERANCE)


def extent(res):
    """The extent of the geometries of a resource in the response without bbox
    and clip-box, None if there are no geometries."""
    ps = [p for f in objects(unclipped(res)) if f.get("geometry")
          for part in parts(f["geometry"], res["label"]) for p in part[1]]
    if not ps:
        return None
    return tuple(max(-limit, math.floor(min(p[axis] for p in ps) * 1e5) / 1e5)
                 for axis, limit in ((0, 180), (1, 90))) \
        + tuple(min(limit, math.ceil(max(p[axis] for p in ps) * 1e5) / 1e5)
                for axis, limit in ((0, 180), (1, 90)))


def scaled(box, factor, minimum=0.0):
    """The box with the same centre and the width and height multiplied by the
    factor; with the minimum, if the box has no width or height."""
    result = []
    for axis, limit in ((0, 180), (1, 90)):
        lo, hi = box[axis], box[axis + 2]
        half = (hi - lo) / 2 * factor or minimum / 2
        result.append((round(max((lo + hi) / 2 - half, -limit), 5),
                       round(min((lo + hi) / 2 + half, limit), 5)))
    (w, e), (s, n) = result
    return w, s, e, n


def clip_boxes(res):
    """The clip boxes for the tests of a resource (see the test parameter
    clip-boxes)."""
    boxes = core.param("clip-boxes", res["cid"])
    if boxes:
        return [tuple(b) for b in boxes]
    box = extent(res)
    return [scaled(box, 0.5, 1.0)] if box else []


def clip_requests(res):
    """The clip requests of a resource: (clip box, bbox, bbox of the reference
    request); the Feature resource does not support bbox."""
    result = []
    for box in clip_boxes(res):
        if not res["collection"]:
            result.append((box, None, None))
            continue
        everything = extent(res) or box
        result += [(box, None, box), (box, everything, everything)]
        if box[0] <= box[2]:
            tile = scaled(box, 0.8)
            result.append((box, tile, tile))
    return result


def unclipped(res):
    step(f"{res['label']}: without clip-box")
    return fetch(res["url"])


def reference(res, bbox):
    """The response to the reference request, without clip-box."""
    if bbox is None:
        return unclipped(res)
    step(f"{res['label']}: bbox={fmt_box(bbox)}, without clip-box")
    return fetch(core.url_with(res["url"], {"bbox": fmt_box(bbox)}))


def clip_params(box, bbox=None, **params):
    """The query parameters of a clip request."""
    result = {"clip-box": fmt_box(box), **params}
    if bbox is not None:
        result["bbox"] = fmt_box(bbox)
    return result


def clipped(res, box, bbox=None, **params):
    params = clip_params(box, bbox, **params)
    step(f"{res['label']}: " + ", ".join(f"{k}={v}" for k, v in params.items()))
    return fetch(core.url_with(res["url"], params))


def different_ids(doc, other):
    """The ids of the features that are only in one of the two lists."""
    a, b = ({str(f.get("id")) for f in x} for x in (doc, other))
    return sorted(a ^ b, key=lambda i: (len(i), i))


def split_box(box):
    """The clip box as one box or, if it spans the antimeridian, two boxes."""
    w, s, e, n = box
    return [box] if w <= e else [(w, s, 180.0, n), (-180.0, s, e, n)]


def edges(box):
    """The edges of the clip box, in pieces of at most 60 degrees."""
    w, s, e, n = box
    result = []

    def edge(a, b):
        k = max(1, math.ceil(max(abs(b[0] - a[0]), abs(b[1] - a[1])) / 60))
        ps = [(a[0] + (b[0] - a[0]) * i / k, a[1] + (b[1] - a[1]) * i / k) for i in range(k + 1)]
        result.extend(zip(ps, ps[1:]))

    for x0, _, x1, _ in split_box(box):
        edge((x0, s), (x1, s))
        edge((x0, n), (x1, n))
    edge((w, s), (w, n))
    edge((e, s), (e, n))
    return result


def clip_segment(a, b, box):
    """The part of the segment a-b in the box, None if there is none."""
    t0, t1 = 0.0, 1.0
    for axis in (0, 1):
        d = b[axis] - a[axis]
        lo, hi = box[axis] - a[axis], box[axis + 2] - a[axis]
        if d == 0:
            if lo > 0 or hi < 0:
                return None
            continue
        lo, hi = sorted((lo / d, hi / d))
        t0, t1 = max(t0, lo), min(t1, hi)
    if t0 > t1:
        return None

    def at(t):
        return a if t == 0 else b if t == 1 else tuple(a[i] + t * (b[i] - a[i]) for i in (0, 1))
    return at(t0), at(t1)


def in_box(p, box, dist):
    """Whether the position is in the clip box or within dist of it."""
    dlat = dist / (R * DEG)
    dlon = dlat / max(math.cos(p[1] * DEG), 1e-9)
    return any(w - dlon <= p[0] <= e + dlon and s - dlat <= p[1] <= n + dlat
               for w, s, e, n in split_box(box))


def inside(p, rings):
    """Whether the position is inside the polygons with these rings."""
    result = False
    for a, b in rings:
        if (a[1] > p[1]) != (b[1] > p[1]) and \
                p[0] < a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1]):
            result = not result
    return result


def check_clipped(geom, original, box, dist, what, omit=False):
    """Asserts that geom is the part of the geometry original within the clip
    box, with differences of at most dist. Points within dist of an edge of the
    clip box are not taken into account. With omit, the parts of the original
    geometry whose extent does not exceed dist may be missing."""
    if original is None:
        check(geom is None, f"{what}: the unclipped geometry is null, the clipped geometry is not")
        return
    gparts = parts(geom, what) if geom is not None else []
    check(geom is None or any(p[1] for p in gparts),
          f"{what}: the geometry is empty, expected null")
    oparts = parts(original, what)
    border = edges(box)
    for _, ps, _ in gparts:
        for p in ps:
            check(in_box(p, box, dist), f"{what}: the position {fmt_pos(p)} is not in the clip box")
    for kind in ("point", "line", "ring"):
        gsegs = segments([p for p in gparts if p[0] == kind])
        osegs = segments([p for p in oparts if p[0] == kind])
        if gsegs:
            far, where = directed(gsegs, Index(osegs + border), dist)
            check(where is None, f"{what}: the position {fmt_pos(where)} is neither on the "
                  f"unclipped geometry nor on an edge of the clip box ({fmt_dist(far, dist)})")
        required = segments([p for p in oparts if p[0] == kind
                             and not (omit and p[2] and not exceeds(p[1], dist))])
        pieces = [c for b in split_box(box) for a in required if (c := clip_segment(*a, b))]
        if pieces:
            far, where = directed(pieces, Index(gsegs + border), dist)
            check(where is None, f"{what}: the position {fmt_pos(where)} of the unclipped geometry "
                  f"is in the clip box, but not on the clipped geometry ({fmt_dist(far, dist)})")
    orings = segments([p for p in oparts if p[0] == "ring"])
    if not orings:
        return
    grings = segments([p for p in gparts if p[0] == "ring"])
    index = Index(orings + border)
    for w, s, e, n in split_box(box):
        for i in range(CLIP_GRID):
            for j in range(CLIP_GRID):
                p = (w + (e - w) * (i + 0.5) / CLIP_GRID, s + (n - s) * (j + 0.5) / CLIP_GRID)
                expected = inside(p, orings)
                if inside(p, grings) != expected and nearest(index, p, dist)[0] > dist:
                    raise Fail(f"{what}: the position {fmt_pos(p)} is {'' if expected else 'not '}"
                               f"inside the unclipped geometry, but {'not ' if expected else ''}"
                               f"inside the clipped geometry")


def check_type(geom, original, what):
    """Asserts that the geometry type is unchanged or, for a line string or a
    polygon, the multi-geometry."""
    if geom is None or original is None:
        return
    allowed = {original["type"], MULTI.get(original["type"], original["type"])}
    check(geom["type"] in allowed, f"{what}: geometry type {geom['type']}, expected "
          f"{' or '.join(sorted(allowed))}")


def compare_clipped(errors, doc, original_doc, box, dist, label, exact=True):
    """Compares the features of a response with clip-box with the features of
    the same id in the response without clip-box. Returns the number of
    features compared."""
    originals = {str(f["id"]): f for f in objects(original_doc) if f.get("id") is not None}
    n = 0
    for f in objects(doc):
        fid = str(f.get("id"))
        if fid not in originals:
            continue
        n += 1
        what = f"{label}, clip-box={fmt_box(box)}, feature {fid}"
        original = originals[fid].get("geometry")
        collect(errors, check_clipped, f.get("geometry"), original, horizontal(box), dist, what,
                not exact)
        if exact:
            collect(errors, check_type, f.get("geometry"), original, what)
    return n


def summary(errors):
    """Reports the errors, at most five of them in full."""
    check(not errors, "; ".join(errors[:5])
          + (f"; and {len(errors) - 5} more" if len(errors) > 5 else ""))


def allows_items(doc, schema, n):
    """Whether the schema of an array allows n items."""
    s = core.resolve(doc, schema)
    if not s.get("minItems", 0) <= n <= s.get("maxItems", math.inf):
        return False
    matches = {k: [allows_items(doc, x, n) for x in s[k]] for k in ("oneOf", "anyOf", "allOf")
               if k in s}
    return (sum(matches.get("oneOf", [True])) == 1 and any(matches.get("anyOf", [True]))
            and all(matches.get("allOf", [True])))


def positions_3d(geom):
    """The positions of a GeoJSON geometry with all their coordinates."""
    if geom is None:
        return []
    if geom.get("type") == "GeometryCollection":
        return [p for g in geom.get("geometries", []) for p in positions_3d(g)]
    result, stack = [], [geom.get("coordinates") or []]
    while stack:
        c = stack.pop()
        if c and isinstance(c[0], (int, float)):
            result.append(tuple(c))
        else:
            stack.extend(c)
    return result


def check_heights(geom, original, box, lo, hi, dist, what):
    """Asserts that the positions of geom are in the clip box with the heights
    lo to hi and that it has all positions of original in this box, except
    those within dist of the boundary."""
    ps = positions_3d(geom)
    for p in ps:
        check(len(p) > 2 and in_box(p, box, dist) and lo - dist <= p[2] <= hi + dist,
              f"{what}: the position {p} is not in the clip box")
    index = Index([(p[:2], p[:2]) for p in ps])
    heights = {}
    for p in ps:
        heights.setdefault(p[:2], []).append(p[2])
    border = Index(edges(box))
    for p in positions_3d(original):
        if (in_box(p, box, 0) and lo + dist < p[2] < hi - dist
                and nearest(border, p[:2], dist)[0] > dist):
            found = [c[0] for c in nearest(index, p[:2], dist)[1]]
            check(any(abs(h - p[2]) <= dist for q in found for h in heights[q]),
                  f"{what}: the position {p} of the unclipped geometry is in the clip box, but "
                  f"not a position of the clipped geometry")


def clip_resources():
    res = resources()
    require(res, "the API has no feature collections")
    return res


@generic_test("get-conformance", "Check that the API declares support for the conformance class",
              cls="clip-box")
def clip_get_conformance():
    conformance_test("clip-box")


@generic_test("api-definition",
              "Check that the query parameter clip-box is defined in the API definition",
              ["/req/clip-box/parameter"], cls="clip-box")
def clip_api_definition():
    doc = core.api_definition()
    require(core.is_openapi30(doc), "the API definition is not available in OpenAPI 3.0")
    errors = []
    for r in clip_resources():
        path = core.api_path(r["url"])
        p = core.parameter(doc, path, "clip-box")
        if p is None:
            errors.append(f"GET {path}: no query parameter clip-box in the API definition")
            continue
        s = p.get("schema") or {}
        items = core.resolve(doc, s.get("items") or {})
        for name, actual, expected in (
                ("required", p.get("required", False), False),
                ("style", p.get("style", "form"), "form"),
                ("explode", p.get("explode", True), False),
                ("the schema type", s.get("type"), "array"),
                ("the type of the items", items.get("type"), "number")):
            if actual != expected:
                errors.append(f"GET {path}: clip-box: {name} is {actual!r}, expected {expected!r}")
        for n in (3, 4, 5, 6, 7):
            if allows_items(doc, s, n) != (n in (4, 6)):
                verb = "does not allow" if n in (4, 6) else "allows"
                errors.append(f"GET {path}: clip-box: the schema {verb} {n} numbers")
    summary(errors)


@generic_test("invalid", "Check that an invalid clip box is rejected",
              ["/req/clip-box/invalid-value"], cls="clip-box")
def clip_invalid():
    errors = []
    for r in clip_resources():
        for value, reason in CLIP_INVALID:
            url = core.url_with(r["url"], {"clip-box": value})
            step(f"{r['label']}: clip-box={value} is invalid ({reason})")
            resp = core.get(url, GEOJSON)
            if resp.status not in UNSUCCESSFUL:
                errors.append(f"{r['label']}: clip-box={value} ({reason}): status {resp.status}, "
                              f"expected {' or '.join(map(str, UNSUCCESSFUL))}")
    summary(errors)


@generic_test("clip", "Check that the geometries are clipped to the clip box",
              ["/req/clip-box/parameter", "/req/clip-box/response"], cls="clip-box")
def clip_test():
    errors = []
    compared = 0
    for r in clip_resources():
        for box, bbox, ref in collect(errors, clip_requests, r) or []:
            original = collect(errors, reference, r, ref)
            values = [box] if r["collection"] and bbox is None \
                else [box, with_heights(box, *CLIP_HEIGHTS)]
            for value in values if original else []:
                doc = collect(errors, clipped, r, value, bbox)
                if doc is not None:
                    label = r["label"] + (f", bbox={fmt_box(bbox)}" if bbox else "")
                    compared += compare_clipped(errors, doc, original, value,
                                                clip_tolerance(r["cid"]), label)
    summary(errors)
    require(compared, "no feature occurs in the responses with and without clip-box")


@generic_test("clip-height", "Check that the geometries are clipped to the heights of the clip box",
              ["/req/clip-box/parameter", "/req/clip-box/response"], cls="clip-box")
def clip_height():
    errors = []
    tested = 0
    for r in clip_resources():
        bbox = collect(errors, extent, r) if r["collection"] else None
        original = collect(errors, reference, r, bbox)
        originals = {str(f.get("id")): f.get("geometry") for f in objects(original or {})}
        ps = [p for g in originals.values() for p in positions_3d(g)]
        if not ps or any(len(p) < 3 for p in ps):
            continue
        tested += 1
        lo, hi = min(p[2] for p in ps), max(p[2] for p in ps)
        lo, hi = lo + (hi - lo) / 4, hi - (hi - lo) / 4
        for box in clip_boxes(r):
            value = with_heights(box, lo, hi)
            doc = collect(errors, clipped, r, value, bbox)
            for f in objects(doc or {}):
                if str(f.get("id")) in originals:
                    collect(errors, check_heights, f.get("geometry"), originals[str(f["id"])], box,
                            lo, hi, clip_tolerance(r["cid"]),
                            f"{r['label']}, clip-box={fmt_box(value)}, feature {f['id']}")
    summary(errors)
    require(tested, "no resource has geometries with heights")


@generic_test("clip-zoom-level",
              "Check that the geometries are clipped and simplified, if clip-box and zoom-level "
              "are both provided",
              ["/req/clip-box/response", "/req/zoom-level/response"], cls="clip-box")
def clip_zoom_level():
    errors = []
    compared = 0
    for r in clip_resources():
        bbox = collect(errors, extent, r) if r["collection"] else None
        original = collect(errors, reference, r, bbox)
        for box in clip_boxes(r) if original else []:
            for z in zoom_levels(r["cid"]):
                doc = collect(errors, lambda: clipped(r, box, bbox, **{"zoom-level": zoom_text(z)}))
                if doc is not None:
                    dist = max_deviation(z) * (1 + TOLERANCE)
                    compared += compare_clipped(errors, doc, original, box, dist,
                                                f"{r['label']}, zoom-level={zoom_text(z)}", False)
    summary(errors)
    require(compared, "no feature occurs in the responses with and without clip-box")


@generic_test("selection",
              "Check that the clip box is used as the bounding box, if no bounding box is "
              "provided, and that it has no effect on the selection otherwise",
              ["/req/clip-box/response", "/req/clip-box/selection"], cls="clip-box")
def clip_selection():
    errors = []
    res = [r for r in clip_resources() if r["collection"]]
    require(res, "the API has no resources that are collections of objects")
    for r in res:
        for box, bbox, ref in collect(errors, clip_requests, r) or []:
            params = clip_params(box, bbox)
            text = ", ".join(f"{k}={v}" for k, v in params.items())
            step(f"{r['label']}: all pages with {text} and with bbox={fmt_box(ref)}")
            features = collect(errors, core.all_features, core.url_with(r["url"], params), GEOJSON)
            expected = collect(errors, core.all_features,
                               core.url_with(r["url"], {"bbox": fmt_box(ref)}), GEOJSON)
            if features is None or expected is None:
                continue
            ids = different_ids(features, expected)
            if ids:
                errors.append(f"{r['label']}, {text}: {len(features)} features, expected the "
                              f"{len(expected)} features with bbox={fmt_box(ref)} and without "
                              f"clip-box; different: {', '.join(ids[:10])}")
    summary(errors)


# ---------------------------- Conformance Class "Geometry Simplification (Features)"

@ats(7, "geometry-simplification-features", "get-conformance",
     "Check that the API declares support for the conformance class")
def features_get_conformance():
    conformance_test("geometry-simplification-features")
    PASSED.add("features/get-conformance")


@ats(7, "geometry-simplification-features", "get-collections",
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


def generic_results(cls):
    """Reports the results of the tests of a generic conformance class and
    executes those that have not been executed."""
    tests = [(name, fn) for c, name, fn in GENERIC_TESTS if c == cls]
    for name, fn in tests:
        if (cls, name) not in GENERIC_RESULTS:
            try:
                fn()
            except Exception:  # noqa: BLE001 - recorded in GENERIC_RESULTS
                pass
    failed = [f"/conf/{cls}/{n}: {GENERIC_RESULTS[(cls, n)]}" for n, _ in tests
              if not GENERIC_RESULTS[(cls, n)].startswith(("PASS", "SKIP"))]
    check(not failed, f"the tests of the Conformance Class \"{PART['classes'][cls]}\" failed: "
          + "; ".join(failed))


@ats(7, "geometry-simplification-features", "zoom-level",
     "Check that the API supports the query parameter zoom-level on the Features and Feature "
     "resources", ["/req/geometry-simplification-features/zoom-level"])
def features_request():
    given("features/get-collections")
    generic_results("zoom-level")


@ats(7, "geometry-simplification-features", "clip-box",
     "Check that the API supports the query parameter clip-box on the Features and Feature "
     "resources", ["/req/geometry-simplification-features/clip-box"])
def clip_features_request():
    given("features/get-collections")
    require(core.declares(7, "clip-box"), NO_CLIPPING)
    generic_results("clip-box")


@ats(7, "geometry-simplification-features", "bbox-crs",
     "Check that the coordinate reference system of the clip box can be specified",
     ["/req/geometry-simplification-features/bbox-crs"])
def clip_bbox_crs():
    given("features/get-collections")
    require(core.declares(7, "clip-box"), NO_CLIPPING)
    require(core.declares_uri(CRS_CLASS), "the API does not declare OGC API - Features - Part 2")
    errors = []
    tested = 0
    for r in clip_resources():
        url = core.url_with(r["url"], {"clip-box": "0,0,10,10", "bbox-crs": CRS_UNKNOWN})
        step(f"{r['label']}: bbox-crs={CRS_UNKNOWN} is not supported")
        resp = core.get(url, GEOJSON)
        if resp.status not in UNSUCCESSFUL:
            errors.append(f"{r['label']}: bbox-crs={CRS_UNKNOWN}: status {resp.status}, expected "
                          f"{' or '.join(map(str, UNSUCCESSFUL))}")
        crs = core.collection(r["cid"]).get("crs") or []
        if "#/crs" in crs:
            crs = crs + (core.get_json(f"{core.CFG.landing_page}/collections").get("crs") or [])
        if CRS_4326 not in crs:
            continue
        url = core.url_with(r["url"], {"clip-box": "0,0,0,10,10,10", "bbox-crs": CRS_4326})
        step(f"{r['label']}: six numbers are invalid in a CRS without height")
        resp = core.get(url, GEOJSON)
        if resp.status not in UNSUCCESSFUL:
            errors.append(f"{r['label']}: clip-box with six numbers and bbox-crs={CRS_4326}: "
                          f"status {resp.status}, expected {' or '.join(map(str, UNSUCCESSFUL))}")
        for box, bbox, ref in collect(errors, clip_requests, r) or []:
            original = collect(errors, reference, r, ref)
            swapped = [b and (b[1], b[0], b[3], b[2]) for b in (box, bbox)]
            doc = collect(errors, lambda: clipped(r, *swapped, **{"bbox-crs": CRS_4326}))
            if doc is None or original is None:
                continue
            tested += 1
            label = f"{r['label']}, bbox-crs={CRS_4326}"
            ids = different_ids(objects(doc), objects(original))
            if ids:
                errors.append(f"{label}, clip-box={fmt_box(swapped[0])}: not the same features as "
                              f"in OGC CRS84; different: {', '.join(ids[:10])}")
            compare_clipped(errors, doc, original, box, clip_tolerance(r["cid"]), label)
    summary(errors)
    require(tested, f"no collection supports {CRS_4326}")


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


@ats(7, "geometry-simplification-features", "test-data",
     "Test geometry simplification against the test dataset",
     ["/req/geometry-simplification-features/zoom-level", "/req/zoom-level/response"])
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


COUNTRIES = "ne_110m_admin_0_countries"
COUNTRIES_10M = "ne_10m_admin_0_countries"
RIVERS = "ne_110m_rivers_lake_centerlines"
PLACES = "ne_110m_populated_places_simple"
SEVEN = [44, 115, 122, 128, 129, 130, 142]   # the countries in 5,45,10,50

# Test dataset: (collection, feature id or None for the Features resource, bbox
# or None, clip box, ids of the features with a geometry in the response, ids
# of the features without a geometry). The geometries are compared with the
# geometries of the test dataset.
CLIP_TEST_DATA = [
    (COUNTRIES_10M, 1, None, (11.2, 43.1, 11.6, 43.4), [1], []),
    (COUNTRIES_10M, 1, None, (11.2, 43.1, 1000, 11.6, 43.4, 2000), [1], []),
    (COUNTRIES_10M, 1, None, (12.3, 43.8, 12.6, 44.05), [1], []),
    (COUNTRIES_10M, 2, None, (5, 60, 6, 61), [2], []),
    (COUNTRIES_10M, 2, None, (0, 0, 1, 1), [], [2]),
    (COUNTRIES, None, None, (5, 45, 10, 50), SEVEN, []),
    (COUNTRIES, None, (5, 45, 10, 50), (4.9, 44.9, 10.1, 50.1), SEVEN, []),
    (COUNTRIES, None, (0, 40, 10, 50), (5, 45, 10, 50), SEVEN, [133]),
    (COUNTRIES, None, None, (170, -25, -170, -10), [1], []),
    (RIVERS, None, None, (100, 18, 102, 20), [2], []),
    (RIVERS, None, (95, 10, 110, 30), (100, 18, 102, 20), [2], [1, 9]),
    (PLACES, None, None, (5, 45, 15, 55), [3, 5, 20, 27, 161, 187, 198], []),
    (PLACES, None, (5, 45, 15, 55), (5, 45, 10, 50), [3, 5, 27, 187], [20, 161, 198]),
    (PLACES, None, (5, 45, 10, 50), (0, 40, 15, 55), [3, 5, 27, 187], []),
]


@ats(7, "geometry-simplification-features", "test-data-clip-box",
     "Test geometry clipping against the test dataset",
     ["/req/geometry-simplification-features/clip-box", "/req/clip-box/parameter",
      "/req/clip-box/response"])
def clip_test_data():
    core.require_test_data()
    given("features/get-collections")
    require(core.declares(7, "clip-box"), NO_CLIPPING)
    errors = []
    for cid, fid, bbox, box, with_geometry, without_geometry in CLIP_TEST_DATA:
        data = core.dataset(cid)
        if data is None:
            errors.append(f"{cid}: not in the test dataset directory")
            continue
        params = clip_params(box, bbox)
        what = f"{cid}/items" + (f"/{fid}" if fid is not None else "") + ", " \
            + ", ".join(f"{k}={v}" for k, v in params.items())
        step(what)
        if fid is None:
            features = collect(errors, core.all_features, core.items_url(cid, params), GEOJSON)
        else:
            doc = collect(errors, fetch, core.feature_url(cid, fid, params))
            features = None if doc is None else [doc]
        if features is None:
            continue
        for expected, has_geometry in ((with_geometry, True), (without_geometry, False)):
            actual = {str(f.get("id")) for f in features if bool(f.get("geometry")) == has_geometry}
            if actual != {str(i) for i in expected}:
                errors.append(f"{what}: features with{'' if has_geometry else 'out'} a geometry: "
                              f"{', '.join(sorted(actual)[:12]) or 'none'}, expected "
                              f"{', '.join(map(str, expected)) or 'none'}")
        for f in features:
            if str(f.get("id")) in data:
                collect(errors, check_clipped, f.get("geometry"),
                        data[str(f["id"])].get("geometry"), horizontal(box), CLIP_TOLERANCE,
                        f"{what}, feature {f['id']}")
                collect(errors, check_type, f.get("geometry"),
                        data[str(f["id"])].get("geometry"), f"{what}, feature {f['id']}")
    summary(errors)
