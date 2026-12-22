import type { BlockEnum, Edge, Node } from '../types'
import type { SchematicDirection } from './types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogDescription, DialogHeaderCloseButton, DialogTitle } from '@langgenius/dify-ui/dialog'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { Fragment, memo, useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useEdges, useNodes } from 'reactflow'
import BlockIcon from '../block-icon'
import { selectWorkflowNode } from '../utils/node-navigation'
import { getSchematicCopy } from './copy'
import { buildScopeBreadcrumbs, projectWorkflowScope } from './graph-projection'
import { computeSchematicLayout } from './grid-layout'
import SchematicCanvas from './schematic-canvas'

type SchematicOverviewContentProps = {
  onRequestClose: () => void
}

const SchematicOverviewContent = ({ onRequestClose }: SchematicOverviewContentProps) => {
  const { t, i18n } = useTranslation(['workflow'])
  const rawNodes = useNodes() as Node[]
  const rawEdges = useEdges() as Edge[]

  const [scopeId, setScopeId] = useState<string | null>(null)
  const [direction, setDirection] = useState<SchematicDirection>('LR')

  const copy = useMemo(() => getSchematicCopy(i18n.language), [i18n.language])

  const resolveBlockTitle = useCallback(
    (type: BlockEnum) => {
      const translated = t(($) => $[`blocks.${type}`], { ns: 'workflow' })
      return translated || type
    },
    [t],
  )

  const scopeGraph = useMemo(
    () => projectWorkflowScope(rawNodes, rawEdges, scopeId, copy, resolveBlockTitle),
    [rawNodes, rawEdges, scopeId, copy, resolveBlockTitle],
  )

  const breadcrumbs = useMemo(
    () => buildScopeBreadcrumbs(rawNodes, scopeId, copy, resolveBlockTitle),
    [rawNodes, scopeId, copy, resolveBlockTitle],
  )

  const layout = useMemo(
    () => computeSchematicLayout(scopeGraph, direction),
    [scopeGraph, direction],
  )

  const handleEnterContainer = useCallback((containerId: string) => {
    setScopeId(containerId)
  }, [])

  const handleNavigateBack = useCallback(() => {
    if (breadcrumbs.length <= 1) {
      setScopeId(null)
      return
    }
    const parent = breadcrumbs[breadcrumbs.length - 2]
    setScopeId(parent?.id ?? null)
  }, [breadcrumbs])

  const handleLocateNode = useCallback(
    (nodeId: string) => {
      onRequestClose()
      selectWorkflowNode(nodeId, true)
    },
    [onRequestClose],
  )

  const viewKey = `${scopeId ?? 'root'}-${direction}`

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Header toolbar */}
      <div className="relative flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-divider-subtle bg-components-panel-bg px-5 py-3.5 pe-14">
        <div className="flex min-w-0 items-center gap-3">
          <div className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-state-accent-active text-text-accent">
            <span aria-hidden className="i-ri-flow-chart size-4.5" />
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <DialogTitle>{copy.modalTitle}</DialogTitle>
              <span className="rounded-md bg-background-default-subtle px-1.5 py-0.5 text-[11px] font-medium text-text-tertiary">
                {copy.nodesCount(scopeGraph.nodes.length)} ·{' '}
                {copy.edgesCount(scopeGraph.edges.length)}
                {scopeGraph.containerCount > 0 &&
                  ` · ${copy.containersCount(scopeGraph.containerCount)}`}
              </span>
            </div>
            <DialogDescription>{copy.modalSubtitle}</DialogDescription>
          </div>
        </div>

        {/* Right controls: orientation toggle */}
        <div className="flex shrink-0 items-center gap-2">
          <div
            role="group"
            aria-label={copy.directionHorizontal}
            className="flex items-center rounded-lg border border-divider-subtle bg-background-default-subtle p-0.5"
          >
            <Tooltip>
              <TooltipTrigger
                render={
                  <button
                    type="button"
                    aria-pressed={direction === 'LR'}
                    onClick={() => setDirection('LR')}
                    className={cn(
                      'flex h-6 items-center gap-1 rounded-md px-2 text-xs font-medium outline-state-accent-solid focus-visible:outline-2',
                      direction === 'LR'
                        ? 'bg-components-panel-bg text-text-primary shadow-xs'
                        : 'text-text-tertiary hover:text-text-secondary',
                    )}
                  >
                    <span aria-hidden className="i-ri-layout-column-line size-3.5" />
                    <span>{copy.directionHorizontal}</span>
                  </button>
                }
              />
              <TooltipContent side="bottom">{copy.directionHorizontal}</TooltipContent>
            </Tooltip>
            <Tooltip>
              <TooltipTrigger
                render={
                  <button
                    type="button"
                    aria-pressed={direction === 'TB'}
                    onClick={() => setDirection('TB')}
                    className={cn(
                      'flex h-6 items-center gap-1 rounded-md px-2 text-xs font-medium outline-state-accent-solid focus-visible:outline-2',
                      direction === 'TB'
                        ? 'bg-components-panel-bg text-text-primary shadow-xs'
                        : 'text-text-tertiary hover:text-text-secondary',
                    )}
                  >
                    <span aria-hidden className="i-ri-layout-row-line size-3.5" />
                    <span>{copy.directionVertical}</span>
                  </button>
                }
              />
              <TooltipContent side="bottom">{copy.directionVertical}</TooltipContent>
            </Tooltip>
          </div>
        </div>

        <DialogHeaderCloseButton aria-label={copy.close} />
      </div>

      {/* Container drill-down breadcrumb bar */}
      {scopeId !== null && (
        <div className="flex shrink-0 items-center justify-between gap-3 border-b border-divider-subtle bg-background-default-subtle px-5 py-2">
          <div className="flex min-w-0 items-center gap-2">
            <Button size="sm" variant="secondary" onClick={handleNavigateBack}>
              <span aria-hidden className="i-ri-arrow-left-line size-3.5" />
              {copy.backToParent}
            </Button>

            <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-1 text-xs">
              {breadcrumbs.map((crumb, index) => {
                const isLast = index === breadcrumbs.length - 1
                return (
                  <Fragment key={crumb.id ?? 'root'}>
                    {index > 0 && (
                      <span
                        aria-hidden
                        className="i-ri-arrow-right-s-line size-3.5 shrink-0 text-text-quaternary"
                      />
                    )}
                    {isLast ? (
                      <span className="flex min-w-0 items-center gap-1.5 font-semibold text-text-primary">
                        {crumb.type && (
                          <BlockIcon type={crumb.type} size="xs" className="shrink-0" />
                        )}
                        <span className="truncate" title={crumb.title}>
                          {crumb.title}
                        </span>
                      </span>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setScopeId(crumb.id)}
                        className="flex max-w-40 items-center gap-1 truncate rounded-md px-1.5 py-0.5 text-text-tertiary outline-state-accent-solid hover:bg-state-base-hover hover:text-text-primary focus-visible:outline-2"
                        title={crumb.title}
                      >
                        {crumb.type && (
                          <BlockIcon type={crumb.type} size="xs" className="shrink-0" />
                        )}
                        <span className="truncate">{crumb.title}</span>
                      </button>
                    )}
                  </Fragment>
                )
              })}
            </nav>
          </div>

          <Button size="sm" variant="ghost-accent" onClick={() => handleLocateNode(scopeId)}>
            <span aria-hidden className="i-ri-focus-3-line size-3.5" />
            {copy.locateOnCanvas}
          </Button>
        </div>
      )}

      {/* Main schematic grid canvas or empty state */}
      {layout.nodes.length > 0 ? (
        <SchematicCanvas
          viewKey={viewKey}
          layout={layout}
          rawNodes={rawNodes}
          rawEdges={rawEdges}
          copy={copy}
          resolveBlockTitle={resolveBlockTitle}
          onEnterContainer={handleEnterContainer}
          onLocateNode={handleLocateNode}
        />
      ) : (
        <div className="flex min-h-0 flex-1 flex-col items-center justify-center gap-2 bg-workflow-canvas-workflow-bg px-6 text-center">
          <div className="flex size-12 items-center justify-center rounded-2xl border border-divider-subtle bg-components-panel-bg text-text-tertiary shadow-xs">
            <span aria-hidden className="i-ri-flow-chart size-6" />
          </div>
          <div className="text-sm font-semibold text-text-primary">{copy.emptyTitle}</div>
          <div className="max-w-sm text-xs text-text-tertiary">
            {scopeId ? copy.emptyContainerDescription : copy.emptyDescription}
          </div>
        </div>
      )}
    </div>
  )
}

export default memo(SchematicOverviewContent)
