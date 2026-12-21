'use client'

import type { DialogContentProps, DialogProps } from '@langgenius/dify-ui/dialog'
import type { UseInfiniteQueryResult } from '@tanstack/react-query'
import { Button } from '@langgenius/dify-ui/button'
import {
  Combobox,
  ComboboxChip,
  ComboboxChipRemove,
  ComboboxChips,
  ComboboxCollection,
  ComboboxEmpty,
  ComboboxGroup,
  ComboboxGroupLabel,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxInputTrigger,
  ComboboxItem,
  ComboboxItemIndicator,
  ComboboxItemText,
  ComboboxList,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
  ComboboxSeparator,
  ComboboxStatus,
  ComboboxValue,
} from '@langgenius/dify-ui/combobox'
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useDirection } from '@langgenius/dify-ui/direction-provider'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Radio, RadioGroup } from '@langgenius/dify-ui/radio-group'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'

type Scope = 'all' | 'specific'
// Legacy knowledge bases (datasets) and KnowledgeFS spaces live in different tables, so
// a selection keeps track of which kind each entry is and reports the ids separately.
type KnowledgeBaseKind = 'dataset' | 'knowledge_space'
type SelectedKb = { id: string; name: string; kind: KnowledgeBaseKind }

export type DatasetApiKeyScopeSelection = {
  datasetIds: string[]
  knowledgeSpaceIds: string[]
}

const PICKER_PAGE_SIZE = 20

const getKbKey = (kb: SelectedKb) => `${kb.kind}:${kb.id}`
const getKbLabel = (kb: SelectedKb) => kb.name
const isKbEqual = (item: SelectedKb, value: SelectedKb) =>
  item.kind === value.kind && item.id === value.id

function renderPickerOption(kb: SelectedKb) {
  return (
    <ComboboxItem<SelectedKb> key={getKbKey(kb)} value={kb}>
      <ComboboxItemText>{kb.name}</ComboboxItemText>
      <ComboboxItemIndicator />
    </ComboboxItem>
  )
}

type DatasetScopeDialogProps = Required<Pick<DialogProps, 'open' | 'onOpenChange'>> &
  Pick<DialogContentProps, 'finalFocus'> & {
    isCreating: boolean
    createDisabled: boolean
    // Emits the knowledge-base ids to scope the new key to, split by kind. Both lists empty
    // means the key can access every knowledge base in the workspace (the "all" scope).
    onConfirm: (selection: DatasetApiKeyScopeSelection) => void
  }

export function DatasetScopeDialog({
  open,
  finalFocus,
  onOpenChange,
  ...props
}: DatasetScopeDialogProps) {
  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen, details) => {
        if (!nextOpen && props.isCreating) details.cancel()
        else onOpenChange(nextOpen, details)
      }}
    >
      <DialogContent finalFocus={finalFocus} className="w-140">
        <DatasetScopeContent {...props} />
      </DialogContent>
    </Dialog>
  )
}

type PickerPageQuery = Pick<
  UseInfiniteQueryResult,
  | 'fetchNextPage'
  | 'hasNextPage'
  | 'isError'
  | 'isFetchNextPageError'
  | 'isFetchingNextPage'
  | 'isRefetching'
  | 'refetch'
>

// Each picker source pages independently: a failed source shows its own retry, and a source with
// more matches offers the next page so every match stays selectable.
function PickerPagination({
  query,
  errorLabel,
  loadMoreLabel,
  onSettled,
}: {
  query: PickerPageQuery
  errorLabel: string
  loadMoreLabel: string
  // Returns focus to the picker input once the pagination control may have unmounted.
  onSettled: () => void
}) {
  const { t } = useTranslation(['common'])

  if (query.isError) {
    const retry = async () => {
      await (query.isFetchNextPageError ? query.fetchNextPage() : query.refetch())
      onSettled()
    }
    return (
      <div
        role="alert"
        className="flex items-center justify-between gap-2 px-3 py-2 system-xs-regular text-text-destructive"
      >
        <span className="min-w-0">{errorLabel}</span>
        <Button
          size="sm"
          className="shrink-0"
          loading={query.isRefetching || query.isFetchingNextPage}
          onClick={() => void retry()}
        >
          {t(($) => $['operation.retry'], { ns: 'common' })}
        </Button>
      </div>
    )
  }

  if (!query.hasNextPage) return null

  const loadMore = async () => {
    await query.fetchNextPage()
    onSettled()
  }

  return (
    <div className="px-1 pb-1">
      <Button
        variant="ghost"
        size="sm"
        className="w-full"
        loading={query.isFetchingNextPage}
        disabled={query.isFetchingNextPage}
        onClick={() => void loadMore()}
      >
        {loadMoreLabel}
      </Button>
    </div>
  )
}

