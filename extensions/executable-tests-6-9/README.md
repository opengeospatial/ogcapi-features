# Executable tests for Parts 6-9

Executable tests for the Abstract Test Suites (Annex A) of

* *OGC API - Features - Part 6: Property Selection*,
* *OGC API - Features - Part 7: Geometry Simplification*,
* *OGC API - Features - Part 8: Sorting* and
* *OGC API - Features - Part 9: Text Search*,

together with a test dataset and a test deployment that publishes it. The four
parts share the dataset, the deployment and the test runner; the tests of each
part are a module of the runner.

The tests are used while drafting the Abstract Test Suites, to verify that the
tests are executable and that the requirements are testable. They are not an
official Executable Test Suite of the OGC.

## Prerequisites

* Docker with Docker Compose
* Python 3 (the test runner only uses the standard library)
* `curl`

## Running the tests

```sh
./run-tests.sh                                   # all applicable tests
./run-tests.sh --part 8                          # the tests of one part
./run-tests.sh --only /conf/sorting              # one conformance class
./run-tests.sh --only /conf/sorting/sortby-param # one test
./run-tests.sh --list                            # list the tests
./run-tests.sh --verbose                         # log every request
docker compose down                              # stop the deployment
```

`run-tests.sh` starts the deployment, waits until the API at
`http://localhost:7090/ne` is available and executes the tests. With
`--verbose`, every test is announced with its purpose from the Abstract Test
Suite and every request is preceded by a line that states what the request
tests.

The runner retrieves the conformance declaration and executes the tests of
each declared conformance class, part by part, in the order of Annex A. A test
whose conditions (its "Condition" row) are not met is reported as `SKIP`,
with the reason. Conformance classes are recognised by the URIs of the
standards (`http://www.opengis.net/spec/ogcapi-features-8/1.0/conf/sorting`
and so on); `--accept-version 0.0` also accepts the URIs that an
implementation of a draft declares (`…/ogcapi-features-8/0.0/conf/sorting`),
and `--assume <class>` runs the tests of a conformance class that is not
declared. `run-tests.sh` passes `--accept-version 0.0`.

To run the tests against another Web API, call the test runner directly:

```sh
python3 ats/run_ats.py --landing-page https://example.com/api
```

Options:

| Option | Meaning |
| --- | --- |
| `--collection <id>` | run the tests only on this feature collection (repeatable); by default, all collections with the item type `feature` or `record` (or without an item type) |
| `--parameters <file>` | the test parameters of the Abstract Test Suites, see below |
| `--test-data` | the API publishes the test dataset of this directory; runs the tests named `test-data`, which compare responses with the expected results for that dataset |
| `--data-dir <dir>` | the directory of the test dataset (default: `data`) |
| `--part <n>`, `--only <id>` | run only the tests of a part or the tests whose id contains the string (both repeatable) |
| `--assume <class>`, `--accept-version <version>` | see above |
| `--max-pages <n>` | the maximum number of pages that a test follows with `next` links (default: 100) |

### Test parameters

Some tests need information that the API does not provide, for example the
properties that a text search covers. The Abstract Test Suites list these test
parameters. They are given in a JSON file, either for all collections or per
collection:

```json
{
  "<parameter>": "<value for all collections>",
  "collections": {
    "<collectionId>": { "<parameter>": "<value for this collection>" }
  }
}
```

`run-tests.sh` uses `test-parameters.json` in this directory, which contains the
parameters for the test dataset.

The test parameters of a part are described at the top of its module
(`ats/part<n>.py`):

| Part | Parameter | Meaning |
| --- | --- | --- |
| 6 | `geometry-property` | the name of the property of the primary geometry (default: the property with the role `primary-geometry` in the schema of the collection) |
| 6 | `id-property` | the name of the property of the feature identifier (default: the property with the role `id` in the schema of the collection) |
| 7 | `zoom-levels` | the zoom levels at which the tests request the resources (default: `[0, 6, 12, 12.5]`) |
| 7 | `clip-boxes` | the clip boxes, each a list of four numbers (longitude and latitude), with which the tests request the resources (default: a box with the centre of the extent of the geometries and half its width and height) |
| 7 | `clip-tolerance` | the tolerance for clipped geometries in metres (default: `1`); a larger tolerance can be necessary, if the geometries are stored in another coordinate reference system and have long edges |
| 8 | `sortby-invalid` | an invalid sortby expression (default: `THIS IS NOT A SORTBY EXPRESSION`) |
| 9 | `text-fields` | the names of all feature properties that `q` searches |
| 9 | `word1`, `word2` | two words that occur in the text fields and that are not part of each other |
| 9 | `words` | two or more words, separated by a single space, that occur together in a text field |
| 9 | `nomatch` | a word that does not occur in the text fields, not even as part of a longer word |

