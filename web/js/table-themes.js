// Classement des tables d'un produit par thème (BD TOPO® : Administratif, Bâti, Transport...).
// Le service d'extraction ne donne pas de thème pour une table : le classement vient de
// gpf_extraction/resources/table_themes.json, partagé avec le plugin QGIS (gpf_extraction/core/table_themes.py,
// mêmes cas de test). Une table que ce fichier ne connaît pas (nouvelle table du produit) va dans le groupe
// « Autres » : elle reste proposée.
import CATALOG from "../../gpf_extraction/resources/table_themes.json" with { type: "json" };

export { CATALOG };

const normalize = (text) => String(text || "").toUpperCase().replace(/[^A-Z0-9]/g, "");

// Entrée du classement qui s'applique à ce produit (nom ou titre), ou null.
export function productEntry(product, catalog = CATALOG) {
  const name = normalize(product);
  if (!name) return null;
  return (catalog.products || []).find((entry) => (entry.match || []).some((token) => name.includes(normalize(token)))) || null;
}

// Tables regroupées par thème : [[thème, [tables]]] dans l'ordre des thèmes du fichier, tables dans l'ordre reçu,
// thèmes vides omis, tables inconnues dans « Autres » (en dernier). null si aucun classement ne s'applique.
export function groupTables(tableNames, product, catalog = CATALOG) {
  const entry = productEntry(product, catalog);
  if (!entry) return null;
  const names = [...tableNames];
  const themeOf = new Map();
  for (const theme of entry.themes || []) {
    for (const table of theme.tables || []) if (!themeOf.has(table)) themeOf.set(table, theme.name);
  }
  const groups = [];
  for (const theme of entry.themes || []) {
    const members = names.filter((n) => themeOf.get(n) === theme.name);
    if (members.length) groups.push([theme.name, members]);
  }
  const others = names.filter((n) => !themeOf.has(n));
  if (others.length) groups.push([entry.other || "Autres", others]);
  return groups;
}
