// 蜀道非遗知识图谱 Neo4j 导入脚本
//
// 使用前：
//   1. 生成 nodes.csv 与 edges.csv
//        PYTHONPATH=src python3 -m ichkg graph
//   2. 将 data/processed/graph/nodes.csv、edges.csv 复制到 Neo4j 的 import 目录
//   3. 执行：
//        cypher-shell -u neo4j -p <password> -f kg/neo4j/import.cypher
//
// 说明：
//   - 节点统一使用 :Entity 标签，类型写入 node_type 属性，并按类型追加二级标签；
//   - 关系统一使用 :RELATED 类型，relation 属性保存中文关系名；
//   - relation_class='candidate' 的关系额外加 :CandidateRelation 标签，便于过滤候选关系；
//   - 全部导入语句幂等：重复执行不会产生重复节点或边。

// ---------------------------------------------------------------------------
// 1. 约束与索引
// ---------------------------------------------------------------------------

CREATE CONSTRAINT entity_node_id IF NOT EXISTS
FOR (n:Entity) REQUIRE n.node_id IS UNIQUE;

CREATE INDEX entity_node_type IF NOT EXISTS
FOR (n:Entity) ON (n.node_type);

CREATE INDEX entity_name IF NOT EXISTS
FOR (n:Entity) ON (n.name);

CREATE INDEX entity_full_name IF NOT EXISTS
FOR (n:Entity) ON (n.full_name);

CREATE CONSTRAINT relation_edge_id IF NOT EXISTS
FOR ()-[r:RELATED]-() REQUIRE r.edge_id IS UNIQUE;

// ---------------------------------------------------------------------------
// 2. 导入节点
// ---------------------------------------------------------------------------

LOAD CSV WITH HEADERS FROM 'file:///nodes.csv' AS row
MERGE (n:Entity {node_id: row.node_id})
SET n.node_type = row.node_type,
    n.name = row.name,
    n.full_name = row.full_name,
    n.level = row.level,
    n.category = row.category,
    n.batch = row.batch,
    n.batch_year = row.batch_year,
    n.code = row.code,
    n.province = row.province,
    n.city = row.city,
    n.county = row.county,
    n.latitude = CASE WHEN row.latitude = '' THEN null ELSE toFloat(row.latitude) END,
    n.longitude = CASE WHEN row.longitude = '' THEN null ELSE toFloat(row.longitude) END,
    n.source_quality = row.source_quality,
    n.confidence = row.confidence,
    n.source_url = row.source_url,
    n.has_content = (row.has_content = 'true'),
    n.openkg_id = row.openkg_id,
    n.source_file = row.source_file,
    n.source_id = row.source_id;

// 追加二级标签，便于按类型查询
MATCH (n:Entity)
FOREACH (_ IN CASE WHEN n.node_type = '天府文化区域' THEN [1] ELSE [] END | SET n:TianfuCultureRegion)
FOREACH (_ IN CASE WHEN n.node_type = '蜀道线路' THEN [1] ELSE [] END | SET n:ShudaoLine)
FOREACH (_ IN CASE WHEN n.node_type = '线路节点' THEN [1] ELSE [] END | SET n:LineNode)
FOREACH (_ IN CASE WHEN n.node_type = '非遗项目' THEN [1] ELSE [] END | SET n:ICHProject)
FOREACH (_ IN CASE WHEN n.node_type = '子项' THEN [1] ELSE [] END | SET n:ProjectItem)
FOREACH (_ IN CASE WHEN n.node_type = '传承人' THEN [1] ELSE [] END | SET n:Inheritor)
FOREACH (_ IN CASE WHEN n.node_type = '类别' THEN [1] ELSE [] END | SET n:Category)
FOREACH (_ IN CASE WHEN n.node_type = '批次' THEN [1] ELSE [] END | SET n:Batch)
FOREACH (_ IN CASE WHEN n.node_type = '地区' THEN [1] ELSE [] END | SET n:Region)
FOREACH (_ IN CASE WHEN n.node_type = '保护单位' THEN [1] ELSE [] END | SET n:ProtectionUnit);

// ---------------------------------------------------------------------------
// 3. 导入关系
// ---------------------------------------------------------------------------

LOAD CSV WITH HEADERS FROM 'file:///edges.csv' AS row
MATCH (a:Entity {node_id: row.from_id})
MATCH (b:Entity {node_id: row.to_id})
MERGE (a)-[r:RELATED {edge_id: row.edge_id}]->(b)
SET r.relation = row.relation,
    r.relation_class = row.relation_class,
    r.confidence = CASE WHEN row.confidence = '' THEN null ELSE toFloat(row.confidence) END,
    r.source_file = row.source_file,
    r.source_field = row.source_field,
    r.source_id = row.source_id,
    r.source_url = row.source_url,
    r.evidence = row.evidence,
    r.line = row.line,
    r.distance_km = CASE WHEN row.distance_km = '' THEN null ELSE toFloat(row.distance_km) END;

// 候选关系加独立标签，便于过滤与复核
MATCH ()-[r:RELATED]->() WHERE r.relation_class = 'candidate'
SET r:CandidateRelation;

// ---------------------------------------------------------------------------
// 4. 导入结果核对
// ---------------------------------------------------------------------------

MATCH (n:Entity) RETURN n.node_type AS node_type, count(*) AS nodes ORDER BY nodes DESC;
MATCH ()-[r:RELATED]->() RETURN r.relation AS relation, r.relation_class AS relation_class,
    count(*) AS edges ORDER BY edges DESC;
