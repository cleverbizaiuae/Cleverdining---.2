/** The table's own name without a leading "Table", for places that already say "Table". */
export const shortTableName = (name?: string | null): string => String(name ?? "").trim().replace(/^table\s+(?=\S)/i, "") || "–";

/** "Table 1" whether the restaurant named the table "1" or "Table 1". */
export const tableLabel = (name?: string | null): string => `Table ${shortTableName(name)}`;
