import type { ExternalAgentGuideEntryPoint } from './external-agent-guide/analytics'
import { createDialogHandle, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useDocLink } from '@/context/i18n'
import useDocumentTitle from '@/hooks/use-document-title'
import { ExternalRoster } from './external-roster'

export default function RosterPage() {
  const { t } = useTranslation(['agentRoster', 'navigation'])
  const docLink = useDocLink()
  const titleId = useId()
  const [guideDialog] = useState(() => createDialogHandle<ExternalAgentGuideEntryPoint>())
  const title = t(($) => $['roster.tabs.external'])
  useDocumentTitle(title)

  return (
    <div className="flex h-0 min-w-0 grow flex-col overflow-hidden bg-background-body max-md:overflow-y-auto">
      <div className="shrink-0 px-2 pt-4 sm:px-8">
        <div className="flex h-6 min-w-0 items-center justify-between gap-2 sm:gap-4">
          <h1
            id={titleId}
            title={title}
            className="min-w-0 flex-1 truncate text-[18px]/[21.6px] font-semibold text-text-primary"
          >
            {title}
          </h1>
          <DialogTrigger
            handle={guideDialog}
            payload="header"
            className="inline-flex size-6 shrink-0 items-center justify-center rounded-md system-xs-regular text-text-tertiary hover:text-text-secondary sm:size-auto sm:gap-0.5"
          >
            <span aria-hidden className="i-ri-compass-3-line size-4 sm:size-3.5" />
            <span className="sr-only sm:not-sr-only">{t(($) => $['external.guide.open'])}</span>
          </DialogTrigger>
          <a
            href={docLink('/use-dify/build/new-agent/external-agents#before-you-connect')}
            target="_blank"
            rel="noreferrer"
            className="inline-flex size-6 shrink-0 items-center justify-center rounded-md system-xs-regular text-text-tertiary hover:text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid sm:size-auto sm:gap-0.5"
          >
            <span className="sr-only sm:not-sr-only">{t(($) => $['roster.learnMoreExternal'])}</span>
            <span aria-hidden className="i-ri-book-open-line size-4 sm:hidden" />
            <span
              aria-hidden
              className="i-ri-external-link-line hidden size-3 sm:inline-block [&:dir(rtl)]:-scale-x-100"
            />
          </a>
        </div>
      </div>
      <div className="flex min-h-0 flex-1 flex-col">
        <ExternalRoster guideDialog={guideDialog} />
      </div>
    </div>
  )
}