The parameters of Part 9 have no default. Its generic tests are only executed
on the collections for which all of them are given.

## Structure

| Path | Content |
| --- | --- |
| `ats/run_ats.py` | the test runner (command line) |
| `ats/core.py` | the code that the tests of all parts share: requests, conformance declaration, test parameters, test dataset, paging, Part 5 schemas, API definition |
| `ats/part<n>.py` | the tests of Part *n*, one function per abstract test (added together with the Abstract Test Suite of the part) |
| `data/` | the test dataset, one GeoJSON file per collection, and `derive.py`, which derives it |
| `sql/` | creates the tables of the test database and loads the test dataset |
| `server/` | the configuration of the server of the test deployment |
| `test-parameters.json` | the test parameters for the test dataset |
| `docker-compose.yml`, `run-tests.sh` | the test deployment and the script that runs the tests against it |

## The test dataset

The test dataset is a copy of the test dataset of
[CQL2](../../cql2/standard/data) (Natural Earth 1:110m), with additions that
Parts 6-9 need. It is in the public domain, like
[Natural Earth](https://www.naturalearthdata.com).

| Collection | Features | Content |
| --- | --- | --- |
| `ne_110m_admin_0_countries` | 177 | countries (multi-polygons) from the CQL2 dataset, plus the object `names` (`en`, `de`, `fr`) and the array of objects `sources` (`name`, `year`; two elements per feature) |
| `ne_110m_populated_places_simple` | 243 | populated places (points) from the CQL2 dataset, unchanged; the collection has a default sort order (`-pop_max`) |
| `ne_110m_rivers_lake_centerlines` | 13 | rivers and lake centre lines (line strings) from the CQL2 dataset, unchanged |
| `ne_10m_admin_0_countries` | 2 | Italy (id 1) and Norway (id 2) from Natural Earth 1:10m (version 5.1.1), with the properties of the countries at 1:110m and one element in `sources`: geometries with many positions for geometry simplification - Norway with a detailed coast line and 120 polygons, many of them small islands; Italy with two small holes (San Marino and the Vatican) |

The feature identifiers are those of the CQL2 GeoPackage (and 1, 2 for the
countries at 1:10m). The names in `names` repeat the English and German names
of the dataset and add the French name from Natural Earth 1:10m; the values of
`sources` are illustrative. The timestamps of the populated places have no
time zone in the CQL2 dataset; they are loaded as UTC.

`data/derive.py` derives the dataset from the CQL2 GeoPackage and the Natural
Earth 1:10m countries; it is only needed to change the dataset (see the
instructions in the script).

## The test deployment

The deployment consists of a PostGIS database and a server
(Docker image `iide/ldproxy:next`) that publishes the test dataset as one API
with the four collections. The database is a throw-away instance (`tmpfs`)
that creates the tables and loads the dataset on startup (see [sql](sql)); the
tests do not change the data.

The API supports GeoJSON and JSON-FG, coordinate reference systems
(CRS84, EPSG:4326, EPSG:3857), the schemas, queryables and sortables of
Part 5, filtering (Part 3, CQL2) and the query parameters of Parts 6-9:
`properties` and `exclude-properties`, `zoom-level`, `sortby` (all eligible
properties are sortables) and `q`, which searches the following properties:

| Collection | Properties searched by `q` |
| --- | --- |
| `ne_110m_admin_0_countries`, `ne_10m_admin_0_countries` | `NAME`, `NAME_LONG`, `FORMAL_EN` |
| `ne_110m_populated_places_simple` | `name`, `nameascii`, `namealt` |
| `ne_110m_rivers_lake_centerlines` | `name`, `label` |

The API is published on port 7090, so that the deployment can run next to
that of
[Part 4](../transactions/create-replace-update-delete/executable-tests)
(port 7080).
