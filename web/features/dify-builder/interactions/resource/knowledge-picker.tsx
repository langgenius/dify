import type { consoleClient } from '@/service/console'
import { Button } from '@langgenius/dify-ui/button'
import {
  Combobox,
  ComboboxIcon,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxItem,
  ComboboxItemIndicator,
  ComboboxList,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
  ComboboxTrigger,
} from '@langgenius/dify-ui/combobox'
import { useInfiniteQuery } from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { useDifyBuilderLocale } from '../../i18n/use-builder-locale'

export type KnowledgeOption = Awaited<
  ReturnType<typeof consoleClient.difyBuilder.knowledgeBases.get>
>['data'][number]

export function KnowledgePicker({
  busy,
  selected,
  onChange,
}: {
  busy: boolean
  selected: KnowledgeOption[]
  onChange: (items: KnowledgeOption[]) => void
}) {
  const locale = useDifyBuilderLocale()
  const { t } = useTranslation(['workflow', 'common', 'knowledgeSpace', 'dataset'], { lng: locale })
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState('')
  const query = useDebouncedValue(search.trim(), 200)
  const catalogue = useInfiniteQuery({
    ...consoleQuery.difyBuilder.knowledgeBases.get.infiniteOptions({
      initialPageParam: 1,
      input: (page) => ({ query: { page, query } }),
      getNextPageParam: (last) => (last.has_more ? last.page + 1 : undefined),
    }),
    enabled: open,
  })
  const items = catalogue.data?.pages.flatMap((page) => page.data) ?? []
  const selectedIds = new Set(selected.map((item) => item.id))
  const agentCount = selected.filter((item) => item.id.startsWith('knowledge-fs:')).length
  const title = t(($) => $['nodes.knowledgeRetrieval.knowledge'], { ns: 'workflow' })
  const kind = (item: KnowledgeOption) =>
    item.id.startsWith('dataset:')
      ? t(($) => $['view.classic'], { ns: 'knowledgeSpace' })
      : t(($) => $['view.agent'], { ns: 'knowledgeSpace' })
  const reason = (item: KnowledgeOption) => {
    if (item.disabled_reason === 'permission')
      return t(($) => $['common.viewOnly'], { ns: 'workflow' })
    if (item.disabled_reason === 'workflow_disabled')
      return t(($) => $['nodes.knowledgeRetrievalV2.errors.workflowAccessDisabled'], {
        ns: 'workflow',
      })
    return item.disabled_reason
      ? t(($) => $['nodes.knowledgeRetrievalV2.unavailable'], { ns: 'workflow' })
      : ''
  }

  return (
    <div className="mt-2">
      <div className="mb-1 system-xs-medium text-text-secondary">{title}</div>
      <Combobox
        multiple
        items={items}
        filter={null}
        value={selected}
        onValueChange={onChange}
        itemToStringLabel={(item) => item.label}
        isItemEqualToValue={(a, b) => a.id === b.id}
        open={open}
        onOpenChange={(next) => {
          setOpen(next)
          if (!next) setSearch('')
        }}
        inputValue={search}
        onInputValueChange={(value, details) => {
          if (details.reason === 'input-change' || details.reason === 'input-clear')
            setSearch(value)
        }}
        disabled={busy}
      >
        <ComboboxTrigger
          aria-label={title}
          className="flex min-h-9 w-full items-center justify-between gap-2 rounded-lg bg-components-input-bg-normal px-2 py-1.5 text-start"
        >
          <span className="flex min-w-0 flex-wrap gap-1">
            {selected.length
              ? selected.map((item) => (
                  <span
                    key={item.id}
                    className="rounded-md bg-background-default px-1.5 py-0.5 system-xs-medium text-text-primary"
                  >
                    {item.label} <span className="text-text-tertiary">{kind(item)}</span>
                  </span>
                ))
              : t(($) => $['operation.search'], { ns: 'common' })}
          </span>
          <ComboboxIcon />
        </ComboboxTrigger>
        <ComboboxPortal>
          <ComboboxPositioner>
            <ComboboxPopup
              aria-label={title}
              className="w-(--anchor-width) max-w-(--available-width)"
            >
              <div className="p-2">
                <ComboboxInputGroup>
                  <ComboboxInput
                    aria-label={t(($) => $['operation.search'], { ns: 'common' })}
                    placeholder={t(($) => $['placeholder.search'], { ns: 'common' })}
                  />
                </ComboboxInputGroup>
              </div>
              {catalogue.isPending && (
                <p role="status" className="px-3 py-2">
                  {t(($) => $.loading, { ns: 'common' })}
                </p>
              )}
              {catalogue.isError && (
                <div className="p-2">
                  <p role="alert">{t(($) => $['dynamicSelect.error'], { ns: 'common' })}</p>
                  <Button onClick={() => void catalogue.refetch()}>
                    {t(($) => $['operation.retry'], { ns: 'common' })}
                  </Button>
                </div>
              )}
              {catalogue.isSuccess && !items.length && (
                <p role="status" className="px-3 py-2">
                  {search.trim()
                    ? t(($) => $['dataSource.notion.selector.noSearchResult'], { ns: 'common' })
                    : t(($) => $['firstEmpty.noCreatePermission'], { ns: 'dataset' })}
                </p>
              )}
              <ComboboxList<KnowledgeOption>>
                {(item) => (
                  <ComboboxItem
                    key={item.id}
                    value={item}
                    disabled={
                      !selectedIds.has(item.id) &&
                      (!!item.disabled_reason ||
                        (item.id.startsWith('knowledge-fs:') && agentCount >= 10))
                    }
                  >
                    <span className="min-w-0 flex-1">
                      <span className="break-words">{item.label}</span>
                      {item.disabled_reason && (
                        <span className="block system-xs-regular text-text-tertiary">
                          {reason(item)}
                        </span>
                      )}
                    </span>
                    <span className="system-xs-regular text-text-tertiary">{kind(item)}</span>
                    <ComboboxItemIndicator />
                  </ComboboxItem>
                )}
              </ComboboxList>
              {selected.length > 0 && (
                <Button size="small" variant="ghost" onClick={() => onChange([])}>
                  {t(($) => $['operation.clear'], { ns: 'common' })}
                </Button>
              )}
              {catalogue.hasNextPage && (
                <Button
                  className="w-full"
                  loading={catalogue.isFetchingNextPage}
                  onClick={() => void catalogue.fetchNextPage()}
                >
                  {t(($) => $['common.loadMore'], { ns: 'workflow' })}
                </Button>
              )}
            </ComboboxPopup>
          </ComboboxPositioner>
        </ComboboxPortal>
      </Combobox>
    </div>
  )
}
