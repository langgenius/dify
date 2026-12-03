import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'

const actions = [
  { label: 'Edit info', icon: 'i-ri-edit-line' },
  { label: 'Duplicate', icon: 'i-ri-file-copy-line' },
  { label: 'Export DSL', icon: 'i-ri-download-2-line' },
]

export function MenuHeroDemo() {
  return (
    <div className="flex w-80 flex-col gap-3 rounded-xl border-[0.5px] border-components-card-border bg-components-card-bg p-4 shadow-xs">
      <div className="flex items-center gap-3">
        <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-util-colors-blue-light-blue-light-500">
          <span
            aria-hidden
            className="i-ri-chat-smile-2-line size-5 text-text-primary-on-surface"
          />
        </span>
        <div className="min-w-0 grow">
          <p className="truncate system-md-semibold text-text-secondary">Customer support bot</p>
          <p className="system-2xs-medium-uppercase text-text-tertiary">Chatflow</p>
        </div>
        <Menu>
          <MenuTrigger
            render={
              <IconButton
                aria-label="More actions for Customer support bot"
                className="data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
              >
                <span aria-hidden className="i-ri-more-fill size-4" />
              </IconButton>
            }
          />
          <MenuContent align="end" className="w-44">
            {actions.map((action) => (
              <MenuItem key={action.label}>
                <span aria-hidden className={`${action.icon} size-4 shrink-0 text-text-tertiary`} />
                {action.label}
              </MenuItem>
            ))}
            <MenuSeparator />
            <MenuItem variant="destructive">
              <span aria-hidden className="i-ri-delete-bin-line size-4 shrink-0" />
              Delete
            </MenuItem>
          </MenuContent>
        </Menu>
      </div>
      <p className="line-clamp-2 system-xs-regular text-text-tertiary">
        Answers billing and plan questions from the help center, then hands off to a human.
      </p>
    </div>
  )
}
