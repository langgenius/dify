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
    meta: '24 chunks · Updated 2 hours ago',
    icon: 'i-ri-file-pdf-2-line',
  },
  { name: 'Refund policy.md', meta: '18 chunks · Updated yesterday', icon: 'i-ri-markdown-line' },
]

const actions = [
  { label: 'Rename', icon: 'i-ri-edit-line' },
  { label: 'Download', icon: 'i-ri-download-2-line' },
  { label: 'Disable', icon: 'i-ri-forbid-line' },
]

export function ContextMenuHeroDemo() {
  return (
    <div className="w-full max-w-96 overflow-hidden rounded-xl border border-divider-subtle bg-components-panel-bg">
      <div className="flex items-center justify-between gap-2 border-b border-divider-subtle px-4 py-2.5">
        <span className="system-xs-semibold text-text-secondary">Knowledge documents</span>
        <span className="system-xs-regular text-text-tertiary">Right-click a row</span>
      </div>
      <ul className="flex flex-col divide-y divide-divider-subtle">
        {documents.map((document) => (
          <li key={document.name} className="flex items-center gap-2 px-4 py-3">
            <ContextMenu>
              <ContextMenuTrigger className="flex min-w-0 grow items-center gap-3 select-none">
                <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-background-section text-text-tertiary">
                  <span aria-hidden="true" className={`${document.icon} size-4`} />
                </span>
                <div className="min-w-0 grow">
                  <div className="flex items-center gap-1.5">
                    <p className="truncate system-sm-medium text-text-primary">{document.name}</p>
                    <StatusDot status="success" className="shrink-0" />
                  </div>
                  <p className="truncate system-xs-regular text-text-tertiary">{document.meta}</p>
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
            <Menu>
              <MenuTrigger
                render={
                  <IconButton
                    aria-label={`More actions for ${document.name}`}
                    className="shrink-0 data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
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
          </li>
        ))}
      </ul>
    </div>
  )
}
