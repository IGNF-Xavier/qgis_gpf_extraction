import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { CATALOG, groupTables, productEntry } from "../js/table-themes.js";

// Cas partagés avec le plugin QGIS (tests/unit/test_table_themes.py) : même regroupement des deux côtés.
const CASES = JSON.parse(readFileSync(new URL("../../tests/fixtures/table_themes_cases.json", import.meta.url), "utf8"));

test("regroupement par thème : mêmes groupes que le plugin", () => {
  for (const c of CASES.cases) assert.deepEqual(groupTables(c.tables, c.product), c.groups, c.product);
});

test("les 59 tables BD TOPO du service ont toutes un thème", () => {
  const groups = groupTables(CASES.bdtopo_service_tables, "BDTOPO_FRA_2026-09-15");
  assert.ok(!groups.some(([name]) => name === "Autres"));
  assert.equal(groups.reduce((n, [, members]) => n + members.length, 0), 59);
  assert.equal(groups.length, 9);
});

test("aucune table dans deux thèmes ; produit reconnu par son nom", () => {
  for (const entry of CATALOG.products) {
    const tables = entry.themes.flatMap((t) => t.tables);
    assert.equal(new Set(tables).size, tables.length, entry.name);
  }
  assert.equal(productEntry("BD TOPO®").name, "BD TOPO®");
  assert.equal(productEntry("BD CARTO®"), null);
});
