import type { ContactOption } from '@dify/contracts/api/console/workspaces/types.gen'
import type { PreviewCardHandle } from '@langgenius/dify-ui/preview-card'
import { ComboboxItem } from '@langgenius/dify-ui/combobox'
import { PreviewCardTrigger } from '@langgenius/dify-ui/preview-card'
import { useTranslation } from 'react-i18next'
import { RecipientAvatar } from './recipient-avatar'
import { RecipientContactSummary } from './recipient-contact-preview'

type ContactOptionItemProps = {
  value: string
  contact: ContactOption
  sourceLabel: string
  previewHandle: PreviewCardHandle<ContactOption>
  added: boolean
  conflictMessage?: string
}

export function ContactOptionItem({
  value,
  contact,
  sourceLabel,
  previewHandle,
  added,
  conflictMessage,
}: ContactOptionItemProps) {
  const { t } = useTranslation(['workflow'])

  return (
    <ComboboxItem<string>
      value={value}
      disabled={added}
      render={
        <PreviewCardTrigger
          handle={previewHandle}
          payload={contact}
          delay={150}
          closeDelay={150}
          render={<div />}
        />
      }
      className="group/contact py-1 pe-3 data-disabled:opacity-100"
    >
      <span className="flex min-w-0 items-center gap-2 group-data-disabled/contact:opacity-50">
        <RecipientAvatar
          identity={contact.id}
          name={contact.name}
          avatar={contact.avatar_url}
          size="sm"
        />
        <span className="min-w-0">
          <span className="block truncate system-sm-medium">{contact.name}</span>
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
          <RecipientContactSummary contact={contact} sourceLabel={sourceLabel} />
        </span>
      </span>
      {added && (
        <span className="system-xs-regular text-text-tertiary">
          {t(($) => $['nodes.humanInputV2.recipients.added'], { ns: 'workflow' })}
        </span>
      )}
    </ComboboxItem>
  )
}
