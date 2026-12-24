import type { Node } from '../types'
import type { LayoutResult } from '../utils/elk-layout'
import { produce } from 'immer'
import {
  CUSTOM_NODE,
  NODE_LAYOUT_HORIZONTAL_PADDING,
  NODE_LAYOUT_VERTICAL_PADDING,
} from '../constants'
import { CUSTOM_NOTE_NODE } from '../note-node/constants'
import { BlockEnum } from '../types'

type ContainerSizeChange = {
  width: number
  height: number
}

type LayerInfo = {
  minY: number
  maxHeight: number
}

export const getLayoutContainerNodes = (nodes: Node[]) => {
  return nodes.filter(
    (node) =>
      (node.data.type === BlockEnum.Loop || node.data.type === BlockEnum.Iteration) &&
      !node.parentId &&
      node.type === CUSTOM_NODE,
  )
}

export const getContainerSizeChanges = (
  parentNodes: Node[],
  childLayoutsMap: Record<string, LayoutResult>,
) => {
  return parentNodes.reduce<Record<string, ContainerSizeChange>>((acc, parentNode) => {
    const childLayout = childLayoutsMap[parentNode.id]
    if (!childLayout || !childLayout.nodes.size) return acc

    const requiredWidth =
      childLayout.bounds.maxX - childLayout.bounds.minX + NODE_LAYOUT_HORIZONTAL_PADDING * 2
    const requiredHeight =
      childLayout.bounds.maxY - childLayout.bounds.minY + NODE_LAYOUT_VERTICAL_PADDING * 2

    acc[parentNode.id] = {
      width: Math.max(parentNode.width || 0, requiredWidth),
      height: Math.max(parentNode.height || 0, requiredHeight),
    }
    return acc
  }, {})
}

export const applyContainerSizeChanges = (
  nodes: Node[],
  containerSizeChanges: Record<string, ContainerSizeChange>,
) =>
  produce(nodes, (draft) => {
    draft.forEach((node) => {
      const nextSize = containerSizeChanges[node.id]
      if (
        (node.data.type === BlockEnum.Loop || node.data.type === BlockEnum.Iteration) &&
        nextSize
      ) {
        node.width = nextSize.width
        node.height = nextSize.height
        node.data.width = nextSize.width
        node.data.height = nextSize.height
      }
    })
  })

export const createLayerMap = (layout: LayoutResult) => {
  return Array.from(layout.nodes.values()).reduce<Map<number, LayerInfo>>((acc, layoutInfo) => {
    if (layoutInfo.layer === undefined) return acc

    const existing = acc.get(layoutInfo.layer)
    acc.set(layoutInfo.layer, {
      minY: existing ? Math.min(existing.minY, layoutInfo.y) : layoutInfo.y,
      maxHeight: existing ? Math.max(existing.maxHeight, layoutInfo.height) : layoutInfo.height,
    })
    return acc
  }, new Map<number, LayerInfo>())
}

const getAlignedYPosition = (
  layoutInfo: LayoutResult['nodes'] extends Map<string, infer T> ? T : never,
  layerMap: Map<number, LayerInfo>,
) => {
  if (layoutInfo.layer === undefined) return layoutInfo.y

  const layerInfo = layerMap.get(layoutInfo.layer)
  if (!layerInfo) return layoutInfo.y

  return layerInfo.minY + layerInfo.maxHeight / 2 - layoutInfo.height / 2
}

const NOTE_CLEARANCE = 32
const DEFAULT_NOTE_WIDTH = 240
const DEFAULT_NOTE_HEIGHT = 88
const DEFAULT_BLOCK_WIDTH = 244
const DEFAULT_BLOCK_HEIGHT = 100

type Box = {
  x: number
  y: number
  width: number
  height: number
}

const nodeBox = (node: Node, fallbackWidth: number, fallbackHeight: number): Box => ({
  x: node.position.x,
  y: node.position.y,
  width: Number(node.width ?? node.data.width ?? fallbackWidth) || fallbackWidth,
  height: Number(node.height ?? node.data.height ?? fallbackHeight) || fallbackHeight,
})

