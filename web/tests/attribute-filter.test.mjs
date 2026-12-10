import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  buildCondition, category, combineConditions, conditionsSql, countConditions, mergeFilters, operatorsFor,
} from "../js/attribute-filter.js";

// Cas partagés avec le plugin QGIS (tests/unit/test_attribute_filter.py) : même SQL des deux côtés.
const CASES = JSON.parse(readFileSync(new URL("../../tests/fixtures/attribute_filter_cases.json", import.meta.url), "utf8"));

test("catégories de types PostgreSQL", () => {
  for (const [pgType, expected] of CASES.categories) assert.equal(category(pgType), expected, pgType);
});

test("conditions : même SQL que le plugin", () => {
  for (const c of CASES.conditions) {
    if (c.error) assert.throws(() => buildCondition(c.column, c.type, c.op, c.value), Error, JSON.stringify(c));
    else assert.equal(buildCondition(c.column, c.type, c.op, c.value), c.sql, JSON.stringify(c));
  }
});

test("combinaison en ET et fusion avec le filtre spatial", () => {
  for (const c of CASES.combine) assert.equal(combineConditions(c.clauses), c.sql);
  for (const c of CASES.merge) assert.equal(mergeFilters(c.spatial, c.attribute), c.sql);
});

test("groupes ET/OU : même SQL que le plugin", () => {
  for (const c of CASES.trees) {
    if (c.error) assert.throws(() => conditionsSql(c.items, CASES.tree_types, c.match), Error, JSON.stringify(c));
    else assert.equal(conditionsSql(c.items, CASES.tree_types, c.match), c.sql, JSON.stringify(c));
  }
  assert.equal(countConditions(CASES.trees[2].items), 4);
});

test("opérateurs selon le type", () => {
  assert.deepEqual(operatorsFor("geometry(Point,2154)"), []);
  assert.ok(operatorsFor("text").includes("contains"));
  assert.ok(!operatorsFor("integer").includes("contains"));
});

test("conditionsSql nomme la colonne en cause", () => {
  const types = { hauteur: "double precision", nom: "text" };
  assert.equal(
    conditionsSql([{ column: "hauteur", op: "gt", value: "10" }, { column: "nom", op: "notnull" }], types),
    "(hauteur > 10) AND (nom IS NOT NULL)",
  );
  assert.throws(() => conditionsSql([{ column: "hauteur", op: "gt", value: "x" }], types), /^Error: hauteur : /);
  assert.equal(conditionsSql([], types), null);
});
