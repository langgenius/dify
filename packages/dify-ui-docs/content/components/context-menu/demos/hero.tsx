import {
  ContextMenu,
  ContextMenuContent,
  ContextMenuItem,
  ContextMenuSeparator,
  ContextMenuTrigger,
} from '@langgenius/dify-ui/context-menu'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'
import { StatusDot } from '@langgenius/dify-ui/status-dot'

const documents = [
  {
    name: 'Pricing FAQ.pdf',
    chunks: '24 chunks',
    status: 'success',
    statusLabel: 'Indexed',
    icon: 'i-ri-file-pdf-2-line',
  },
  {
    name: 'Refund policy.md',
    chunks: '18 chunks',
    status: 'success',
    statusLabel: 'Indexed',
    icon: 'i-ri-markdown-line',
  },
  {
    name: 'Onboarding guide.docx',
    chunks: '32 chunks',
    status: 'warning',
    statusLabel: 'Paused',
    icon: 'i-ri-file-word-2-line',
  },
] as const

const actions = [
  { label: 'Rename', icon: 'i-ri-edit-line' },
  { label: 'Download', icon: 'i-ri-download-2-line' },
  { label: 'Disable', icon: 'i-ri-forbid-line' },
] as const

export function ContextMenuHeroDemo() {
  return (
    <div className="flex w-full max-w-sm flex-col gap-2">
      <p className="px-3 system-xs-regular text-text-tertiary">
        Right-click a row or open its menu
      </p>
      <ul className="flex flex-col divide-y divide-divider-subtle">
        {documents.map((document) => (
          <li
            key={document.name}
            className="relative has-[button[data-popup-open]]:bg-state-base-active"
          >
            <ContextMenu>
              <ContextMenuTrigger className="flex w-full items-center gap-3 py-2.5 ps-3 pe-11 transition-colors select-none hover:bg-state-base-hover active:bg-state-base-active data-popup-open:bg-state-base-active">
                <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-background-section text-text-tertiary">
                  <span aria-hidden="true" className={`${document.icon} size-4`} />
                </span>
                <div className="min-w-0 grow">
                  <p className="truncate system-sm-medium text-text-primary">{document.name}</p>
                  <div className="flex items-center gap-2 system-xs-regular text-text-tertiary">
                    <span className="inline-flex shrink-0 items-center gap-1.5">
                      <StatusDot status={document.status} size="small" />
                      {document.statusLabel}
                    </span>
                    <span aria-hidden="true">·</span>
                    <span className="truncate tabular-nums">{document.chunks}</span>
                  </div>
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
            <div className="absolute end-2 top-1/2 -translate-y-1/2">
              <Menu>
                <MenuTrigger
                  render={
                    <IconButton
                      aria-label={`More actions for ${document.name}`}
                      className="active:bg-state-base-active data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
                    >
                      <span aria-hidden="true" className="i-ri-more-fill size-4" />
                    </IconButton>
                  }
                />
                <MenuContent align="end" className="w-40">
                  {actions.map((action) => (
                    <MenuItem key={action.label}>
                      <span
                        aria-hidden="true"
                        className={`${action.icon} size-4 shrink-0 text-text-tertiary`}
                      />
                      {action.label}
                    </MenuItem>
                  ))}
                  <MenuSeparator />
                  <MenuItem variant="destructive">
                    <span aria-hidden="true" className="i-ri-delete-bin-line size-4 shrink-0" />
                    Delete
                  </MenuItem>
                </MenuContent>
              </Menu>
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}
