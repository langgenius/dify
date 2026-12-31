'use client'

import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import Link from '@/next/link'

/**
 * Read-only shortcut to the knowledge-base model inventory, styled like the
 * Studio entry and placed in the list action row next to the create button.
 */
export function KnowledgeModelUsageEntryLink({ className }: { className?: string }) {
  const { t } = useTranslation(['modelUsage'])

  return (
    <Link
      href="/datasets/model-usage"
      className={cn(
        'inline-flex h-8 items-center justify-center gap-1 rounded-lg border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg px-3.5 text-[13px] leading-4 font-medium whitespace-nowrap text-components-button-secondary-text shadow-xs outline-hidden backdrop-blur-[5px] hover:border-components-button-secondary-border-hover hover:bg-components-button-secondary-bg-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
        className,
      )}
    >
      <span aria-hidden className="i-ri-stack-line size-4 shrink-0" />
      {t(($) => $.entry)}
    </Link>
  )
}
