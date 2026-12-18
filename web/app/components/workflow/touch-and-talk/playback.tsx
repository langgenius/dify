import type { FragmentOperation } from '@dify/contracts/api/console/apps/types.gen'
import type { XYPosition } from 'reactflow'
import type { Node } from '../types'
import { getBezierPath, Position, useViewport } from 'reactflow'
import { NODE_WIDTH, X_OFFSET } from '../constants'
import { childPosition, containerWidth, creationType } from './fragment'

// Keep transient positions outside React Flow so autosave, collaborators and
// undo never see a partially connected fragment.
export default function Playback({
  operations,
  nodes,
  origin,
}: {
  operations: FragmentOperation[]
  nodes: Node[]
  origin: XYPosition
}) {
  const { x, y, zoom } = useViewport()
  const positions = new Map(
    nodes.map((node) => [
      node.id,
      { ...node.position, title: node.data.title, width: node.width || NODE_WIDTH },
    ]),
  )
  const changed = new Set<string>()
  const removed = new Set(operations.filter((op) => op.kind === 'delete').map((op) => op.id))
  const children = new Map<string, number>()
  for (const node of nodes) {
    const parent = node.parentId && positions.get(node.parentId)
    if (!parent || !node.parentId) continue
    const child = positions.get(node.id)!
    child.x += parent.x
    child.y += parent.y
    if (['loop-start', 'iteration-start'].includes(node.data.type))
      positions.set(`${node.parentId}.start`, child)
    else children.set(node.parentId, (children.get(node.parentId) ?? 0) + 1)
  }
  let nextX = origin.x
  const added = new Map<string, number>()
  for (const op of operations) {
    if (creationType(op.kind, op.node_type) && !positions.has(op.id)) {
      const parent = op.parent && positions.get(op.parent)
      const count = children.get(op.parent ?? '') ?? 0
      const local = childPosition(
        op,
        origin,
        nodes.find((n) => n.id === op.parent),
        count,
        added.get(op.parent ?? '') ?? 0,
      )
      const x = parent ? parent.x + local.x : nextX
      const y = parent ? parent.y + local.y : origin.y
      const width =
        op.node_type === 'loop' || op.node_type === 'iteration'
          ? containerWidth(op.id, operations)
          : NODE_WIDTH
      positions.set(op.id, {
        x,
        y,
        title: op.title || op.tool || (op.node_type || op.kind).toUpperCase(),
        width,
      })
      changed.add(op.id)
      if (op.node_type === 'loop' || op.node_type === 'iteration')
        positions.set(`${op.id}.start`, { x: x + 24, y: y + 68, title: '', width: 40 })
      if (parent && op.parent) {
        children.set(op.parent, count + 1)
        added.set(op.parent, (added.get(op.parent) ?? 0) + 1)
      } else nextX += width + X_OFFSET
    }
  }
  for (const op of operations) {
    const node = positions.get(op.id)
    if ((op.kind === 'input' || op.kind === 'update' || op.kind === 'delete') && node) {
      positions.set(op.id, { ...node, title: op.title || node.title })
      changed.add(op.id)
    }
    const base = op.target ? positions.get(op.target) : origin
    if (op.kind === 'move' && node && base) {
      positions.set(op.id, { ...node, x: base.x + (op.dx ?? 0), y: base.y + (op.dy ?? 0) })
      changed.add(op.id)
    }
  }
  return (
    <div aria-hidden="true" className="pointer-events-none absolute inset-0 overflow-hidden">
      <div
        className="origin-top-left"
        style={{ transform: `translate(${x}px, ${y}px) scale(${zoom})` }}
      >
        <svg className="absolute overflow-visible text-text-accent" width="1" height="1">
          {operations.map((op) => {
            const from = positions.get(op.id)
            const to = positions.get(op.target ?? '')
            if (!['link', 'unlink'].includes(op.kind) || !from || !to) return null
            const [path] = getBezierPath({
              sourceX: from.x + from.width,
              sourceY: from.y + 24,
              targetX: to.x,
              targetY: to.y + 24,
              sourcePosition: Position.Right,
              targetPosition: Position.Left,
            })
            return (
              <path
                key={`${op.kind}-${op.id}-${op.handle}-${op.target}`}
                strokeDasharray={op.kind === 'unlink' ? '5 5' : undefined}
                d={path}
                fill="none"
                stroke="currentColor"
                strokeWidth={2}
              />
            )
          })}
        </svg>
        {Array.from(changed, (id) => {
          const node = positions.get(id)
          return (
            node && (
              <div
                key={id}
                className="absolute flex h-12 items-center gap-2 rounded-2xl border border-text-accent bg-components-panel-bg px-3 text-text-primary shadow-md motion-safe:transition-transform"
                style={{ width: node.width, transform: `translate(${node.x}px, ${node.y}px)` }}
              >
                <span
                  aria-hidden
                  className={
                    removed.has(id)
                      ? 'i-ri-delete-bin-line size-5 shrink-0 text-text-destructive'
                      : 'i-ri-sparkling-2-fill size-5 shrink-0 text-text-accent'
                  }
                />
                <span className="truncate system-sm-semibold">
                  {removed.has(id) ? <del>{node.title}</del> : node.title}
                </span>
              </div>
            )
          )
        })}
      </div>
    </div>
  )
}
