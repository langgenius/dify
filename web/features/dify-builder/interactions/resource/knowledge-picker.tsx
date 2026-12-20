import type { consoleClient } from '@/service/console'
import { Button } from '@langgenius/dify-ui/button'
import { Field } from '@langgenius/dify-ui/field'
import {
  Select,
  SelectClear,
  SelectEmpty,
  SelectFilterProvider,
  SelectIcon,
  SelectInput,
  SelectInputGroup,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useInfiniteQuery } from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useMemo, useState } from 'react'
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
  const trimmedSearch = search.trim()
  const query = useDebouncedValue(trimmedSearch, 200)
  const catalogue = useInfiniteQuery({
    ...consoleQuery.difyBuilder.knowledgeBases.get.infiniteOptions({
      initialPageParam: 1,
      input: (page) => ({ query: { page, query } }),
      getNextPageParam: (last) => (last.has_more ? last.page + 1 : undefined),
    }),
    enabled: open,
  })
  const items = useMemo(
    () => catalogue.data?.pages.flatMap((page) => page.data) ?? [],
    [catalogue.data],
  )
  const knownItems = useMemo(() => {
    const byId = new Map<string, KnowledgeOption>()
    for (const item of selected) byId.set(item.id, item)
    for (const item of items) byId.set(item.id, item)
    return Array.from(byId.values(), (item) => ({ value: item, label: item.label }))
  }, [items, selected])
  const selectedIds = new Set(selected.map((item) => item.id))
  const agentCount = selected.filter((item) => item.id.startsWith('knowledge-fs:')).length
  const title = t(($) => $['nodes.knowledgeRetrieval.knowledge'], { ns: 'workflow' })
  const isSearchPending = catalogue.isPending || trimmedSearch !== query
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
    <Field className="mt-2">
      <SelectFilterProvider
        filter={null}
        value={search}
        onValueChange={(nextValue, eventDetails) => {
          if (eventDetails.isItemPress) {
            eventDetails.cancel()
            return
          }
          setSearch(nextValue)
        }}
      >
        <Select<KnowledgeOption, true>
          multiple
          items={knownItems}
          value={selected}
          onValueChange={(nextValue) => onChange(nextValue)}
          itemToStringLabel={(item) => item.label}
          isItemEqualToValue={(a, b) => a.id === b.id}
          open={open}
          onOpenChange={setOpen}
          disabled={busy}
        >
          <SelectLabel className="py-0 system-xs-medium">{title}</SelectLabel>
          <SelectTrigger className="h-auto min-h-9 gap-2 py-1.5 ps-2 pe-2">
            <SelectValue<
              KnowledgeOption,
              true
            > className="not-data-placeholder:flex not-data-placeholder:flex-wrap not-data-placeholder:gap-1 not-data-placeholder:overflow-visible not-data-placeholder:whitespace-normal">
              {(values) =>
                values?.length
                  ? values.map((item) => (
                      <span
                        key={item.id}
                        className="rounded-md bg-background-default px-1.5 py-0.5 system-xs-medium text-text-primary"
                      >
                        {item.label} <span className="text-text-tertiary">{kind(item)}</span>
                      </span>
                    ))
                  : t(($) => $['operation.search'], { ns: 'common' })
              }
            </SelectValue>
            <SelectIcon />
          </SelectTrigger>
          <SelectPortal>
            <SelectPositioner>
              <SelectPopup className="w-(--anchor-width)">
                <SelectInputGroup>
                  <span
                    aria-hidden="true"
                    className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
                  />
                  <SelectInput
                    aria-label={t(($) => $['operation.search'], { ns: 'common' })}
                    placeholder={t(($) => $['placeholder.search'], { ns: 'common' })}
                    enterKeyHint="search"
                  />
                  <SelectClear />
                </SelectInputGroup>
                {catalogue.isError ? (
                  <div className="flex flex-col items-start gap-2 px-3 pb-2">
                    <p role="alert" className="system-sm-regular text-text-secondary">
                      {t(($) => $['dynamicSelect.error'], { ns: 'common' })}
                    </p>
                    <Button type="button" size="sm" onClick={() => void catalogue.refetch()}>
                      {t(($) => $['operation.retry'], { ns: 'common' })}
                    </Button>
                  </div>
                ) : (
                  <SelectEmpty>
                    {isSearchPending
                      ? t(($) => $.loading, { ns: 'common' })
                      : trimmedSearch
                        ? t(($) => $['dataSource.notion.selector.noSearchResult'], { ns: 'common' })
                        : t(($) => $['firstEmpty.noCreatePermission'], { ns: 'dataset' })}
                  </SelectEmpty>
                )}
                <SelectList>
                  {items.map((item) => (
                    <SelectItem<KnowledgeOption>
                      key={item.id}
                      value={item}
                      disabled={
                        !selectedIds.has(item.id) &&
                        (!!item.disabled_reason ||
                          (item.id.startsWith('knowledge-fs:') && agentCount >= 10))
                      }
                      className="h-auto min-h-8 gap-2 py-1.5"
                    >
                      <span className="min-w-0 flex-1">
                        <SelectItemText className="me-0 block wrap-break-word text-clip whitespace-normal">
                          {item.label}
                        </SelectItemText>
                        {item.disabled_reason ? (
                          <span className="block system-xs-regular text-text-tertiary">
                            {reason(item)}
                          </span>
                        ) : null}
                      </span>
                      <span className="shrink-0 system-xs-regular text-text-tertiary">
                        {kind(item)}
                      </span>
                      <SelectItemIndicator />
                    </SelectItem>
                  ))}
                </SelectList>
                {selected.length > 0 || catalogue.hasNextPage ? (
                  <div className="flex flex-col gap-1 border-t border-divider-subtle p-1.5">
                    {selected.length > 0 ? (
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        className="self-start"
                        onClick={() => onChange([])}
                      >
                        {t(($) => $['operation.clear'], { ns: 'common' })}
                      </Button>
                    ) : null}
                    {catalogue.hasNextPage ? (
                      <Button
                        type="button"
                        className="w-full"
                        loading={catalogue.isFetchingNextPage}
                        onClick={() => void catalogue.fetchNextPage()}
                      >
                        {t(($) => $['common.loadMore'], { ns: 'workflow' })}
                      </Button>
                    ) : null}
                  </div>
                ) : null}
              </SelectPopup>
            </SelectPositioner>
          </SelectPortal>
        </Select>
      </SelectFilterProvider>
    </Field>
  )
}
