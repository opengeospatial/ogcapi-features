#!/usr/bin/env python3
"""Derives the test dataset in this directory. Only needed to regenerate it;
the result is committed.

Sources:
  * the CQL2 test dataset, ../../../cql2/standard/data/ne110m4cql2.gpkg
    (Natural Earth 1:110m, three layers; not changed)
  * Natural Earth 1:10m Admin 0 - Countries, version 5.1.1,
    https://naciscdn.org/naturalearth/10m/cultural/ne_10m_admin_0_countries.zip
    (unzipped; pass the path of the .shp file)

Requires GDAL (ogr2ogr) on the path.

Usage: python3 derive.py <path to ne_10m_admin_0_countries.shp>

Writes one GeoJSON feature collection per collection of the test deployment.
The three layers of the CQL2 test dataset are copied unchanged (the feature
identifiers are the GeoPackage feature ids). The countries get two additional
properties: an object "names" (en, de, fr) and an array of objects "sources"
(name, year). A fourth collection has the same properties for two countries at
the scale 1:10m: Italy (a polygon with two small holes, San Marino and the
Vatican) and Norway (a detailed coast line and many small islands).
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CQL2 = os.path.join(HERE, "..", "..", "..", "cql2", "standard", "data", "ne110m4cql2.gpkg")

COUNTRY_PROPERTIES = [
    "TYPE", "ADM0_A3", "NAME", "NAME_LONG", "ABBREV", "POSTAL", "FORMAL_EN", "NAME_SORT",
    "POP_EST", "ECONOMY", "INCOME_GRP", "CONTINENT", "REGION_UN", "SUBREGION", "REGION_WB",
    "WIKIDATAID", "NAME_DE", "NAME_EN", "NAME_EL",
]


def read(source, layer=None, where=None, select=None):
    cmd = ["ogr2ogr", "-f", "GeoJSON", "/vsistdout/", source]
    if layer:
        # the feature ids of the GeoPackage become the "id" of the features
        cmd += [layer, "-preserve_fid"]
    if where:
        cmd += ["-where", where]
    if select:
        cmd += ["-select", ",".join(select)]
    cmd += ["-lco", "WRITE_NAME=NO"]
    out = subprocess.run(cmd, check=True, capture_output=True, text=True).stdout
    return json.loads(out)["features"]


def write(name, features):
    path = os.path.join(HERE, name + ".geojson")
    with open(path, "w", encoding="utf-8") as f:
        f.write('{"type":"FeatureCollection","features":[\n')
        for i, feature in enumerate(features):
            out = {"type": "Feature", "id": feature.get("id"), "properties": feature["properties"],
                   "geometry": feature["geometry"]}
            f.write(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
            f.write(",\n" if i < len(features) - 1 else "\n")
        f.write("]}\n")
    print(f"{path}: {len(features)} features")


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    ne10m = sys.argv[1]

    names_fr = {f["properties"]["ADM0_A3"]: f["properties"]["NAME_FR"]
                for f in read(ne10m, select=["ADM0_A3", "NAME_FR"])}

    def add_countries_properties(feature, sources):
        p = feature["properties"]
        p["names"] = {"en": p["NAME_EN"], "de": p["NAME_DE"], "fr": names_fr.get(p["ADM0_A3"])}
        p["sources"] = sources

    countries = read(CQL2, "ne_110m_admin_0_countries")
    for feature in countries:
        add_countries_properties(feature, [{"name": "Natural Earth", "year": 2022},
                                           {"name": "Wikidata", "year": 2026}])
    write("ne_110m_admin_0_countries", countries)

    for layer in ["ne_110m_populated_places_simple", "ne_110m_rivers_lake_centerlines"]:
        write(layer, read(CQL2, layer))

    detailed = read(ne10m, where="ADM0_A3 IN ('ITA','NOR')", select=COUNTRY_PROPERTIES)
    detailed.sort(key=lambda f: f["properties"]["NAME"])
    for i, feature in enumerate(detailed, start=1):
        feature["id"] = i
        if feature["geometry"]["type"] == "Polygon":
            feature["geometry"] = {"type": "MultiPolygon",
                                   "coordinates": [feature["geometry"]["coordinates"]]}
        add_countries_properties(feature, [{"name": "Natural Earth", "year": 2022}])
    write("ne_10m_admin_0_countries", detailed)


if __name__ == "__main__":
    main()
