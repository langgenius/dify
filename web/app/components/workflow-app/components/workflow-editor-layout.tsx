import type { ComponentType, ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { Suspense, useLayoutEffect, useRef } from 'react'
import { useStore } from '@/app/components/workflow/store/workflow'

const MIN_DOCKED_EDITOR_WIDTH = 680
const NATIVE_PANEL_WIDTH_RESERVE = 808
const TOOLBAR_WIDTH = 48

export function WorkflowEditorLayout({
  builderPanel: BuilderPanel,
  children,
}: {
  builderPanel?: ComponentType<{ minimumEditorWidth?: number }>
  children: ReactNode
}) {
  const viewportRef = useRef<HTMLDivElement>(null)
  const rightPanelWidth = useStore((state) => (BuilderPanel ? state.rightPanelWidth : undefined))
  const minimumEditorWidth = Math.max(
    MIN_DOCKED_EDITOR_WIDTH,
    Math.min(rightPanelWidth ?? 0, NATIVE_PANEL_WIDTH_RESERVE) + TOOLBAR_WIDTH,
  )

  useLayoutEffect(() => {
    if (!BuilderPanel && viewportRef.current) viewportRef.current.scrollLeft = 0
  }, [BuilderPanel])

  return (
    <div ref={viewportRef} className="flex size-full min-w-0 overflow-x-auto overflow-y-hidden">
      <div
        className={cn('relative flex-1', BuilderPanel && 'min-w-0 [--workflow-min-width:0px]')}
        style={BuilderPanel ? { minWidth: minimumEditorWidth } : undefined}
      >
        {children}
      </div>
      {BuilderPanel && (
        <Suspense fallback={null}>
          <BuilderPanel minimumEditorWidth={minimumEditorWidth} />
        </Suspense>
      )}
    </div>
  )
}
