'use client'

import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import Link from '@/next/link'

type TestRunGuidanceCardProps = {
  href: string
  className?: string
}

export function TestRunGuidanceCard({ href, className }: TestRunGuidanceCardProps) {
  const { t } = useTranslation(['evaluation'])

  return (
    <div
      className={cn(
        'flex items-start gap-2.5 rounded-xl border border-components-panel-border-subtle bg-components-panel-bg p-3',
        className,
      )}
    >
      <span
        aria-hidden="true"
        className="mt-0.5 i-ri-flask-line size-4 shrink-0 text-text-tertiary"
      />
      <div className="min-w-0 flex-1 space-y-1.5">
        <p className="system-sm-regular text-text-secondary">
          {t(($) => $['testRunGuidance.description'], { ns: 'evaluation' })}
        </p>
        <TextLink
          render={<Link href={href} />}
          className="inline-flex items-center gap-1 system-sm-medium"
        >
          {t(($) => $['testRunGuidance.action'], { ns: 'evaluation' })}
          <span
            aria-hidden="true"
            className="i-ri-arrow-right-line size-3.5 shrink-0 rtl:rotate-180"
          />
        </TextLink>
      </div>
    </div>
  )
}
