import {
  ContextMenu,
  ContextMenuContent,
  ContextMenuItem,
  ContextMenuSeparator,
  ContextMenuTrigger,
} from '@langgenius/dify-ui/context-menu'

const files = [
  {
    name: 'Quarterly report.pdf',
    details: '2.4 MB · Edited today',
    icon: 'i-ri-file-pdf-2-line',
  },
  {
    name: 'Team photo.jpg',
    details: '3.1 MB · Edited yesterday',
    icon: 'i-ri-file-image-line',
  },
  {
    name: 'Meeting notes.md',
    details: '6 KB · Edited Monday',
    icon: 'i-ri-markdown-line',
  },
] as const

const actions = [
  { label: 'Rename', icon: 'i-ri-edit-line' },
  { label: 'Download', icon: 'i-ri-download-2-line' },
  { label: 'Share', icon: 'i-ri-share-line' },
] as const

export function ContextMenuHeroDemo() {
  return (
    <div className="flex w-full max-w-sm flex-col gap-2">
      <p className="px-3 system-xs-regular text-text-tertiary">Right-click a file</p>
      <ul className="flex flex-col divide-y divide-divider-subtle">
        {files.map((file) => (
          <li key={file.name}>
            <ContextMenu>
              <ContextMenuTrigger className="flex w-full items-center gap-3 px-3 py-2.5 transition-colors select-none hover:bg-state-base-hover active:bg-state-base-active data-popup-open:bg-state-base-hover">
                <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-background-section text-text-tertiary">
                  <span aria-hidden="true" className={`${file.icon} size-4`} />
                </span>
                <div className="min-w-0 grow">
                  <p className="truncate system-sm-medium text-text-primary">{file.name}</p>
                  <p className="truncate system-xs-regular text-text-tertiary tabular-nums">
                    {file.details}
                  </p>
                </div>
              </ContextMenuTrigger>
              <ContextMenuContent className="w-40">
                {actions.map((action) => (
                  <ContextMenuItem key={action.label}>
                    <span
                      aria-hidden="true"
                      className={`${action.icon} size-4 shrink-0 text-text-tertiary`}
                    />
                    {action.label}
                  </ContextMenuItem>
                ))}
                <ContextMenuSeparator />
                <ContextMenuItem variant="destructive">
                  <span aria-hidden="true" className="i-ri-delete-bin-line size-4 shrink-0" />
                  Delete
                </ContextMenuItem>
              </ContextMenuContent>
            </ContextMenu>
          </li>
        ))}
      </ul>
    </div>
  )
}
