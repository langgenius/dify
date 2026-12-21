import type { ContactOption } from '@dify/contracts/api/console/workspaces/types.gen'
import type { PreviewCardPositionerProps } from '@langgenius/dify-ui/preview-card'
import { Badge } from '@langgenius/dify-ui/badge'
import {
  PreviewCard,
  PreviewCardPopup,
  PreviewCardPortal,
  PreviewCardPositioner,
} from '@langgenius/dify-ui/preview-card'
import { useTranslation } from 'react-i18next'
import { ContactChannelIcon } from '@/features/contacts/management/channel-icon'
import { getContactChannelLabel } from '@/features/contacts/management/channel-utils'
import { RecipientAvatar } from './recipient-avatar'

function RecipientChannelIcon({
  provider,
  className,
}: {
  provider: ContactOption['im_providers'][number] | 'email'
  className?: string
}) {
  const { t } = useTranslation(['contacts'])

  return (
    <span
      role="img"
      aria-label={
        provider === 'email'
          ? t(($) => $['directory.channel.email'], { ns: 'contacts' })
          : getContactChannelLabel(provider)
      }
      className={className}
    >
      <ContactChannelIcon provider={provider} className="size-3.5" />
    </span>
  )
}

type ContactCardProps = {
  contact: ContactOption
  sourceLabel: string
}

/** What the preview card adds, for assistive technology that cannot reach the card. */
export function RecipientContactSummary({ contact, sourceLabel }: ContactCardProps) {
  return (
    <span className="sr-only">
      {[sourceLabel, ...new Set(contact.im_providers.map(getContactChannelLabel))].join(', ')}
    </span>
  )
}

function ContactCard({ contact, sourceLabel }: ContactCardProps) {
  const { t } = useTranslation(['contacts'])
  const providers = [
    ...(contact.email ? (['email'] as const) : []),
    ...new Set(contact.im_providers),
  ]

  return (
    <div className="flex flex-col gap-2">
      <div
        aria-hidden="true"
        className="size-10 shrink-0 rounded-full border-2 border-components-panel-bg"
      >
        <RecipientAvatar
          identity={contact.id}
          avatar={contact.avatar_url ?? null}
          name={contact.name}
          size="xl"
          className="size-full inset-ring-[0.5px] inset-ring-divider-regular"
        />
      </div>
      <div className="flex w-full flex-col gap-px">
        <div className="flex items-start gap-1">
          <p className="min-w-0 system-md-medium wrap-anywhere text-text-primary">{contact.name}</p>
          <Badge size="xs" className="mt-0.5">
            {sourceLabel}
          </Badge>
        </div>
        {contact.email && (
          <p className="system-xs-regular wrap-anywhere text-text-tertiary">{contact.email}</p>
        )}
      </div>
      {providers.length > 0 && (
        <div
          role="group"
          aria-label={t(($) => $['details.channels'], { ns: 'contacts' })}
          className="flex flex-wrap gap-1"
        >
          {providers.map((provider) => (
            <RecipientChannelIcon
              key={provider}
              provider={provider}
              className="flex size-5 items-center justify-center rounded-[5px] border border-divider-regular bg-components-panel-on-panel-item-bg"
            />
          ))}
        </div>
      )}
    </div>
  )
}

export function RecipientContactPreview({
  preview,
  anchor,
}: {
  preview?: ContactCardProps
  anchor: PreviewCardPositionerProps['anchor']
}) {
  return (
    <PreviewCard open={!!preview}>
      {preview && (
        <PreviewCardPortal>
          <PreviewCardPositioner
            anchor={anchor}
            side="left"
            className="pointer-events-none max-md:hidden"
          >
            <PreviewCardPopup className="w-60 rounded-xl border-[0.5px] border-components-panel-border bg-components-tooltip-bg p-4 shadow-lg backdrop-blur-[5px]">
              <ContactCard {...preview} />
            </PreviewCardPopup>
          </PreviewCardPositioner>
        </PreviewCardPortal>
      )}
    </PreviewCard>
  )
}
