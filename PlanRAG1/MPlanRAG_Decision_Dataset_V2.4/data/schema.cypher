// MPlanRAG V2.4 Neo4j Schema (Single Source of Truth: Topology & Deployment)
// Equipment & loadouts are stored exclusively in MySQL (military_platforms, equipment_catalog, platform_loadout).
// Nodes:
//   :Platform (shared; also labeled :Red or :Blue)
//   :Location (defense_zone / area locations)
// Relationships:
//   (:Platform)-[:DEPLOYED_AT {status, deployment_date}]->(:Location)
//   (:Location)-[:THREAT_ZONE {threat_level, threat_type, description}]->(:Location)
//   (:Location)-[:LOS_BLOCKED {obstruction, severity}]->(:Location)
//   (:Location)-[:SHALLOW_WATER {depth_m, restriction}]->(:Location)

CREATE CONSTRAINT IF NOT EXISTS FOR (p:Platform) REQUIRE p.id IS UNIQUE;
CREATE CONSTRAINT IF NOT EXISTS FOR (loc:Location) REQUIRE loc.id IS UNIQUE;
