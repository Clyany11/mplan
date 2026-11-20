// Non-destructive repair for RP28-RP31 MOUNTS relations in an existing database.
// Safe to rerun for a graph with unique Platform.id and Equipment.id.
// Does not delete data or overwrite existing quantity values.
UNWIND [
  {pid:'RP28', eid:'RM37', qty:24},
  {pid:'RP28', eid:'RM43', qty:24},
  {pid:'RP28', eid:'RM39', qty:12},
  {pid:'RP29', eid:'RM41', qty:16},
  {pid:'RP29', eid:'RM42', qty:12},
  {pid:'RP29', eid:'RM32', qty:12},
  {pid:'RP30', eid:'RM36', qty:24},
  {pid:'RP30', eid:'RM38', qty:12},
  {pid:'RP30', eid:'RM39', qty:8},
  {pid:'RP31', eid:'RM37', qty:24},
  {pid:'RP31', eid:'RM43', qty:32},
  {pid:'RP31', eid:'RM39', qty:12}
] AS item
MATCH (p:Platform {id:item.pid})
MATCH (e:Equipment {id:item.eid})
MERGE (p)-[r:MOUNTS]->(e)
ON CREATE SET r.quantity = item.qty
RETURN count(r) AS matched_mounts;
