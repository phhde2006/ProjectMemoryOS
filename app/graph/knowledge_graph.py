"""知识关系图谱引擎（KnowledgeGraphEngine，L4 知识网络层）。

基于 SQLite 权威表动态构建多实体知识网络：
- 节点类型：knowledge / project / memory / source
- 边类型：7 类有依据知识关系（RELATED_TO / DEPENDS_ON / PART_OF / CONTRADICTS / SUPPORTS /
  DERIVED_FROM / APPLIED_IN）+ 归属/来源边（DERIVED_FROM / APPLIED_IN）
- 支持子图邻域查询、最短路径查找、图谱健康诊断、Mermaid 与 Obsidian Knowledge-Map 渲染。
"""

from __future__ import annotations

from collections import Counter, deque
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.storage.database import DatabaseManager


class GraphNode(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    entity_type: str  # knowledge | project | memory | source
    label: str
    subtitle: str = ""
    category: str = ""
    status: str = ""
    confidence: float = 0.7
    degree: int = 0
    vault_path: str = ""


class GraphEdge(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    source_id: str
    target_id: str
    relation_type: str
    evidence: str = ""
    confidence: float = 0.7


class GraphHealthReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    total_nodes: int = 0
    total_edges: int = 0
    nodes_by_type: dict[str, int] = Field(default_factory=dict)
    edges_by_type: dict[str, int] = Field(default_factory=dict)
    isolated_knowledge_ids: list[str] = Field(default_factory=list)
    open_conflict_count: int = 0
    top_hubs: list[dict[str, Any]] = Field(default_factory=list)


class GraphSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)
    health: GraphHealthReport


class KnowledgeGraphEngine:
    """只读聚合查询并分析个人知识网络图谱。"""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    def build_graph(
        self,
        *,
        center_id: str | None = None,
        depth: int = 2,
        relation_types: list[str] | None = None,
        include_projects: bool = True,
        include_memories: bool = True,
        include_sources: bool = False,
        max_nodes: int = 200,
    ) -> GraphSnapshot:
        rel_filter = {r.strip().upper() for r in (relation_types or []) if r.strip()}
        raw_nodes: dict[str, GraphNode] = {}
        raw_edges: list[GraphEdge] = []
        open_conflict_count = 0

        with self._db.read_connection() as conn:
            tables = {
                r["name"]
                for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }

            # 1. Knowledge 节点
            for r in conn.execute("SELECT * FROM knowledge ORDER BY updated_at DESC LIMIT ?", (max_nodes,)).fetchall():
                keys = set(r.keys())
                raw_nodes[r["id"]] = GraphNode(
                    id=r["id"],
                    entity_type="knowledge",
                    label=r["title"],
                    subtitle=r["knowledge_type"] if "knowledge_type" in keys else "knowledge",
                    category=r["knowledge_type"] if "knowledge_type" in keys else "concept",
                    status=r["validation_status"],
                    confidence=float(r["confidence"]),
                    vault_path=r["vault_note_path"] if "vault_note_path" in keys else "",
                )

            # 2. Knowledge 间 7 类关系边
            for r in conn.execute("SELECT * FROM knowledge_relations").fetchall():
                keys = set(r.keys())
                rtype = str(r["relation_type"] or "RELATED_TO").upper()
                if rel_filter and rtype not in rel_filter:
                    continue
                if r["source_knowledge_id"] in raw_nodes and r["target_knowledge_id"] in raw_nodes:
                    raw_edges.append(
                        GraphEdge(
                            id=r["id"],
                            source_id=r["source_knowledge_id"],
                            target_id=r["target_knowledge_id"],
                            relation_type=rtype,
                            evidence=r["evidence"] if "evidence" in keys else "",
                            confidence=float(r["confidence"]) if "confidence" in keys else 0.7,
                        )
                    )

            # 3. Project 节点 & APPLIED_IN 边
            if include_projects:
                for r in conn.execute("SELECT * FROM projects ORDER BY updated_at DESC LIMIT ?", (max_nodes,)).fetchall():
                    keys = set(r.keys())
                    pid = r["id"]
                    raw_nodes[pid] = GraphNode(
                        id=pid,
                        entity_type="project",
                        label=r["name"],
                        subtitle=r["project_type"],
                        category=r["project_type"],
                        status=r["status"],
                        confidence=1.0,
                        vault_path=r["vault_note_path"] if "vault_note_path" in keys else "",
                    )
                for r in conn.execute(
                    "SELECT id, source_project_id, title FROM knowledge WHERE source_project_id IS NOT NULL"
                ).fetchall():
                    if r["id"] in raw_nodes and r["source_project_id"] in raw_nodes:
                        if not rel_filter or "APPLIED_IN" in rel_filter:
                            raw_edges.append(
                                GraphEdge(
                                    id=f"kp-{r['id']}-{r['source_project_id']}",
                                    source_id=r["id"],
                                    target_id=r["source_project_id"],
                                    relation_type="APPLIED_IN",
                                    evidence=f"知识《{r['title']}》沉淀自或应用于该项目",
                                    confidence=0.9,
                                )
                            )

            # 4. Personal Memory 节点 & 关联边
            if include_memories and "personal_memories" in tables:
                import json

                for r in conn.execute(
                    """
                    SELECT * FROM personal_memories
                    WHERE expiration_status IN ('active', 'expiring_soon')
                    ORDER BY updated_at DESC LIMIT ?
                    """,
                    (max_nodes,),
                ).fetchall():
                    mid = r["memory_id"]
                    label = r["title"] or r["content"][:36]
                    raw_nodes[mid] = GraphNode(
                        id=mid,
                        entity_type="memory",
                        label=label,
                        subtitle=f"{r['category']} · {r['verification_status']}",
                        category=r["category"],
                        status=r["verification_status"],
                        confidence=float(r["confidence"]),
                        vault_path=r["vault_note_path"],
                    )
                    try:
                        rel_mems = json.loads(r["related_memory_ids"] or "[]")
                    except Exception:
                        rel_mems = []
                    for other_id in rel_mems:
                        if other_id != mid and other_id in raw_nodes:
                            if not rel_filter or "RELATED_TO" in rel_filter:
                                raw_edges.append(
                                    GraphEdge(
                                        id=f"mm-{mid}-{other_id}",
                                        source_id=mid,
                                        target_id=other_id,
                                        relation_type="RELATED_TO",
                                        evidence="个人长期记忆显式关联",
                                        confidence=0.85,
                                    )
                                )

            # 5. Source Material 节点 & DERIVED_FROM 边
            if include_sources and "source_materials" in tables:
                for r in conn.execute("SELECT * FROM source_materials ORDER BY created_at DESC LIMIT 80").fetchall():
                    sid = r["id"]
                    raw_nodes[sid] = GraphNode(
                        id=sid,
                        entity_type="source",
                        label=r["title"],
                        subtitle=r["source_type"],
                        category=r["source_type"],
                        status=r["status"],
                        confidence=1.0,
                        vault_path=r["vault_source_path"],
                    )
                for r in conn.execute(
                    "SELECT id, source_material_id, title FROM knowledge WHERE source_material_id IS NOT NULL"
                ).fetchall():
                    if r["id"] in raw_nodes and r["source_material_id"] in raw_nodes:
                        if not rel_filter or "DERIVED_FROM" in rel_filter:
                            raw_edges.append(
                                GraphEdge(
                                    id=f"ks-{r['id']}-{r['source_material_id']}",
                                    source_id=r["id"],
                                    target_id=r["source_material_id"],
                                    relation_type="DERIVED_FROM",
                                    evidence=f"知识《{r['title']}》提取自原始材料",
                                    confidence=1.0,
                                )
                            )

            if "knowledge_conflicts" in tables:
                row = conn.execute("SELECT COUNT(*) AS c FROM knowledge_conflicts WHERE status = 'open'").fetchone()
                open_conflict_count = int(row["c"]) if row else 0

        # 可选：按中心节点与深度裁剪子图
        if center_id and center_id in raw_nodes:
            adj: dict[str, set[str]] = {nid: set() for nid in raw_nodes}
            for e in raw_edges:
                adj.setdefault(e.source_id, set()).add(e.target_id)
                adj.setdefault(e.target_id, set()).add(e.source_id)
            visited: set[str] = {center_id}
            queue: deque[tuple[str, int]] = deque([(center_id, 0)])
            while queue:
                cur, dist = queue.popleft()
                if dist >= max(1, depth):
                    continue
                for nxt in adj.get(cur, ()):
                    if nxt not in visited:
                        visited.add(nxt)
                        queue.append((nxt, dist + 1))
            raw_nodes = {k: v for k, v in raw_nodes.items() if k in visited}
            raw_edges = [e for e in raw_edges if e.source_id in visited and e.target_id in visited]

        # 计算节点度数与健康诊断
        deg: Counter[str] = Counter()
        for e in raw_edges:
            deg[e.source_id] += 1
            deg[e.target_id] += 1

        nodes = [
            node.model_copy(update={"degree": deg.get(node.id, 0)})
            for node in raw_nodes.values()
        ][:max_nodes]
        kept_ids = {n.id for n in nodes}
        edges = [e for e in raw_edges if e.source_id in kept_ids and e.target_id in kept_ids]

        nodes_by_type = dict(Counter(n.entity_type for n in nodes))
        edges_by_type = dict(Counter(e.relation_type for e in edges))
        isolated_knowledge = [n.id for n in nodes if n.entity_type == "knowledge" and n.degree == 0]
        hubs = [
            {"id": n.id, "label": n.label, "entity_type": n.entity_type, "degree": n.degree}
            for n in sorted(nodes, key=lambda x: x.degree, reverse=True)[:10]
            if n.degree > 0
        ]

        health = GraphHealthReport(
            total_nodes=len(nodes),
            total_edges=len(edges),
            nodes_by_type=nodes_by_type,
            edges_by_type=edges_by_type,
            isolated_knowledge_ids=isolated_knowledge[:50],
            open_conflict_count=open_conflict_count,
            top_hubs=hubs,
        )
        return GraphSnapshot(nodes=nodes, edges=edges, health=health)

    def find_shortest_path(self, source_id: str, target_id: str) -> list[str]:
        if source_id == target_id:
            return [source_id]
        snap = self.build_graph(include_projects=True, include_memories=True, include_sources=True, max_nodes=1000)
        adj: dict[str, set[str]] = {}
        for e in snap.edges:
            adj.setdefault(e.source_id, set()).add(e.target_id)
            adj.setdefault(e.target_id, set()).add(e.source_id)
        if source_id not in adj or target_id not in adj:
            return []
        queue: deque[list[str]] = deque([[source_id]])
        visited = {source_id}
        while queue:
            path = queue.popleft()
            last = path[-1]
            for nxt in adj.get(last, ()):
                if nxt == target_id:
                    return [*path, nxt]
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append([*path, nxt])
        return []

    @staticmethod
    def render_mermaid(snapshot: GraphSnapshot, *, max_edges: int = 60) -> str:
        lines = ["flowchart LR"]
        id_map = {n.id: f"N{idx}" for idx, n in enumerate(snapshot.nodes)}
        for n in snapshot.nodes:
            safe_label = n.label.replace('"', "'")[:36]
            lines.append(f'    {id_map[n.id]}["{n.entity_type}: {safe_label}"]')
        for e in snapshot.edges[:max_edges]:
            if e.source_id in id_map and e.target_id in id_map:
                lines.append(f"    {id_map[e.source_id]} -->|{e.relation_type}| {id_map[e.target_id]}")
        return "\n".join(lines)
