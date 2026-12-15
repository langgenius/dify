import {
  ContextMenu,
  ContextMenuCheckboxItem,
  ContextMenuCheckboxItemIndicator,
  ContextMenuContent,
  ContextMenuItem,
  ContextMenuSeparator,
  ContextMenuSubmenu,
  ContextMenuSubmenuTrigger,
  ContextMenuTrigger,
} from '@langgenius/dify-ui/context-menu'
import * as React from 'react'

const blocks = [
  { label: 'LLM', icon: 'i-ri-sparkling-line' },
  { label: 'Knowledge retrieval', icon: 'i-ri-book-open-line' },
  { label: 'Code', icon: 'i-ri-code-s-slash-line' },
  { label: 'HTTP request', icon: 'i-ri-global-line' },
]

export function ContextMenuCanvasDemo() {
  const [showMinimap, setShowMinimap] = React.useState(true)

  return (
    <ContextMenu>
      <ContextMenuTrigger className="flex h-52 w-full max-w-120 flex-col justify-between overflow-hidden rounded-xl border border-divider-subtle bg-background-body p-4 transition-colors select-none hover:border-divider-regular data-popup-open:border-divider-deep data-popup-open:bg-background-section">
        <span className="truncate system-xs-medium text-text-tertiary">
          Support triage workflow
        </span>
        <div aria-hidden="true" className="flex items-center justify-center gap-2">
          <div className="flex items-center gap-2 rounded-xl border border-components-card-border bg-components-card-bg px-3 py-2 shadow-xs">
            <span className="flex size-5 items-center justify-center rounded-md bg-util-colors-blue-light-blue-light-500 text-text-primary-on-surface">
              <span className="i-ri-home-5-line size-3" />
            </span>
            <span className="system-xs-semibold text-text-primary">Start</span>
          </div>
          <div className="h-px w-6 bg-divider-deep" />
          <div className="flex items-center gap-2 rounded-xl border border-components-card-border bg-components-card-bg px-3 py-2 shadow-xs">
            <span className="flex size-5 items-center justify-center rounded-md bg-util-colors-indigo-indigo-500 text-text-primary-on-surface">
              <span className="i-ri-sparkling-line size-3" />
            </span>
            <span className="system-xs-semibold text-text-primary">LLM</span>
          </div>
        </div>
        <div className="flex min-h-8 items-end justify-between gap-2">
          <span className="system-xs-regular text-text-tertiary">Right-click the canvas</span>
          {showMinimap && (
            <div
              aria-hidden="true"
              className="flex h-8 w-16 items-center justify-center gap-1 rounded-md border border-divider-subtle bg-components-panel-bg px-2 shadow-xs"
            >
              <span className="h-2.5 w-4 rounded-xs bg-divider-deep" />
              <span className="h-px w-1.5 bg-divider-regular" />
              <span className="h-2.5 w-4 rounded-xs bg-text-accent/40" />
            </div>
          )}
        </div>
      </ContextMenuTrigger>
      <ContextMenuContent className="w-48">
        <ContextMenuSubmenu>
          <ContextMenuSubmenuTrigger>Add block</ContextMenuSubmenuTrigger>
          <ContextMenuContent className="w-48">
            {blocks.map((block) => (
              <ContextMenuItem key={block.label}>
                <span
                  aria-hidden="true"
                  className={`${block.icon} size-4 shrink-0 text-text-tertiary`}
                />
                {block.label}
              </ContextMenuItem>
            ))}
          </ContextMenuContent>
        </ContextMenuSubmenu>
        <ContextMenuItem>Add note</ContextMenuItem>
        <ContextMenuItem disabled>Paste here</ContextMenuItem>
        <ContextMenuSeparator />
        <ContextMenuCheckboxItem checked={showMinimap} onCheckedChange={setShowMinimap}>
          Show minimap
          <ContextMenuCheckboxItemIndicator />
        </ContextMenuCheckboxItem>
      </ContextMenuContent>
    </ContextMenu>
  )
}