function DatasetScopeContent({
  isCreating,
  createDisabled,
  onConfirm,
}: Omit<DatasetScopeDialogProps, 'open' | 'finalFocus' | 'onOpenChange'>) {
  const { t } = useTranslation(['appApi', 'common'])
  const direction = useDirection()
  const scopeId = useId()
  const { data: knowledgeFsEnabled = false } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: (features) => features.enable_knowledge_fs,
    }),
  )
  const [scope, setScope] = useState<Scope>('all')
  const [selected, setSelected] = useState<SelectedKb[]>([])
  const [keyword, setKeyword] = useState('')
  const pickerInputRef = useRef<HTMLInputElement>(null)
  const focusPickerInput = () => pickerInputRef.current?.focus()

  const datasetsQuery = useInfiniteQuery(
    consoleQuery.datasets.get.infiniteOptions({
      input: (page: number) => ({ query: { page, ...(keyword ? { keyword } : {}) } }),
      getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
      initialPageParam: 1,
      enabled: scope === 'specific',
      staleTime: 0,
      refetchOnMount: 'always',
    }),
  )
  const datasets = useMemo<SelectedKb[]>(
    () =>
      (datasetsQuery.data?.pages ?? []).flatMap((page) =>
        page.data.map(({ id, name }) => ({ id, name, kind: 'dataset' })),
      ),
    [datasetsQuery.data],
  )
  // KnowledgeFS spaces come from their own list endpoint, which only exists when the
  // workspace has KnowledgeFS enabled.
  const knowledgeSpacesQuery = useInfiniteQuery({
    ...consoleQuery.knowledgeFs.spaces.get.infiniteOptions({
      input: (pageParam) => ({
        query: {
          limit: PICKER_PAGE_SIZE,
          page: pageParam,
          ...(keyword ? { query: keyword } : {}),
        },
      }),
      getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
      initialPageParam: 1,
    }),
    enabled: scope === 'specific' && knowledgeFsEnabled,
  })
  const knowledgeSpaces = useMemo<SelectedKb[]>(
    () =>
      (knowledgeSpacesQuery.data?.pages ?? [])
        .flatMap((page) => page.data)
        .map((space) => ({
          kind: 'knowledge_space',
          id: space.control_space_id,
          name: space.technical_summary?.name ?? space.control_space_id,
        })),
    [knowledgeSpacesQuery.data],
  )
  const pickerItems = useMemo(
    () => (knowledgeFsEnabled ? [...knowledgeSpaces, ...datasets] : datasets),
    [knowledgeFsEnabled, knowledgeSpaces, datasets],
  )
  const isLoading =
    datasetsQuery.isLoading || (knowledgeFsEnabled && knowledgeSpacesQuery.isLoading)
  // "No data" is only true once every enabled lookup succeeded; a failed lookup gets its own
  // error state so it is not mistaken for an empty search.
  const hasLookupError =
    datasetsQuery.isError || (knowledgeFsEnabled && knowledgeSpacesQuery.isError)
  const selectedLabel = t(($) => $['apiKeyModal.selectedKnowledgeBases'], { ns: 'appApi' })
  const searchLabel = t(($) => $['apiKeyModal.searchKnowledgeBases'], { ns: 'appApi' })
  const knowledgeSpaceBadge = t(($) => $['apiKeyModal.knowledgeSpaceBadge'], { ns: 'appApi' })
  const chipRemoveHint = t(($) => $['apiKeyModal.chipRemoveHint'], { ns: 'appApi' })
  const chipFocusHint =
    direction === 'rtl'
      ? t(($) => $['apiKeyModal.chipFocusHintRtl'], { ns: 'appApi' })
      : t(($) => $['apiKeyModal.chipFocusHintLtr'], { ns: 'appApi' })

  const canCreate = !createDisabled && (scope === 'all' || selected.length > 0)

  const handleConfirm = () => {
    if (!canCreate || isCreating) return
    if (scope !== 'specific') {
      onConfirm({ datasetIds: [], knowledgeSpaceIds: [] })
      return
    }
    onConfirm({
      datasetIds: selected.filter((kb) => kb.kind === 'dataset').map((kb) => kb.id),
      knowledgeSpaceIds: selected.filter((kb) => kb.kind === 'knowledge_space').map((kb) => kb.id),
    })
  }

  return (
    <form
      className="contents"
      onSubmit={(event) => {
        event.preventDefault()
        handleConfirm()
      }}
    >
      <DialogHeader>
        <DialogTitle>{t(($) => $['apiKeyModal.addTitle'], { ns: 'appApi' })}</DialogTitle>
        <DialogDescription>
          {t(($) => $['apiKeyModal.addSubtitle'], { ns: 'appApi' })}
        </DialogDescription>
        <DialogHeaderCloseButton
          aria-label={t(($) => $['operation.close'], { ns: 'common' })}
          disabled={isCreating}
        />
      </DialogHeader>

      <DialogBody className="flex flex-col gap-3">
        <div id={scopeId} className="system-sm-semibold text-text-secondary">
          {t(($) => $['apiKeyModal.knowledgeBaseAccess'], { ns: 'appApi' })}
        </div>
        <RadioGroup<Scope>
          name="knowledgeBaseScope"
          aria-labelledby={scopeId}
          disabled={isCreating}
          value={scope}
          onValueChange={setScope}
        >
          <div className="flex flex-col gap-3">
            <label htmlFor={`${scopeId}-all`} className="flex cursor-pointer items-start gap-2">
              <Radio id={`${scopeId}-all`} value="all" className="mt-0.5" />
              <div className="flex flex-col">
                <span className="system-sm-medium text-text-secondary">
                  {t(($) => $['apiKeyModal.scopeAllDatasets'], { ns: 'appApi' })}
                </span>
                <span className="system-xs-regular text-text-tertiary">
                  {t(($) => $['apiKeyModal.scopeAllDatasetsTip'], { ns: 'appApi' })}
                </span>
              </div>
            </label>
            <label
              htmlFor={`${scopeId}-specific`}
              className="flex cursor-pointer items-start gap-2"
            >
              <Radio id={`${scopeId}-specific`} value="specific" className="mt-0.5" />
              <div className="flex flex-col">
                <span className="system-sm-medium text-text-secondary">
                  {t(($) => $['apiKeyModal.scopeSpecificDatasets'], { ns: 'appApi' })}
                </span>
                <span className="system-xs-regular text-text-tertiary">
                  {t(($) => $['apiKeyModal.scopeSpecificDatasetsTip'], { ns: 'appApi' })}
                </span>
              </div>
            </label>
          </div>
        </RadioGroup>

        {scope === 'specific' && (
          <Field name="knowledgeBases">
            <FieldLabel>{selectedLabel}</FieldLabel>
            <Combobox<SelectedKb, true>
              multiple
              disabled={isCreating}
              items={pickerItems}
              filter={null}
              value={selected}
              inputValue={keyword}
              itemToStringLabel={getKbLabel}
              isItemEqualToValue={isKbEqual}
              onValueChange={setSelected}
              onInputValueChange={setKeyword}
            >
              <ComboboxInputGroup className="py-1">
                <ComboboxValue<SelectedKb, true>>
                  {(selectedValues) => {
                    const selectedKbs = selectedValues ?? []
                    return (
                      <ComboboxChips
                        aria-label={selectedKbs.length > 0 ? selectedLabel : undefined}
                      >
                        {selectedKbs.map((kb) => (
                          <ComboboxChip
                            key={getKbKey(kb)}
                            aria-label={
                              kb.kind === 'knowledge_space'
                                ? `${kb.name} (${knowledgeSpaceBadge})`
                                : kb.name
                            }
                            aria-description={chipRemoveHint}
                          >
                            <span className="max-w-40 truncate">{kb.name}</span>
                            {kb.kind === 'knowledge_space' && (
                              <span className="shrink-0 rounded-sm bg-components-badge-bg-gray-soft px-1 system-2xs-medium-uppercase text-text-tertiary">
                                {knowledgeSpaceBadge}
                              </span>
                            )}
                            <ComboboxChipRemove
                              aria-label={`${t(($) => $['operation.remove'], { ns: 'common' })} ${kb.name}`}
                            />
                          </ComboboxChip>
                        ))}
                        <ComboboxInput
                          ref={pickerInputRef}
                          placeholder={selectedKbs.length > 0 ? '' : searchLabel}
                          aria-description={
                            selectedKbs.length > 0
                              ? `${t(($) => $['apiKeyModal.selectedKnowledgeBasesCount'], {
                                  ns: 'appApi',
                                  count: selectedKbs.length,
                                })} ${chipFocusHint}`
                              : undefined
                          }
                          className="min-w-12 flex-1 py-0.5"
                        />
                      </ComboboxChips>
                    )
                  }}
                </ComboboxValue>
                <ComboboxInputTrigger aria-label={searchLabel} />
              </ComboboxInputGroup>
              <ComboboxPortal>
                <ComboboxPositioner>
                  <ComboboxPopup className="max-w-(--available-width)">
                    <ComboboxStatus>
                      {isLoading ? t(($) => $.loading, { ns: 'common' }) : null}
                    </ComboboxStatus>
                    <ComboboxList<SelectedKb>
                      aria-label={t(($) => $['apiKeyModal.scopeSpecificDatasets'], {
                        ns: 'appApi',
                      })}
                    >
                      {knowledgeFsEnabled ? (
                        <>
                          {knowledgeSpaces.length > 0 && (
                            <ComboboxGroup items={knowledgeSpaces}>
                              <ComboboxGroupLabel>
                                {t(($) => $['apiKeyModal.pickerKnowledgeSpaces'], {
                                  ns: 'appApi',
                                })}
                              </ComboboxGroupLabel>
                              <ComboboxCollection<SelectedKb>>
                                {renderPickerOption}
                              </ComboboxCollection>
                            </ComboboxGroup>
                          )}
                          {datasets.length > 0 && (
                            <ComboboxGroup items={datasets}>
                              {knowledgeSpaces.length > 0 && <ComboboxSeparator />}
                              <ComboboxGroupLabel>
                                {t(($) => $['apiKeyModal.pickerLegacyDatasets'], { ns: 'appApi' })}
                              </ComboboxGroupLabel>
                              <ComboboxCollection<SelectedKb>>
                                {renderPickerOption}
                              </ComboboxCollection>
                            </ComboboxGroup>
                          )}
                        </>
                      ) : (
                        <ComboboxCollection<SelectedKb>>{renderPickerOption}</ComboboxCollection>
                      )}
                    </ComboboxList>
                    <ComboboxEmpty>
                      {isLoading || hasLookupError ? null : t(($) => $.noData, { ns: 'common' })}
                    </ComboboxEmpty>
                    {knowledgeFsEnabled && (
                      <PickerPagination
                        query={knowledgeSpacesQuery}
                        errorLabel={t(($) => $['apiKeyModal.loadKnowledgeSpacesError'], {
                          ns: 'appApi',
                        })}
                        loadMoreLabel={t(($) => $['apiKeyModal.loadMoreKnowledgeSpaces'], {
                          ns: 'appApi',
                        })}
                        onSettled={focusPickerInput}
                      />
                    )}
                    <PickerPagination
                      query={datasetsQuery}
                      errorLabel={t(($) => $['apiKeyModal.loadDatasetsError'], { ns: 'appApi' })}
                      loadMoreLabel={t(($) => $['apiKeyModal.loadMoreDatasets'], {
                        ns: 'appApi',
                      })}
                      onSettled={focusPickerInput}
                    />
                  </ComboboxPopup>
                </ComboboxPositioner>
              </ComboboxPortal>
            </Combobox>
          </Field>
        )}
      </DialogBody>

      <DialogFooter>
        <DialogClose render={<Button variant="secondary" disabled={isCreating} />}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </DialogClose>
        <Button variant="primary" type="submit" disabled={!canCreate} loading={isCreating}>
          {t(($) => $['operation.create'], { ns: 'common' })}
        </Button>
      </DialogFooter>
    </form>
  )
}
