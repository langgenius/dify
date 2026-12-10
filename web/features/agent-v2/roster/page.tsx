'use client'

import type { ExternalAgentGuideEntryPoint } from '@/features/agent-v2/external-agent/guide-analytics'
import { Badge } from '@langgenius/dify-ui/badge'
import { createDialogHandle, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { defaultRateLimit, useQueryStates } from 'nuqs'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useDocLink } from '@/context/i18n'
import useDocumentTitle from '@/hooks/use-document-title'
import { DifyRoster } from './dify-roster'
import { ExternalRoster } from './external-roster'
import { rosterTabQueryParsers } from './query-params'

export default function RosterPage() {
  const { t } = useTranslation(['agentRoster', 'navigation'])
  const docLink = useDocLink()
  const externalDocLink = useDocLink({ product: 'self-host' })
  const [tabQuery, setTabQuery] = useQueryStates(rosterTabQueryParsers)
  const type = tabQuery.agent_type
  const titleId = useId()
  const [guideDialog] = useState(() => createDialogHandle<ExternalAgentGuideEntryPoint>())
  const title = t(($) => $['roster.title'])
  useDocumentTitle(title)

  function handleTabChange(value: unknown) {
    if (value === type || (value !== 'dify' && value !== 'external')) return

    const clearedFilters =
      type === 'dify'
        ? {
            keyword: null,
            filter: null,
            tag_ids: null,
            created_by_me: null,
            sort_by: null,
            guide: null,
          }
        : {
            guide: null,
            external_keyword: null,
            external_tag_ids: null,
            external_status: null,
            external_connected_by_me: null,
            external_sort_by: null,
          }
    // Cancel any pending Dify keyword write when clearing it during the switch.
    void setTabQuery(
      { agent_type: value, ...clearedFilters },
      { limitUrlUpdates: defaultRateLimit },
    )
  }

  return (
    <Tabs
      value={type}
      onValueChange={handleTabChange}
      className="flex h-0 min-w-0 grow flex-col overflow-hidden bg-background-body max-md:overflow-y-auto"
    >
      <div className="shrink-0 px-2 pt-4 sm:px-8">
        <div className="flex h-6 min-w-0 items-center justify-between gap-2 sm:gap-4">
          <h1
            id={titleId}
            title={title}
            className="min-w-0 flex-1 truncate text-[18px]/[21.6px] font-semibold text-text-primary"
          >
            {title}
          </h1>
          {type === 'external' && (
            <DialogTrigger
              handle={guideDialog}
              payload="header"
              className="inline-flex size-6 shrink-0 items-center justify-center rounded-md system-xs-regular text-text-tertiary hover:text-text-secondary sm:size-auto sm:gap-0.5"
            >
              <span aria-hidden className="i-ri-compass-3-line size-4 sm:size-3.5" />
              <span className="sr-only sm:not-sr-only">{t(($) => $['external.guide.open'])}</span>
            </DialogTrigger>
          )}
          <a
            href={
              type === 'external'
                ? externalDocLink('/use-dify/build/new-agent/external-agents#before-you-connect')
                : docLink('/use-dify/build/new-agent/overview')
            }
            target="_blank"
            rel="noreferrer"
            className="inline-flex size-6 shrink-0 items-center justify-center rounded-md system-xs-regular text-text-tertiary hover:text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid sm:size-auto sm:gap-0.5"
          >
            <span className="sr-only sm:not-sr-only">
              {type === 'external'
                ? t(($) => $['roster.learnMoreExternal'])
                : t(($) => $['roster.learnMore'])}
            </span>
            <span aria-hidden className="i-ri-book-open-line size-4 sm:hidden" />
            <span
              aria-hidden
              className="i-ri-external-link-line hidden size-3 sm:inline-block [&:dir(rtl)]:-scale-x-100"
            />
          </a>
        </div>
        <TabsList
          aria-label={t(($) => $['roster.tabs.label'])}
          className="mt-3.5 border-b border-components-panel-border-subtle"
        >
          <TabsTab value="dify" className="py-2 text-[13px]/4 uppercase">
            {t(($) => $['roster.tabs.dify'])}
          </TabsTab>
          <TabsTab value="external" className="gap-1 py-2 text-[13px]/4 uppercase">
            {t(($) => $['roster.tabs.external'])}
            <Badge size="xs">{t(($) => $['menus.status'], { ns: 'navigation' })}</Badge>
          </TabsTab>
          <TabsIndicator />
        </TabsList>
      </div>
      <TabsPanel value="dify" className="flex min-h-0 flex-1 flex-col">
        {type === 'dify' && <DifyRoster labelledBy={titleId} />}
      </TabsPanel>
      <TabsPanel value="external" className="flex min-h-0 flex-1 flex-col">
        {type === 'external' && <ExternalRoster guideDialog={guideDialog} />}
      </TabsPanel>
    </Tabs>
  )
}
