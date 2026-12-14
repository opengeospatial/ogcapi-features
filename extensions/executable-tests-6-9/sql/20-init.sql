-- Creates the tables of the test dataset and loads the GeoJSON files in
-- ../data (mounted at /data). Executed once when the database is created.
-- Column names are lower case; the API publishes the property names of the
-- dataset (see the feature provider in ../server).

CREATE EXTENSION IF NOT EXISTS postgis;

CREATE FUNCTION features(file text) RETURNS SETOF jsonb LANGUAGE sql AS $$
  SELECT jsonb_array_elements(pg_read_file('/data/' || file || '.geojson')::jsonb -> 'features')
$$;

-- Countries at 1:110m and 1:10m: the same properties, including the object
-- "names" (columns names_*) and the array of objects "sources" (a table of
-- its own).

CREATE TABLE ne_110m_admin_0_countries (
  id integer PRIMARY KEY,
  type text,
  adm0_a3 text,
  name text,
  name_long text,
  abbrev text,
  postal text,
  formal_en text,
  name_sort text,
  pop_est double precision,
  economy text,
  income_grp text,
  continent text,
  region_un text,
  subregion text,
  region_wb text,
  wikidataid text,
  name_de text,
  name_en text,
  name_el text,
  names_en text,
  names_de text,
  names_fr text,
  geom geometry(MultiPolygon, 4326)
);

CREATE TABLE ne_110m_admin_0_countries_sources (
  id serial PRIMARY KEY,
  country_id integer NOT NULL REFERENCES ne_110m_admin_0_countries,
  name text,
  year integer
);

CREATE TABLE ne_10m_admin_0_countries (LIKE ne_110m_admin_0_countries INCLUDING ALL);

CREATE TABLE ne_10m_admin_0_countries_sources (
  id serial PRIMARY KEY,
  country_id integer NOT NULL REFERENCES ne_10m_admin_0_countries,
  name text,
  year integer
);

CREATE FUNCTION load_countries(collection text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  EXECUTE format($sql$
    INSERT INTO %1$I
    SELECT (f ->> 'id')::integer, p ->> 'TYPE', p ->> 'ADM0_A3', p ->> 'NAME', p ->> 'NAME_LONG',
      p ->> 'ABBREV', p ->> 'POSTAL', p ->> 'FORMAL_EN', p ->> 'NAME_SORT',
      (p ->> 'POP_EST')::double precision, p ->> 'ECONOMY', p ->> 'INCOME_GRP',
      p ->> 'CONTINENT', p ->> 'REGION_UN', p ->> 'SUBREGION', p ->> 'REGION_WB',
      p ->> 'WIKIDATAID', p ->> 'NAME_DE', p ->> 'NAME_EN', p ->> 'NAME_EL',
      p -> 'names' ->> 'en', p -> 'names' ->> 'de', p -> 'names' ->> 'fr',
      ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(f -> 'geometry'), 4326))
    FROM features(%1$L) AS f, LATERAL (SELECT f -> 'properties') AS q(p)
    ORDER BY 1;
    INSERT INTO %2$I (country_id, name, year)
    SELECT (f ->> 'id')::integer, s.value ->> 'name', (s.value ->> 'year')::integer
    FROM features(%1$L) AS f, jsonb_array_elements(f -> 'properties' -> 'sources')
      WITH ORDINALITY AS s(value, n)
    ORDER BY 1, s.n;
  $sql$, collection, collection || '_sources');
END $$;

SELECT load_countries('ne_110m_admin_0_countries');
SELECT load_countries('ne_10m_admin_0_countries');

-- Populated places. The timestamps of the dataset have no time zone, they
-- are UTC.

CREATE TABLE ne_110m_populated_places_simple (
  id integer PRIMARY KEY,
  featurecla text,
  name text,
  namepar text,
  namealt text,
  nameascii text,
  capin text,
  sov0name text,
  sov_a3 text,
  adm0name text,
  adm0_a3 text,
  adm1name text,
  note text,
  pop_max bigint,
  pop_min bigint,
  pop_other bigint,
  meganame text,
  ls_name text,
  date date,
  start_time timestamptz,
  end_time timestamptz,
  boolean_value boolean,
  geom geometry(Point, 4326)
);

INSERT INTO ne_110m_populated_places_simple
SELECT (f ->> 'id')::integer, p ->> 'featurecla', p ->> 'name', p ->> 'namepar', p ->> 'namealt',
  p ->> 'nameascii', p ->> 'capin', p ->> 'sov0name', p ->> 'sov_a3', p ->> 'adm0name',
  p ->> 'adm0_a3', p ->> 'adm1name', p ->> 'note', (p ->> 'pop_max')::bigint,
  (p ->> 'pop_min')::bigint, (p ->> 'pop_other')::bigint, p ->> 'meganame', p ->> 'ls_name',
  (p ->> 'date')::date, (p ->> 'start')::timestamp AT TIME ZONE 'UTC',
  (p ->> 'end')::timestamp AT TIME ZONE 'UTC', (p ->> 'boolean')::boolean,
  ST_SetSRID(ST_GeomFromGeoJSON(f -> 'geometry'), 4326)
FROM features('ne_110m_populated_places_simple') AS f, LATERAL (SELECT f -> 'properties') AS q(p)
ORDER BY 1;

-- Rivers and lake centre lines.

CREATE TABLE ne_110m_rivers_lake_centerlines (
  id integer PRIMARY KEY,
  name text,
  name_en text,
  wikidataid text,
  label text,
  name_de text,
  name_el text,
  geom geometry(LineString, 4326)
);

INSERT INTO ne_110m_rivers_lake_centerlines
SELECT (f ->> 'id')::integer, p ->> 'name', p ->> 'name_en', p ->> 'wikidataid', p ->> 'label',
  p ->> 'name_de', p ->> 'name_el', ST_SetSRID(ST_GeomFromGeoJSON(f -> 'geometry'), 4326)
FROM features('ne_110m_rivers_lake_centerlines') AS f, LATERAL (SELECT f -> 'properties') AS q(p)
ORDER BY 1;

CREATE INDEX ON ne_110m_admin_0_countries USING gist (geom);
CREATE INDEX ON ne_10m_admin_0_countries USING gist (geom);
CREATE INDEX ON ne_110m_populated_places_simple USING gist (geom);
CREATE INDEX ON ne_110m_rivers_lake_centerlines USING gist (geom);
CREATE INDEX ON ne_110m_admin_0_countries_sources (country_id);
CREATE INDEX ON ne_10m_admin_0_countries_sources (country_id);

DROP FUNCTION load_countries(text);
DROP FUNCTION features(text);