const boxesOverlap = (a: Box, b: Box, gap = NOTE_CLEARANCE) =>
  a.x < b.x + b.width + gap &&
  a.x + a.width + gap > b.x &&
  a.y < b.y + b.height + gap &&
  a.y + a.height + gap > b.y

const findNearestAnchor = (note: Node, candidates: Node[]): Node | undefined => {
  const noteRect = nodeBox(note, DEFAULT_NOTE_WIDTH, DEFAULT_NOTE_HEIGHT)
  const noteCx = noteRect.x + noteRect.width / 2
  const noteCy = noteRect.y + noteRect.height / 2
  let best: Node | undefined
  let bestDist = Infinity
  for (const candidate of candidates) {
    const rect = nodeBox(candidate, DEFAULT_BLOCK_WIDTH, DEFAULT_BLOCK_HEIGHT)
    const dx = noteCx - (rect.x + rect.width / 2)
    const dy = noteCy - (rect.y + rect.height / 2)
    const dist = dx * dx + dy * dy
    if (dist < bestDist) {
      bestDist = dist
      best = candidate
    }
  }
  return best
}

export const applyLayoutToNodes = ({
  nodes,
  layout,
  parentNodes,
  childLayoutsMap,
}: {
  nodes: Node[]
  layout: LayoutResult
  parentNodes: Node[]
  childLayoutsMap: Record<string, LayoutResult>
}) => {
  const layerMap = createLayerMap(layout)
  const topBlocksBefore = nodes.filter((n) => !n.parentId && n.type === CUSTOM_NODE)
  const noteAnchors = new Map<string, { anchorId: string; dx: number; dy: number }>()
  for (const node of nodes) {
    if (!node.parentId && node.type === CUSTOM_NOTE_NODE) {
      const anchor = findNearestAnchor(node, topBlocksBefore)
      if (anchor) {
        noteAnchors.set(node.id, {
          anchorId: anchor.id,
          dx: node.position.x - anchor.position.x,
          dy: node.position.y - anchor.position.y,
        })
      }
    }
  }

  return produce(nodes, (draft) => {
    draft.forEach((node) => {
      if (!node.parentId && node.type === CUSTOM_NODE) {
        const layoutInfo = layout.nodes.get(node.id)
        if (!layoutInfo) return

        node.position = {
          x: layoutInfo.x,
          y: getAlignedYPosition(layoutInfo, layerMap),
        }
      }
    })

    parentNodes.forEach((parentNode) => {
      const childLayout = childLayoutsMap[parentNode.id]
      if (!childLayout) return

      draft
        .filter((node) => node.parentId === parentNode.id)
        .forEach((childNode) => {
          const layoutInfo = childLayout.nodes.get(childNode.id)
          if (!layoutInfo) return

          childNode.position = {
            x: NODE_LAYOUT_HORIZONTAL_PADDING + (layoutInfo.x - childLayout.bounds.minX),
            y: NODE_LAYOUT_VERTICAL_PADDING + (layoutInfo.y - childLayout.bounds.minY),
          }
        })
    })

    const occupied: Box[] = draft
      .filter((n) => !n.parentId && n.type === CUSTOM_NODE)
      .map((n) => nodeBox(n, DEFAULT_BLOCK_WIDTH, DEFAULT_BLOCK_HEIGHT))
    const byId = new Map(draft.map((n) => [n.id, n]))

    for (const node of draft) {
      if (node.parentId || node.type !== CUSTOM_NOTE_NODE) continue
      const binding = noteAnchors.get(node.id)
      const anchorAfter = binding ? byId.get(binding.anchorId) : undefined
      const box = nodeBox(node, DEFAULT_NOTE_WIDTH, DEFAULT_NOTE_HEIGHT)
      if (anchorAfter && binding) {
        box.x = anchorAfter.position.x + binding.dx
        box.y = anchorAfter.position.y + binding.dy
      }
      // Shift upward above any colliding top-level node or earlier note.
      for (let guard = 0; guard < 16; guard++) {
        const colliding = occupied.find((other) => boxesOverlap(box, other))
        if (!colliding) break
        box.y = colliding.y - box.height - NOTE_CLEARANCE
      }
      node.position = { x: box.x, y: box.y }
      occupied.push(box)
    }
  })
}
