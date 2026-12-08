export interface GraphNode {
  id: string
  label: string
  type: string
  level: string
  category: string
  city: string
  county: string
  hasContent: boolean
  size: number
}

export interface GraphEdge {
  id: string
  source: string
  target: string
  label: string
  relation: string
  relationClass: string
  line: string
}

export interface Overview {
  layer: 'line' | 'project' | 'region'
  line: string
  nodes: GraphNode[]
  edges: GraphEdge[]
}

export interface Relation {
  edge_id: string
  relation: string
  relation_class: string
  direction: 'in' | 'out'
  other_id: string
  other_name: string
  other_type: string
  source_url: string
  evidence: string
}

export interface NodeDetail extends GraphNode {
  attributes: Record<string, unknown>
  relations: Relation[]
}

export interface Stats {
  nodes: number
  edges: number
  projects: number
  corridor_projects: number
  items: number
  inheritors: number
  line_nodes: number
  cities: number
  levels: Record<string, number>
  types: Record<string, number>
}

export interface Citation {
  label: string
  entity_id: string
  entity_type: string
  name: string
  source_file: string
  source_field: string
  source_url: string
  evidence: string
  kind: 'graph' | 'text'
}

export interface ChatAnswer {
  question: string
  answer: string
  explanation: string
  question_type: string
  generator: 'template' | 'llm'
  refused: boolean
  verified: boolean
  confidence: number
  latency_ms: number
  evidence_entities: string[]
  citations: Citation[]
  evidence: Array<{
    text: string
    source: string
    kind: string
    score: number
    doc_id: string
    para_id: string
  }>
}

const BASE = import.meta.env.VITE_API_BASE ?? ''

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  if (!response.ok) {
    const text = await response.text()
    throw new Error(text || `请求失败：${response.status}`)
  }
  return response.json() as Promise<T>
}

export const api = {
  stats: () => request<Stats>('/api/stats'),
  overview: (layer: string, line = '') =>
    request<Overview>(`/api/graph/overview?layer=${encodeURIComponent(layer)}&line=${encodeURIComponent(line)}`),
  node: (id: string) => request<NodeDetail>(`/api/graph/node/${encodeURIComponent(id)}`),
  neighbors: (id: string, depth = 1, limit = 60) =>
    request<{ nodes: GraphNode[]; edges: GraphEdge[] }>(
      `/api/graph/neighbors/${encodeURIComponent(id)}?depth=${depth}&limit=${limit}`,
    ),
  search: (query: string, limit = 12) =>
    request<{ query: string; results: GraphNode[] }>(
      `/api/search?q=${encodeURIComponent(query)}&limit=${limit}`,
    ),
  chat: (question: string) =>
    request<ChatAnswer>('/api/chat', {
      method: 'POST',
      body: JSON.stringify({ question }),
    }),
}
