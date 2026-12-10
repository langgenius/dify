'use client'

import type { DocumentChunkTreeNode } from './model'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { SpinnerIcon } from '@langgenius/dify-ui/spinner'
import { defaultRangeExtractor, useVirtualizer } from '@tanstack/react-virtual'
import { useAtomValueRawSync, useSetAtom } from 'jotai'
import { useEffect, useEffectEvent, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { chunkTreeLabel, visibleDocumentChunkNodes } from './model'
import {
  documentChunksQueryErrorAtom,
  documentChunksQueryHasNextPageAtom,
  documentChunksQueryIsFetchingNextPageAtom,
  documentChunksQueryIsFetchNextPageErrorAtom,
  documentChunksQueryIsPendingAtom,
  documentDetailChunksAtom,
  documentDetailChunkTreeAtom,
  documentDetailSelectedChunkIdAtom,
  loadNextDocumentChunkPageAtom,
  retryDocumentChunksAtom,
} from './state/content'
import { documentDetailRequestedChunkIdAtom } from './state/inputs'

const VIRTUALIZATION_THRESHOLD = 80
const TREE_ROW_SIZE = 30
const TREE_ROW_INLINE_PADDING = 8
const TREE_DEPTH_INDENT = 16

function AutomaticChunkPageLoader({
  fetchNextPage,
  hasNextPage,
  isFetchingNextPage,
}: {
  fetchNextPage: () => Promise<unknown>
  hasNextPage: boolean
  isFetchingNextPage: boolean
}) {
  const sentinelRef = useRef<HTMLDivElement>(null)
  const handleIntersection = useEffectEvent((entry: IntersectionObserverEntry) => {
    if (entry.isIntersecting && hasNextPage && !isFetchingNextPage) void fetchNextPage()
  })

  useEffect(() => {
    const sentinel = sentinelRef.current
    if (
      !hasNextPage ||
      isFetchingNextPage ||
      !sentinel ||
      typeof IntersectionObserver === 'undefined'
    )
      return

    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry) handleIntersection(entry)
      },
      { rootMargin: '0px 0px 200px 0px' },
    )
    observer.observe(sentinel)
    return () => observer.disconnect()
  }, [hasNextPage, isFetchingNextPage])

  return <div ref={sentinelRef} aria-hidden className="h-px" />
}

type VisibleChunkNode = ReturnType<typeof visibleDocumentChunkNodes>[number]

type ChunkTreeItemProps = {
  item: VisibleChunkNode
  style?: React.CSSProperties
  expanded: boolean
  activeSelectedNodeId?: string
  currentFocusedNodeId?: string
  treeHasFocus: boolean
  hasNextPage: boolean
  onActivate: (node: DocumentChunkTreeNode) => void
}

function ChunkTreeItem({
  item,
  style,
  expanded,
  activeSelectedNodeId,
  currentFocusedNodeId,
  treeHasFocus,
  hasNextPage,
  onActivate,
}: ChunkTreeItemProps) {
  const { depth, node, positionInSet, setSize } = item
  const hasChildren = node.children.length > 0

  return (
    <button
      id={`document-chunk-treeitem-${node.id}`}
      aria-expanded={hasChildren ? expanded : undefined}
      aria-level={depth + 1}
      aria-posinset={positionInSet}
      aria-selected={activeSelectedNodeId === node.id}
      aria-setsize={hasNextPage ? -1 : setSize}
      className={cn(
        'flex h-7 w-full items-center gap-1.5 rounded-lg px-2 text-start system-xs-regular outline-hidden hover:bg-state-base-hover focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
        activeSelectedNodeId === node.id && 'bg-state-accent-hover text-text-accent',
        treeHasFocus &&
          currentFocusedNodeId === node.id &&
          'bg-state-base-hover outline-1 -outline-offset-1 outline-state-accent-solid outline-solid',
      )}
      role="treeitem"
      style={{
        ...style,
        paddingInlineStart: TREE_ROW_INLINE_PADDING + depth * TREE_DEPTH_INDENT,
      }}
      tabIndex={-1}
      onClick={() => onActivate(node)}
    >
      <span
        aria-hidden
        className={cn(
          'mt-0.5 size-3.5 shrink-0 rtl:-scale-x-100',
          hasChildren ? (expanded ? 'i-ri-arrow-down-s-line' : 'i-ri-arrow-right-s-line') : '',
        )}
      />
      <span className="min-w-0 truncate">{chunkTreeLabel(node.label)}</span>
    </button>
  )
}

