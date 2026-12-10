import test from "node:test";
import assert from "node:assert/strict";
import proj4 from "proj4";
import { buildRelations, missingForLaunch, optionsError, tableAttributes } from "../js/builder.js";
import { geojsonCrs, geojsonToExtent, srsLabel } from "../js/geo.js";

const BATIMENT = {
  name: "batiment",
  attributes: { cleabs: "character varying", hauteur: "double precision", geometrie: "geometry(MultiPolygon,2154)" },
  geometryAttribute: "geometrie",
};
const EXTENT = { srid: 2154, bbox: [0, 0, 10, 10] };
const ENVELOPE = "ST_MakeEnvelope(0, 0, 10, 10, 2154)";

test("sans options : requête inchangée (toutes les colonnes, filtre spatial seul)", () => {
  assert.deepEqual(buildRelations([BATIMENT], EXTENT, ["Intersects"]), {
    batiment: { attributes: ["cleabs", "hauteur", "geometrie"], filters: `ST_Intersects(geometrie, ${ENVELOPE})` },
  });
});

test("colonnes choisies : ordre de la table, géométrie toujours gardée", () => {
  assert.deepEqual(tableAttributes(BATIMENT, { attributes: ["hauteur"] }), ["hauteur", "geometrie"]);
  assert.deepEqual(tableAttributes(BATIMENT, { attributes: [] }), ["geometrie"]);
});

test("filtre attributaire combiné en ET au filtre spatial (même SQL que le plugin)", () => {
  const options = { batiment: { attributes: ["hauteur"], conditions: [{ column: "hauteur", op: "gt", value: "10" }] } };
  assert.deepEqual(buildRelations([BATIMENT], EXTENT, ["Intersects"], options), {
    batiment: { attributes: ["hauteur", "geometrie"], filters: `(ST_Intersects(geometrie, ${ENVELOPE})) AND (hauteur > 10)` },
  });
});

test("groupe OU dans la requête : (spatial) AND ((A OR B) AND C)", () => {
  const group = { match: "or", items: [{ column: "hauteur", op: "gt", value: "10" }, { column: "cleabs", op: "starts", value: "BAT" }] };
  const options = { batiment: { conditions: [group, { column: "hauteur", op: "lt", value: "50" }] } };
  assert.equal(
    buildRelations([BATIMENT], EXTENT, ["Intersects"], options).batiment.filters,
    `(ST_Intersects(geometrie, ${ENVELOPE})) AND (((hauteur > 10) OR (cleabs::text ILIKE 'BAT%')) AND (hauteur < 50))`,
  );
  options.batiment.match = "or";
  assert.match(buildRelations([BATIMENT], EXTENT, ["Intersects"], options).batiment.filters, /\) OR \(hauteur < 50\)\)$/);
});

test("filtre invalide : aperçu sans ce filtre, lancement bloqué avec le motif", () => {
  const options = { batiment: { conditions: [{ column: "hauteur", op: "gt", value: "haut" }] } };
  assert.equal(buildRelations([BATIMENT], EXTENT, ["Intersects"], options).batiment.filters, `ST_Intersects(geometrie, ${ENVELOPE})`);
  const error = optionsError([BATIMENT], options);
  assert.match(error, /batiment.*hauteur/);
  const missing = missingForLaunch({
    authenticated: true, hasProcess: true, extent: {}, tablesCount: 1, hasRelationsField: true, srsSupported: true, filterError: error,
  });
  assert.equal(missing.length, 1);
  assert.match(missing[0], /Colonnes et filtre/);
});

test("import GeoJSON : polygones d'une FeatureCollection en WGS 84", () => {
  const json = {
    type: "FeatureCollection",
    features: [
      { type: "Feature", geometry: { type: "Polygon", coordinates: [[[2, 48], [3, 48], [3, 49], [2, 49], [2, 48]]] } },
      { type: "Feature", geometry: { type: "Point", coordinates: [2.5, 48.5] } },
      { type: "Feature", geometry: { type: "MultiPolygon", coordinates: [[[[4, 45], [5, 45], [5, 46], [4, 45]]]] } },
    ],
  };
  const { geometry, count, crs } = geojsonToExtent(json, proj4);
  assert.equal(crs, "EPSG:4326");
  assert.equal(count, 2);
  assert.equal(geometry.type, "MultiPolygon");
  assert.equal(geometry.coordinates.length, 2);
});

test("import GeoJSON : ancien membre crs en Lambert-93, reprojeté en longitude/latitude", () => {
  const json = {
    type: "Feature",
    crs: { type: "name", properties: { name: "urn:ogc:def:crs:EPSG::2154" } },
    geometry: { type: "Polygon", coordinates: [[[650000, 6860000], [660000, 6860000], [660000, 6870000], [650000, 6860000]]] },
  };
  assert.equal(geojsonCrs(json), "EPSG:2154");
  const { geometry } = geojsonToExtent(json, proj4);
  const [lon, lat] = geometry.coordinates[0][0];
  assert.ok(lon > 2.2 && lon < 2.4 && lat > 48.8 && lat < 48.9, `${lon}, ${lat}`); // Paris
});

test("import GeoJSON : refus clairs (pas de polygone, projection non déclarée)", () => {
  assert.throws(() => geojsonToExtent({ type: "Point", coordinates: [2, 48] }, proj4), /Aucun polygone/);
  assert.throws(
    () => geojsonToExtent({ type: "Polygon", coordinates: [[[650000, 6860000], [660000, 6860000], [660000, 6870000], [650000, 6860000]]] }, proj4),
    /n'indique pas sa projection/,
  );
  assert.throws(() => geojsonToExtent([], proj4), /Aucun polygone|pas un GeoJSON/);
});

test("projections : nom en clair à côté du code", () => {
  assert.equal(srsLabel("EPSG:2154"), "EPSG:2154 — RGF93 v1 / Lambert-93");
  assert.equal(srsLabel("epsg:3946", "natif de la donnée"), "EPSG:3946 — RGF93 v1 / CC46 (natif de la donnée)");
  assert.equal(srsLabel("EPSG:9999"), "EPSG:9999");
});
