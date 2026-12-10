// Filtre attributaire simple d'une table : conditions « attribut, opérateur, valeur » regroupables (ET / OU),
// traduites en clause SQL pour `relations.<table>.filters`. Modèle : une liste d'éléments combinés selon `match`
// (« and » : toutes vraies, « or » : au moins une) ; un élément est une condition { column, op, value } ou un
// groupe { match, items } (même forme, imbriquable). Même règle que
// `gpf_extraction/core/attribute_filter.py` : les deux suites de tests jouent
// `tests/fixtures/attribute_filter_cases.json`.
//
// `filters` est une clause WHERE PostgreSQL libre côté service : les valeurs sont toujours écrites comme
// des littéraux (apostrophes doublées), et les nombres sont vérifiés avant d'être écrits sans guillemets.

export const OPERATORS = {
  eq: "est égal à",
  ne: "est différent de",
  lt: "est inférieur à",
  le: "est inférieur ou égal à",
  gt: "est supérieur à",
  ge: "est supérieur ou égal à",
  contains: "contient",
  starts: "commence par",
  in: "fait partie de la liste",
  null: "est vide",
  notnull: "n'est pas vide",
};

export const NO_VALUE_OPERATORS = new Set(["null", "notnull"]);

const OPERATORS_BY_CATEGORY = {
  number: ["eq", "ne", "lt", "le", "gt", "ge", "in", "null", "notnull"],
  date: ["eq", "ne", "lt", "le", "gt", "ge", "null", "notnull"],
  boolean: ["eq", "ne", "null", "notnull"],
  text: ["eq", "ne", "contains", "starts", "in", "null", "notnull"],
};

const SQL_COMPARISON = { eq: "=", ne: "<>", lt: "<", le: "<=", gt: ">", ge: ">=" };

const NUMBER_TYPES =
  /^(smallint|integer|int|int2|int4|int8|bigint|numeric|decimal|real|double precision|float|float4|float8|smallserial|serial|bigserial|serial2|serial4|serial8)$/;
const DATE_TYPES = /^(date|time|timestamp|timestamptz|timetz)( with(out)? time zone)?$/;
const NUMBER_VALUE = /^-?\d+(\.\d+)?([eE][-+]?\d+)?$/;
const SIMPLE_IDENTIFIER = /^[a-z_][a-z0-9_]*$/;
const TRUE = new Set(["true", "vrai", "oui", "1"]);
const FALSE = new Set(["false", "faux", "non", "0"]);

// Catégorie d'un type PostgreSQL : number, date, boolean, geometry ou text.
export function category(pgType) {
  const base = String(pgType || "").replace(/\s*\([^)]*\)/g, "").trim().toLowerCase();
  if (base.startsWith("geometry") || base.startsWith("geography")) return "geometry";
  if (base === "boolean" || base === "bool") return "boolean";
  if (NUMBER_TYPES.test(base)) return "number";
  if (DATE_TYPES.test(base)) return "date";
  return "text";
}

export const operatorsFor = (pgType) => [...(OPERATORS_BY_CATEGORY[category(pgType)] || [])];

export const quoteIdentifier = (name) => (SIMPLE_IDENTIFIER.test(name) ? name : `"${name.replace(/"/g, '""')}"`);

const textLiteral = (value) => `'${value.replace(/'/g, "''")}'`;
const likeLiteral = (value, prefix, suffix) =>
  textLiteral(prefix + value.replace(/\\/g, "\\\\").replace(/%/g, "\\%").replace(/_/g, "\\_") + suffix);

function literal(raw, cat) {
  const value = raw.trim();
  if (!value) throw new Error("valeur manquante");
  if (cat === "number") {
    const normalized = value.replace(/,/g, ".").replace(/ /g, "");
    if (!NUMBER_VALUE.test(normalized)) throw new Error(`« ${value} » n'est pas un nombre`);
    return normalized;
  }
  if (cat === "boolean") {
    const lowered = value.toLowerCase();
    if (TRUE.has(lowered)) return "TRUE";
    if (FALSE.has(lowered)) return "FALSE";
    throw new Error(`« ${value} » n'est pas une valeur oui/non`);
  }
  return textLiteral(value);
}

// Valeurs d'une liste : séparées par « ; » si la saisie en contient, sinon par « , ».
export function splitList(value) {
  const separator = value.includes(";") ? ";" : ",";
  return value.split(separator).map((part) => part.trim()).filter(Boolean);
}

// Clause SQL d'une condition ; lève une Error (message en français) si elle est incomplète ou invalide.
export function buildCondition(column, pgType, operator, value = "") {
  const cat = category(pgType);
  if (!(OPERATORS_BY_CATEGORY[cat] || []).includes(operator)) {
    throw new Error(`opérateur « ${OPERATORS[operator] || operator} » impossible pour cet attribut`);
  }
  const col = quoteIdentifier(column);
  if (operator === "null") return `${col} IS NULL`;
  if (operator === "notnull") return `${col} IS NOT NULL`;
  const text = String(value || "").trim();
  if (!text) throw new Error("valeur manquante");
  if (operator === "contains") return `${col}::text ILIKE ${likeLiteral(text, "%", "%")}`;
  if (operator === "starts") return `${col}::text ILIKE ${likeLiteral(text, "", "%")}`;
  if (operator === "in") {
    const items = splitList(text);
    if (!items.length) throw new Error("liste vide");
    return `${col} IN (${items.map((item) => literal(item, cat)).join(", ")})`;
  }
  return `${col} ${SQL_COMPARISON[operator]} ${literal(text, cat)}`;
}

export const MATCHES = { and: "toutes les conditions (ET)", or: "au moins une condition (OU)" };

export function combineConditions(clauses, match = "and") {
  if (!(match in MATCHES)) throw new Error(`combinaison « ${match} » inconnue`);
  const kept = clauses.filter(Boolean);
  if (!kept.length) return null;
  if (kept.length === 1) return kept[0];
  return kept.map((c) => `(${c})`).join(match === "or" ? " OR " : " AND ");
}

export const isGroup = (item) => Boolean(item) && typeof item === "object" && Array.isArray(item.items);

export const countConditions = (items) =>
  (items || []).reduce((n, item) => n + (isGroup(item) ? countConditions(item.items) : 1), 0);

export function mergeFilters(spatial, attribute) {
  if (spatial && attribute) return `(${spatial}) AND (${attribute})`;
  return spatial || attribute || null;
}

// Clause d'une liste de conditions et de groupes (types : { colonne: type_pg }). Un groupe vide est ignoré ; un
// groupe d'une seule condition vaut cette condition. Lève une Error au premier problème, colonne en tête du message.
export function conditionsSql(conditions, attributeTypes, match = "and") {
  const clauses = [];
  for (const item of conditions) {
    if (isGroup(item)) {
      clauses.push(conditionsSql(item.items, attributeTypes, item.match || "and"));
      continue;
    }
    const column = item.column || "";
    if (!(column in attributeTypes)) throw new Error(`colonne « ${column} » inconnue`);
    try {
      clauses.push(buildCondition(column, attributeTypes[column], item.op || "", item.value || ""));
    } catch (error) {
      throw new Error(`${column} : ${error.message}`);
    }
  }
  return combineConditions(clauses, match);
}
