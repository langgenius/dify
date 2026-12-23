'use client'

import type { CreatorCreation, CreatorCreationAction } from './model'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from '#i18n'
import AppIcon from '@/app/components/base/app-icon'
import CornerMark from '@/app/components/plugins/card/base/corner-mark'
import Link from '@/next/link'
import DependencyIcons from '../dependency-icons'
import PluginIdentityIcon from '../plugin-identity-icon'

type CreationCardProps = {
  creation: CreatorCreation
  action: CreatorCreationAction
}

const cardClassName =
  'group relative flex h-[152px] min-w-0 w-full flex-col overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg pb-3 text-start shadow-xs outline-hidden transition-shadow hover:bg-components-panel-on-panel-item-bg-hover hover:shadow-md focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-solid focus-visible:outline-state-accent-solid'

function CreationCardContent({ creation }: { creation: CreatorCreation }) {
  const { t } = useTranslation(['plugin'])

  return (
    <>
      <CornerMark
        text={t(($) => $[`marketplace.creatorProfile.type.${creation.kind}`], { ns: 'plugin' })}
        className={cn(
          creation.kind === 'plugin' && '[&>div]:text-text-accent',
          creation.kind === 'template' && '[&>div]:text-text-warning',
        )}
      />

      <div className="flex min-w-0 shrink-0 items-center gap-3 px-4 pe-20 pt-4 pb-2">
        {creation.kind === 'plugin' && creation.icon.type === 'image' ? (
          <PluginIdentityIcon
            size={40}
            src={creation.icon.src}
            darkSrc={creation.icon.darkSrc}
            category={creation.icon.category}
          />
        ) : creation.icon.type === 'image' ? (
          <AppIcon
            size="large"
            icon={{
              icon_type: 'image',
              icon_url: creation.icon.src,
            }}
          />
        ) : (
          <AppIcon
            size="large"
            icon={{
              icon_type: 'emoji',
              icon: creation.icon.value,
              icon_background: creation.icon.background,
            }}
          />
        )}
        <h3 className="min-w-0 flex-1 truncate system-md-medium text-text-primary">
          {creation.title}
        </h3>
      </div>

      <p className="mx-4 line-clamp-2 min-h-8 system-xs-regular text-text-secondary">
        {creation.description}
      </p>

      <DependencyIcons icons={creation.dependencyIcons} total={creation.dependencyCount} />
    </>
  )
}

export default function CreationCard({ creation, action }: CreationCardProps) {
  if (action.type === 'link') {
    return (
      <Link
        href={action.href}
        target={action.target}
        rel={action.target === '_blank' ? 'noopener noreferrer' : undefined}
        aria-label={creation.title}
        className={cardClassName}
      >
        <CreationCardContent creation={creation} />
      </Link>
    )
  }

  return (
    <button
      type="button"
      aria-label={creation.title}
      className={cardClassName}
      onClick={action.onSelect}
    >
      <CreationCardContent creation={creation} />
    </button>
  )
}