export function DocumentChunkTreePanel() {
  const { t } = useTranslation(['knowledgeDocuments'])
  const { t: tCommon } = useTranslation(['common'])
  const treeHeadingId = useId()
  const loadMoreLabelId = useId()
  const chunkCount = useAtomValueRawSync(documentDetailChunksAtom).length
  const error = Boolean(useAtomValueRawSync(documentChunksQueryErrorAtom))
  const hasNextPage = useAtomValueRawSync(documentChunksQueryHasNextPageAtom)
  const isFetchNextPageError = useAtomValueRawSync(documentChunksQueryIsFetchNextPageErrorAtom)
  const isFetchingNextPage = useAtomValueRawSync(documentChunksQueryIsFetchingNextPageAtom)
  const isPending = useAtomValueRawSync(documentChunksQueryIsPendingAtom)
  const selectedChunkId = useAtomValueRawSync(documentDetailSelectedChunkIdAtom)
  const tree = useAtomValueRawSync(documentDetailChunkTreeAtom)
  const fetchNextPage = useSetAtom(loadNextDocumentChunkPageAtom)
  const retryChunks = useSetAtom(retryDocumentChunksAtom)
  const setRequestedChunkId = useSetAtom(documentDetailRequestedChunkIdAtom)
  const [expansionOverrides, setExpansionOverrides] = useState<{
    collapsed: Set<string>
    expanded: Set<string>
  }>(() => ({ collapsed: new Set(), expanded: new Set() }))
  const [focusedNodeId, setFocusedNodeId] = useState<string>()
  const [selectedNodeId, setSelectedNodeId] = useState<string>()
  const [treeHasFocus, setTreeHasFocus] = useState(false)
  const treeScrollRef = useRef<HTMLDivElement>(null)
  const selectedBranchNodeIds = useMemo(() => {
    const selectedNode =
      (selectedNodeId ? tree.byId.get(selectedNodeId) : undefined) ??
      [...tree.byId.values()].find((node) => node.targetChunkId === selectedChunkId)
    const branch = new Set<string>()
    let node = selectedNode
    while (node) {
      branch.add(node.id)
      node = node.parentId ? tree.byId.get(node.parentId) : undefined
    }
    return branch
  }, [selectedChunkId, selectedNodeId, tree.byId])
  const expandedNodeIds = useMemo(() => {
    const expanded = new Set([...selectedBranchNodeIds, ...expansionOverrides.expanded])
    for (const nodeId of expansionOverrides.collapsed) expanded.delete(nodeId)
    return expanded
  }, [expansionOverrides, selectedBranchNodeIds])
  const visibleNodes = useMemo(
    () => visibleDocumentChunkNodes(tree.roots, expandedNodeIds),
    [expandedNodeIds, tree.roots],
  )
  const shouldVirtualize = visibleNodes.length > VIRTUALIZATION_THRESHOLD
  const currentFocusedNodeId = focusedNodeId ?? visibleNodes[0]?.node.id
  const activeSelectedNodeId =
    selectedNodeId && tree.byId.has(selectedNodeId)
      ? selectedNodeId
      : visibleNodes.find((item) => item.node.targetChunkId === selectedChunkId)?.node.id
  const focusedIndex = visibleNodes.findIndex((item) => item.node.id === currentFocusedNodeId)
  // oxlint-disable-next-line react/incompatible-library -- @tanstack/react-virtual useVirtualizer returns non-memoizable functions; React Compiler safely opts out here.
  const rowVirtualizer = useVirtualizer({
    count: shouldVirtualize ? visibleNodes.length : 0,
    estimateSize: () => TREE_ROW_SIZE,
    getItemKey: (index) => visibleNodes[index]?.node.id ?? index,
    getScrollElement: () => treeScrollRef.current,
    overscan: 8,
    rangeExtractor: (range) => {
      const indexes = defaultRangeExtractor(range)
      if (focusedIndex >= 0 && !indexes.includes(focusedIndex)) indexes.push(focusedIndex)
      return indexes.sort((left, right) => left - right)
    },
  })
  const virtualRows = rowVirtualizer.getVirtualItems()

  const toggleExpanded = (nodeId: string) => {
    const expanded = expandedNodeIds.has(nodeId)
    setExpansionOverrides((current) => {
      const next = {
        collapsed: new Set(current.collapsed),
        expanded: new Set(current.expanded),
      }
      if (expanded) {
        next.expanded.delete(nodeId)
        next.collapsed.add(nodeId)
      } else {
        next.collapsed.delete(nodeId)
        next.expanded.add(nodeId)
      }
      return next
    })
  }

  const focusNode = (nodeId: string) => {
    const index = visibleNodes.findIndex((item) => item.node.id === nodeId)
    if (index < 0) return
    setFocusedNodeId(nodeId)
    if (shouldVirtualize) rowVirtualizer.scrollToIndex(index, { align: 'auto' })
    treeScrollRef.current?.focus()
  }

  const selectNode = (node: (typeof visibleNodes)[number]['node']) => {
    setSelectedNodeId(node.id)
    void setRequestedChunkId(node.targetChunkId)
  }

  const handleTreeKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    const nodeId = currentFocusedNodeId
    if (!nodeId) return
    const index = visibleNodes.findIndex((item) => item.node.id === nodeId)
    const current = visibleNodes[index]
    if (!current) return
    const parentId = current.node.parentId
    let nextId: string | undefined
    if (event.key === 'ArrowDown') nextId = visibleNodes[index + 1]?.node.id
    else if (event.key === 'ArrowUp') nextId = visibleNodes[index - 1]?.node.id
    else if (event.key === 'Home') nextId = visibleNodes[0]?.node.id
    else if (event.key === 'End') nextId = visibleNodes.at(-1)?.node.id
    else if (event.key === 'ArrowRight' && current.node.children.length) {
      if (!expandedNodeIds.has(nodeId)) toggleExpanded(nodeId)
      else nextId = current.node.children[0]?.id
    } else if (event.key === 'ArrowLeft') {
      if (current.node.children.length && expandedNodeIds.has(nodeId)) toggleExpanded(nodeId)
      else if (parentId && tree.byId.has(parentId)) nextId = parentId
    } else if (event.key === 'Enter' || event.key === ' ') selectNode(current.node)
    else return
    event.preventDefault()
    if (nextId) focusNode(nextId)
  }

  const activateNode = (node: DocumentChunkTreeNode) => {
    setFocusedNodeId(node.id)
    treeScrollRef.current?.focus()
    selectNode(node)
    if (node.children.length > 0) toggleExpanded(node.id)
  }

  return (
    <aside className="flex max-h-80 min-h-52 flex-col overflow-hidden xl:max-h-none xl:min-h-0">
      <h2 id={treeHeadingId} className="shrink-0 px-2 pb-2 system-xs-regular text-text-tertiary">
        {t(($) => $.documentContents, { ns: 'knowledgeDocuments' })}
      </h2>
      {error && !isFetchNextPageError && chunkCount > 0 && (
        <div
          className="flex items-center justify-between gap-2 border-b border-divider-subtle bg-state-warning-hover px-3 py-2 system-xs-regular text-text-warning"
          role="alert"
        >
          <span>{t(($) => $.documentChunksLoadError, { ns: 'knowledgeDocuments' })}</span>
          <Button onClick={() => void retryChunks()}>{tCommon(($) => $['operation.retry'])}</Button>
        </div>
      )}
      {isPending ? (
        <div className="flex min-h-40 items-center justify-center" role="status">
          <SpinnerIcon />
          <span className="sr-only">{tCommon(($) => $.loading)}</span>
        </div>
      ) : error && !isFetchNextPageError && !chunkCount ? (
        <div className="p-4 text-center">
          <p className="system-xs-regular text-text-destructive">
            {t(($) => $.documentChunksLoadError, { ns: 'knowledgeDocuments' })}
          </p>
          <Button className="mt-3" onClick={() => void retryChunks()}>
            {tCommon(($) => $['operation.retry'])}
          </Button>
        </div>
      ) : !chunkCount ? (
        <p className="p-6 text-center system-xs-regular text-text-tertiary">
          {t(($) => $.documentChunksEmpty, { ns: 'knowledgeDocuments' })}
        </p>
      ) : (
        <div
          ref={treeScrollRef}
          aria-activedescendant={
            currentFocusedNodeId ? `document-chunk-treeitem-${currentFocusedNodeId}` : undefined
          }
          aria-labelledby={treeHeadingId}
          className="min-h-0 flex-1 space-y-0.5 overflow-auto py-1 pe-5 outline-hidden"
          role="tree"
          tabIndex={0}
          onBlur={() => setTreeHasFocus(false)}
          onFocus={() => setTreeHasFocus(true)}
          onKeyDown={handleTreeKeyDown}
        >
          {shouldVirtualize ? (
            <div className="relative" style={{ height: `${rowVirtualizer.getTotalSize()}px` }}>
              {virtualRows.map((virtualRow) => {
                const item = visibleNodes[virtualRow.index]!
                return (
                  <ChunkTreeItem
                    key={item.node.id}
                    item={item}
                    style={{
                      left: 0,
                      position: 'absolute',
                      top: 0,
                      transform: `translateY(${virtualRow.start}px)`,
                    }}
                    expanded={expandedNodeIds.has(item.node.id)}
                    activeSelectedNodeId={activeSelectedNodeId}
                    currentFocusedNodeId={currentFocusedNodeId}
                    treeHasFocus={treeHasFocus}
                    hasNextPage={hasNextPage}
                    onActivate={activateNode}
                  />
                )
              })}
            </div>
          ) : (
            visibleNodes.map((item) => (
              <ChunkTreeItem
                key={item.node.id}
                item={item}
                expanded={expandedNodeIds.has(item.node.id)}
                activeSelectedNodeId={activeSelectedNodeId}
                currentFocusedNodeId={currentFocusedNodeId}
                treeHasFocus={treeHasFocus}
                hasNextPage={hasNextPage}
                onActivate={activateNode}
              />
            ))
          )}
        </div>
      )}
      {isFetchNextPageError ? (
        <div className="shrink-0 border-t border-divider-subtle p-3 text-center">
          <p className="mb-2 system-xs-regular text-text-destructive" role="alert">
            {t(($) => $.documentChunksLoadMoreError, { ns: 'knowledgeDocuments' })}
          </p>
          <Button
            loading={isFetchingNextPage}
            aria-labelledby={loadMoreLabelId}
            onClick={() => void fetchNextPage()}
          >
            <span id={loadMoreLabelId}>{tCommon(($) => $['operation.retry'])}</span>
          </Button>
        </div>
      ) : (
        (hasNextPage || isFetchingNextPage) && (
          <div className="shrink-0 border-t border-divider-subtle p-3">
            {isFetchingNextPage ? (
              <div aria-hidden>
                <SpinnerIcon />
              </div>
            ) : (
              <AutomaticChunkPageLoader
                fetchNextPage={fetchNextPage}
                hasNextPage={hasNextPage}
                isFetchingNextPage={isFetchingNextPage}
              />
            )}
          </div>
        )
      )}
    </aside>
  )
}
