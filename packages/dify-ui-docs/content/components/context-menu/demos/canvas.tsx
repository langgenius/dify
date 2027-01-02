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

const shapes = [
  { label: 'Rectangle', icon: 'i-ri-rectangle-line' },
  { label: 'Ellipse', icon: 'i-ri-circle-line' },
  { label: 'Triangle', icon: 'i-ri-triangle-line' },
  { label: 'Text', icon: 'i-ri-text' },
]

const notes = [
  { label: 'Hiking day', className: '-rotate-3 bg-util-colors-yellow-yellow-100' },
  { label: 'Cooking class', className: 'mt-2 rotate-2 bg-util-colors-pink-pink-100' },
  { label: 'Board games', className: '-rotate-1 bg-util-colors-green-green-100' },
]

export function ContextMenuCanvasDemo() {
  const [showGrid, setShowGrid] = React.useState(true)

  return (
    <ContextMenu>
      <ContextMenuTrigger
        data-grid={showGrid || undefined}
        className="relative h-56 w-full max-w-120 overflow-hidden rounded-xl border border-divider-subtle bg-background-body bg-size-[16px_16px] transition-colors select-none hover:border-divider-regular data-grid:bg-[radial-gradient(var(--color-divider-deep)_1px,transparent_1px)] data-popup-open:border-divider-deep"
      >
        <div aria-hidden="true" className="flex flex-col items-center gap-4 pt-9">
          <span className="system-xs-semibold text-text-secondary">Offsite ideas</span>
          <div className="flex items-start gap-3">
            {notes.map((note) => (
              <span
                key={note.label}
                className={`flex size-22 items-end rounded-xs p-2 system-xs-medium text-text-primary shadow-sm ${note.className}`}
              >
                {note.label}
              </span>
            ))}
          </div>
        </div>
        <span className="absolute inset-s-4 bottom-3 system-xs-regular text-text-tertiary">
          Right-click the board
        </span>
      </ContextMenuTrigger>
      <ContextMenuContent className="w-48">
        <ContextMenuSubmenu>
          <ContextMenuSubmenuTrigger>Add shape</ContextMenuSubmenuTrigger>
          <ContextMenuContent className="w-40">
            {shapes.map((shape) => (
              <ContextMenuItem key={shape.label}>
                <span
                  aria-hidden="true"
                  className={`${shape.icon} size-4 shrink-0 text-text-tertiary`}
                />
                {shape.label}
              </ContextMenuItem>
            ))}
          </ContextMenuContent>
        </ContextMenuSubmenu>
        <ContextMenuItem>Add sticky note</ContextMenuItem>
        <ContextMenuItem disabled>Paste here</ContextMenuItem>
        <ContextMenuSeparator />
        <ContextMenuCheckboxItem checked={showGrid} onCheckedChange={setShowGrid}>
          Show grid
          <ContextMenuCheckboxItemIndicator />
        </ContextMenuCheckboxItem>
      </ContextMenuContent>
    </ContextMenu>
  )
}
