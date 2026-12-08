<script setup lang="ts">
import cytoscape, { type Core, type ElementDefinition } from 'cytoscape'
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import type { GraphEdge, GraphNode } from '../api'

const props = withDefaults(
  defineProps<{
    nodes: GraphNode[]
    edges: GraphEdge[]
    focusId?: string
    showCandidates?: boolean
  }>(),
  { focusId: '', showCandidates: false },
)

const emit = defineEmits<{
  select: [id: string | null]
}>()

const container = ref<HTMLDivElement | null>(null)
let cy: Core | null = null
let observer: ResizeObserver | null = null

const COLORS: Record<string, string> = {
  天府文化区域: '#3f4a44',
  蜀道线路: '#2f6b5f',
  线路节点: '#b98a3b',
  非遗项目: '#8b3a2f',
  子项: '#c4735f',
  传承人: '#4a5d8a',
  类别: '#8a7a5c',
  批次: '#9a8f7d',
  地区: '#6e8b84',
  保护单位: '#a08a6a',
}

const LINE_COLORS: Record<string, string> = {
  金牛道: '#8b3a2f',
  米仓道: '#2f6b5f',
  阴平道: '#4a5d8a',
  荔枝道: '#a06b2d',
}

const style: cytoscape.Stylesheet[] = [
  {
    selector: 'node',
    style: {
      'background-color': '#b98a3b',
      label: 'data(label)',
      width: 'mapData(size, 6, 40)',
      height: 'mapData(size, 6, 40)',
      'font-size': 10,
      'font-family': '"PingFang SC", "Microsoft YaHei", sans-serif',
      color: '#3a332a',
      'text-valign': 'bottom',
      'text-margin-y': 4,
      'text-wrap': 'wrap',
      'text-max-width': 96,
      'border-width': 1,
      'border-color': '#fffdf8',
      'overlay-opacity': 0,
    },
  },
  ...Object.entries(COLORS).map(([type, color]) => ({
    selector: `node[type = "${type}"]`,
    style: { 'background-color': color },
  })),
  {
    selector: 'node[type = "天府文化区域"]',
    style: { shape: 'round-rectangle', 'font-size': 13, 'font-weight': 700 },
  },
  {
    selector: 'node[type = "蜀道线路"]',
    style: { shape: 'hexagon', 'font-size': 12, 'font-weight': 700 },
  },
  {
    selector: 'edge',
    style: {
      width: 1,
      'line-color': '#cfc5b4',
      'target-arrow-shape': 'none',
      'curve-style': 'bezier',
      opacity: 0.72,
      'overlay-opacity': 0,
    },
  },
  ...Object.entries(LINE_COLORS).map(([line, color]) => ({
    selector: `edge[line = "${line}"]`,
    style: { 'line-color': color },
  })),
  {
    selector: 'edge[relationClass = "candidate"]',
    style: {
      'line-style': 'dashed',
      'line-color': '#b98a3b',
      opacity: 0.55,
    },
  },
  {
    selector: 'node.focused',
    style: {
      'border-width': 4,
      'border-color': '#241f19',
      'font-weight': 700,
      'z-index': 999,
    },
  },
]

const elements = (): ElementDefinition[] => {
  const nodes: ElementDefinition[] = props.nodes.map((node) => ({
    data: {
      id: node.id,
      label: node.label,
      type: node.type,
      size: node.size,
      level: node.level,
    },
  }))
  const edges: ElementDefinition[] = props.edges
    .filter((edge) => props.showCandidates || edge.relationClass !== 'candidate')
    .map((edge) => ({
      data: {
        id: edge.id,
        source: edge.source,
        target: edge.target,
        label: edge.label,
        relationClass: edge.relationClass,
        line: edge.line,
      },
    }))
  return [...nodes, ...edges]
}

const layoutFor = (count: number) => {
  if (count > 220) {
    return {
      name: 'cose',
      animate: false,
      randomize: true,
      fit: true,
      padding: 30,
      nodeRepulsion: 9000,
      idealEdgeLength: 90,
      numIter: 260,
    }
  }
  return {
    name: 'breadthfirst',
    directed: false,
    spacingFactor: 1.15,
    padding: 30,
    animate: false,
  }
}

const sync = () => {
  if (!cy) return
  cy.elements().remove()
  cy.add(elements())
  cy.layout(layoutFor(props.nodes.length) as cytoscape.LayoutOptions).run()
  if (props.focusId) {
    const target = cy.$id(props.focusId)
    if (target.length) {
      target.addClass('focused')
      cy.animate({ center: { eles: target }, zoom: 1.25 }, { duration: 320 })
    }
  }
}

const focusNode = (id: string) => {
  if (!cy) return
  const target = cy.$id(id)
  if (!target.length) return
  cy.elements().removeClass('focused')
  target.addClass('focused')
  cy.animate({ center: { eles: target }, zoom: 1.25 }, { duration: 320 })
}

const fit = () => cy?.fit(undefined, 30)
const zoomIn = () => {
  if (!cy) return
  cy.zoom({ level: cy.zoom() * 1.25, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } })
}
const zoomOut = () => {
  if (!cy) return
  cy.zoom({ level: cy.zoom() / 1.25, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } })
}

defineExpose({ fit, zoomIn, zoomOut, focusNode })

onMounted(async () => {
  await nextTick()
  if (!container.value) return
  cy = cytoscape({
    container: container.value,
    elements: [],
    style,
    layout: { name: 'preset' },
    wheelSensitivity: 0.2,
    minZoom: 0.15,
    maxZoom: 3,
  })
  cy.on('tap', 'node', (event) => emit('select', event.target.id()))
  cy.on('tap', (event) => {
    if (event.target === cy) emit('select', null)
  })
  observer = new ResizeObserver(() => cy?.resize())
  observer.observe(container.value)
  sync()
})

watch(
  () => [props.nodes, props.edges, props.showCandidates],
  () => sync(),
)

watch(
  () => props.focusId,
  (id) => {
    if (id) focusNode(id)
  },
)

onBeforeUnmount(() => {
  observer?.disconnect()
  cy?.destroy()
  cy = null
})
</script>

<template>
  <div ref="container" class="graph-canvas" />
</template>
