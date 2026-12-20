'use client'

import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useSuspenseQuery } from '@tanstack/react-query'
import UpgradeBtn from '@/app/components/billing/upgrade-btn'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'

type UpgradeCardProps = {
  title: ReactNode
  description: ReactNode
  /** Reported with the upgrade click, to tell which feature led to it. */
  loc: string
  className?: string
}

/** An inline card that names what upgrading unlocks and opens pricing. Cloud only. */
const UpgradeCard = ({ title, description, loc, className }: UpgradeCardProps) => {
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })

  if (deploymentEdition !== 'CLOUD') return null

  return (
    <div
      className={cn(
        'flex items-center justify-between rounded-xl border-[0.5px] border-components-panel-border-subtle bg-components-panel-on-panel-item-bg py-3 ps-4 pe-3.5 shadow-xs backdrop-blur-[5px]',
        className,
      )}
    >
      <div>
        <div className="bg-[linear-gradient(92deg,var(--components-input-border-active-prompt-1,#0BA5EC)_0%,var(--components-input-border-active-prompt-2,#155AEF)_99.21%)] bg-clip-text title-md-semi-bold text-transparent">
          {title}
        </div>
        <div className="system-xs-regular text-text-tertiary">{description}</div>
      </div>
      <UpgradeBtn
        size="custom"
        isShort
        className="ms-3 h-8! rounded-lg! px-2"
        labelKey="triggerLimitModal.upgrade"
        loc={loc}
      />
    </div>
  )
}

export default UpgradeCard
