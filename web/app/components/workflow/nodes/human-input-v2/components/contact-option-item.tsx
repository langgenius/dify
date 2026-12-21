import type { ContactOption } from '@dify/contracts/api/console/workspaces/types.gen'
import { Badge } from '@langgenius/dify-ui/badge'
import { ComboboxItem, ComboboxItemIndicator } from '@langgenius/dify-ui/combobox'
import { RecipientAvatar } from './recipient-avatar'
import { RecipientChannelIcon } from './recipient-contact-preview'

type ContactOptionItemProps = {
  value: string
  contact: ContactOption
  sourceLabel: string
  disabled: boolean
  conflictMessage?: string
}

export function ContactOptionItem({
  value,
  contact,
  sourceLabel,
  disabled,
  conflictMessage,
}: ContactOptionItemProps) {
  return (
    <ComboboxItem<string> value={value} disabled={disabled} className="py-1">
      <span className="flex min-w-0 items-center gap-2">
        <RecipientAvatar
          identity={contact.id}
          name={contact.name}
          avatar={contact.avatar_url}
          size="sm"
        />
        <span className="min-w-0">
          <span className="flex items-center gap-1">
            <span className="truncate system-sm-medium">{contact.name}</span>
            <Badge size="xs">{sourceLabel}</Badge>
          </span>
          {conflictMessage ? (
            <span className="block system-xs-regular wrap-break-word text-util-colors-warning-warning-700">
              {conflictMessage}
            </span>
          ) : (
            contact.email && (
              <span className="block truncate system-xs-regular text-text-tertiary">
                {contact.email}
              </span>
            )
          )}
        </span>
      </span>
      <span className="flex items-center gap-1.5">
        {[...new Set(contact.im_providers)].map((provider) => (
          <RecipientChannelIcon key={provider} provider={provider} />
        ))}
        <ComboboxItemIndicator />
      </span>
    </ComboboxItem>
  )
}
