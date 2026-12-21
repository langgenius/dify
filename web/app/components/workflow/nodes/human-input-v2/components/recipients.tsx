'use client'

import type { ContactOption } from '@dify/contracts/api/console/workspaces/types.gen'
import type { HumanInputV2Recipient } from '../types'
import type { Node, Var } from '@/app/components/workflow/types'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Combobox,
  ComboboxChip,
  ComboboxChipRemove,
  ComboboxChips,
  ComboboxChipText,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxItem,
  ComboboxItemText,
  ComboboxList,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
  ComboboxSeparator,
  ComboboxStatus,
  ComboboxValue,
  createComboboxItems,
} from '@langgenius/dify-ui/combobox'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { SegmentedControl, SegmentedControlItem } from '@langgenius/dify-ui/segmented-control'
import { SpinnerIcon } from '@langgenius/dify-ui/spinner'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { skipToken, useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useAtomValue } from 'jotai'
import { Fragment, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { WorkspaceAvatar } from '@/app/components/base/workspace-avatar'
import VarReferencePicker from '@/app/components/workflow/nodes/_base/components/variable/var-reference-picker'
import VariableLabelInEditor from '@/app/components/workflow/nodes/_base/components/variable/variable-label/variable-label-in-editor'
import { VarType } from '@/app/components/workflow/types'
import { currentWorkspaceAtom, isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { selectIMCentrallyManaged } from '@/features/contacts/im-capability'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { isImeComposing } from '@/utils/ime'
import { getContactRecipientQueryOptions } from '../contact-queries'
import {
  addRecipient,
  findConflictingContact,
  getRecipientCanonicalKey,
  getRecipientValidationError,
  hasDuplicateRecipients,
  replaceContactRecipient,
} from '../recipient-utils'
import { ContactOptionItem } from './contact-option-item'
import { InitiatorAvatar, RecipientAvatar } from './recipient-avatar'
import { RecipientContactPreview } from './recipient-contact-preview'

type RecipientsProps = {
  nodeId: string
  value: HumanInputV2Recipient[]
  onChange: (value: HumanInputV2Recipient[]) => void
  readonly: boolean
  isTriggerMode: boolean
  availableNodes?: Node[]
}
type SourceFilter = 'all' | ContactOption['type']
type RecipientItem = {
  key: string
  label: string
  recipient: HumanInputV2Recipient
  contact?: ContactOption
}
type PickerAction = { key: string; action: 'add-email' | 'retry' | 'load-more'; label: string }
type PickerItem = RecipientItem | PickerAction
const recipientTintClassName: Partial<Record<HumanInputV2Recipient['type'], string>> = {
  initiator:
    'border-util-colors-indigo-indigo-200 bg-util-colors-indigo-indigo-100 system-xs-medium text-util-colors-indigo-indigo-700',
  all_workspace_contacts:
    'border-util-colors-indigo-indigo-200 bg-util-colors-indigo-indigo-100 system-xs-medium text-util-colors-indigo-indigo-700',
  dynamic_email: 'border-transparent bg-util-colors-blue-blue-50 text-text-accent',
}
const actionIconClassName: Record<PickerAction['action'], string> = {
  'add-email': 'i-ri-mail-add-line',
  'load-more': 'i-ri-arrow-down-line',
  retry: 'i-ri-refresh-line',
}
const sourceFilters: SourceFilter[] = ['all', 'workspace', 'platform', 'external']
const getContactLabel = (contact: ContactOption) =>
  contact.email ? `${contact.name} · ${contact.email}` : contact.name

const RecipientsContent = ({
  nodeId,
  value,
  onChange,
  readonly,
  isTriggerMode,
  availableNodes = [],
  workspaceId,
  workspaceName,
}: RecipientsProps & {
  workspaceId: string
  workspaceName: string
}) => {
  const { t } = useTranslation(['workflow', 'contacts', 'common'])
  const describeRequestError = useRequestErrorDescriber()
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const keyword = useDebouncedValue(query.trim(), 300)
  const isDebouncing = keyword !== query.trim()
  const [source, setSource] = useState<SourceFilter>('all')
  const [emailError, setEmailError] = useState(false)
  const [highlight, setHighlight] = useState<{ key: string; row?: Element }>()
  const listRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const activeSourceRef = useRef<HTMLButtonElement>(null)
  const variableTriggerRef = useRef<HTMLButtonElement>(null)
  const isWorkspaceManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const contactIds = value.flatMap((recipient) =>
    recipient.type === 'contact' ? [recipient.contact_id] : [],
  )
  const resolved = useQuery(getContactRecipientQueryOptions(workspaceId, contactIds))
  const features = useQuery(
    consoleQuery.features.get.queryOptions({ select: selectIMCentrallyManaged, retry: false }),
  )
  const centrallyManaged = features.isSuccess && features.data
  const activeSource = source === 'platform' && !centrallyManaged ? 'all' : source
  const operation = consoleQuery.workspaces.current.humanInput.v2.contactOptions.get
  const searchInput = workspaceId
    ? (page: number) => ({ query: { keyword, page, limit: 20 } })
    : skipToken
  const search = useInfiniteQuery(
    operation.infiniteOptions({
      input: searchInput,
      queryKey: [
        ...operation.infiniteKey({ input: searchInput, initialPageParam: 1 }),
        { workspaceId },
      ],
      initialPageParam: 1,
      getNextPageParam: (page) => (page.page * page.limit < page.total ? page.page + 1 : undefined),
      enabled: open,
      meta: { errorToast: false },
      retry: false,
    }),
  )
  const { selectedItems, results, options, itemMap, items } = useMemo(() => {
    const contacts = search.data?.pages.flatMap((page) => page.data) ?? []
    const selectedContacts = resolved.data?.data ?? []
    const contactMap = new Map(
      [...contacts, ...selectedContacts].map((contact) => [contact.id, contact]),
    )
    const labelFor = (recipient: HumanInputV2Recipient) => {
      switch (recipient.type) {
        case 'contact':
          return contactMap.has(recipient.contact_id)
            ? getContactLabel(contactMap.get(recipient.contact_id)!)
            : resolved.isSuccess
              ? t(($) => $['details.notFound'], { ns: 'contacts' })
              : t(
                  ($) =>
                    $[
                      resolved.isError
                        ? 'nodes.humanInputV2.recipients.loadError'
                        : 'nodes.humanInputV2.recipients.loading'
                    ],
                  { ns: 'workflow' },
                )
        case 'initiator':
          return t(($) => $['nodes.humanInputV2.recipients.type.initiator'], { ns: 'workflow' })
        case 'all_workspace_contacts':
          return (
            workspaceName ||
            t(($) => $['nodes.humanInputV2.recipients.allWorkspaceContacts'], { ns: 'workflow' })
          )
        case 'onetime_email':
          return recipient.email
        case 'dynamic_email':
          return [
            availableNodes.find((node) => node.id === recipient.selector[0])?.data.title,
            ...recipient.selector.slice(1),
          ]
            .filter(Boolean)
            .join(' / ')
      }
    }
    const occurrences = new Map<string, number>()
    const selectedItems: RecipientItem[] = value.map((recipient, index) => {
      const canonical = getRecipientCanonicalKey(recipient) ?? `invalid:${index}`
      const occurrence = occurrences.get(canonical) ?? 0
      occurrences.set(canonical, occurrence + 1)
      return {
        key: occurrence ? `${canonical}:duplicate:${occurrence}` : canonical,
        label: labelFor(recipient),
        recipient,
        contact: recipient.type === 'contact' ? contactMap.get(recipient.contact_id) : undefined,
      }
    })
    const specialRecipients: HumanInputV2Recipient[] =
      activeSource === 'all'
        ? [{ type: 'initiator' }, { type: 'all_workspace_contacts' }]
        : activeSource === 'workspace'
          ? [{ type: 'all_workspace_contacts' }]
          : []
    const results: RecipientItem[] = [
      ...contacts
        .filter((contact) => activeSource === 'all' || contact.type === activeSource)
        .map((contact) => ({
          key: `contact:${contact.id}`,
          label: getContactLabel(contact),
          recipient: { type: 'contact' as const, contact_id: contact.id },
          contact,
        })),
      ...specialRecipients
        .filter(
          (recipient) =>
            !query.trim() ||
            // A name match must not take Enter from contacts that have not loaded.
            (search.data &&
              labelFor(recipient).toLocaleLowerCase().includes(query.trim().toLocaleLowerCase())),
        )
        .map((recipient) => ({ key: recipient.type, label: labelFor(recipient), recipient })),
    ]
    const email = query.trim().toLocaleLowerCase()
    const exactMatch = results.find(
      ({ contact }) => email && contact?.email?.toLocaleLowerCase() === email,
    )
    const options: PickerItem[] = [
      ...(exactMatch ? [exactMatch] : []),
      ...(query.includes('@') && !exactMatch
        ? [
            {
              key: 'add-email',
              action: 'add-email' as const,
              label: t(($) => $['nodes.humanInputV2.recipients.addEmail'], {
                ns: 'workflow',
                email: query.trim(),
              }),
            },
          ]
        : []),
      ...results.filter((item) => item !== exactMatch),
      ...(search.isError
        ? [
            {
              key: 'retry',
              action: 'retry' as const,
              label: t(($) => $['operation.retry'], { ns: 'common' }),
            },
          ]
        : search.hasNextPage
          ? [
              {
                // A key per page keeps the highlight in place instead of following the action.
                key: `load-more:${search.data?.pages.length}`,
                action: 'load-more' as const,
                label: t(($) => $['common.loadMore'], { ns: 'workflow' }),
              },
            ]
          : []),
    ]
    const itemMap = new Map<string, PickerItem>(
      [...options, ...selectedItems].map((item) => [item.key, item]),
    )
    const items = createComboboxItems<PickerItem, string>([...itemMap.values()], {
      getValue: (item) => item.key,
      getLabel: (item) => item.label,
    })
    return { selectedItems, results, options, itemMap, items }
  }, [
    search.data,
    search.isError,
    search.hasNextPage,
    resolved.data,
    resolved.isSuccess,
    resolved.isError,
    value,
    activeSource,
    query,
    availableNodes,
    t,
    workspaceName,
  ])
  const workspaceContacts = consoleQuery.workspaces.current.humanInput.v2.contacts.get
  const workspaceCountInput =
    workspaceId &&
    isWorkspaceManager &&
    (value.some((recipient) => recipient.type === 'all_workspace_contacts') ||
      (open && results.some(({ recipient }) => recipient.type === 'all_workspace_contacts')))
      ? { query: { group: 'workspace' as const, page: 1, limit: 1 } }
      : skipToken

  // Optional count badge; it is hidden when the count cannot load.
  const { data: workspaceContactCount } = useQuery(
    workspaceContacts.queryOptions({
      input: workspaceCountInput,
      queryKey: [...workspaceContacts.queryKey({ input: workspaceCountInput }), { workspaceId }],
      select: (response) => response.total,
      meta: { errorToast: false },
      retry: false,
    }),
  )
  const selectedContacts = selectedItems.flatMap((item) => (item.contact ? [item.contact] : []))
  const selectedKeys = selectedItems.map((item) => item.key)
  const isUnavailableInitiator = (recipient: HumanInputV2Recipient) =>
    isTriggerMode && recipient.type === 'initiator'
  const initiatorUnavailableMessage = t(
    ($) => $['nodes.humanInputV2.recipients.initiatorUnavailableInTriggerWorkflow'],
    { ns: 'workflow' },
  )
  const initiatorUnavailableId = `${nodeId}-initiator-unavailable`
  const initiatorOptionDescription = isTriggerMode
    ? initiatorUnavailableMessage
    : t(($) => $['nodes.humanInputV2.recipients.initiatorDescription'], { ns: 'workflow' })
  const workspaceOptionDescription = workspaceName
    ? t(($) => $['nodes.humanInputV2.recipients.allWorkspaceContactsSubtitle'], {
        ns: 'workflow',
        workspaceName,
      })
    : t(($) => $['nodes.humanInputV2.recipients.allWorkspaceContactsDescription'], {
        ns: 'workflow',
      })
  const commit = (next: HumanInputV2Recipient[]) => {
    if (readonly) return
    onChange(next)
    setQuery('')
    setEmailError(false)
    setOpen(false)
  }
  const addEmail = () => {
    const additions: HumanInputV2Recipient[] = query
      .split(',')
      .map((email) => ({ type: 'onetime_email', email: email.trim() }))
    if (
      additions.some((recipient) => getRecipientValidationError(recipient)) ||
      hasDuplicateRecipients([...value, ...additions])
    ) {
      setEmailError(true)
      inputRef.current?.focus()
      return
    }
    commit([...value, ...additions])
  }
  const sourceLabel = (source: ContactOption['type']) =>
    source === 'platform'
      ? t(($) => $['type.platform'], { ns: 'contacts' })
      : t(($) => $[`nodes.humanInputV2.recipients.contactSource.${source}`], { ns: 'workflow' })
  const findConflict = (contact: ContactOption) =>
    findConflictingContact(value, contact, selectedContacts)
  const isAdded = (recipient: HumanInputV2Recipient) =>
    value.some(
      (selected) => getRecipientCanonicalKey(selected) === getRecipientCanonicalKey(recipient),
    )
  const isDisabled = (item: PickerItem) =>
    'action' in item
      ? item.action !== 'add-email' && search.isFetchingNextPage
      : isAdded(item.recipient) || isUnavailableInitiator(item.recipient)
  const choose = (item: PickerItem) => {
    if ('action' in item) {
      if (item.action === 'add-email') addEmail()
      else if (item.action === 'load-more' || search.isFetchNextPageError)
        void search.fetchNextPage()
      else void search.refetch()
      return
    }
    const conflict = item.contact && findConflict(item.contact)
    commit(
      item.contact && conflict
        ? replaceContactRecipient(value, conflict.id, item.contact.id)
        : addRecipient(value, item.recipient),
    )
  }
  const submitQuery = () => {
    if (isDebouncing || search.isPending) {
      if (query.includes('@')) addEmail()
      return
    }
    const item = options[0]
    if (!item) addEmail()
    else if (!isDisabled(item)) choose(item)
  }
  const previewed = highlight?.row && results.find((item) => item.key === highlight.key)?.contact
  const inputHint = t(($) => $['nodes.humanInputV2.recipients.selectionHint'], {
    ns: 'workflow',
    count: value.length,
  })
  const invalidMessage = t(($) => $['nodes.humanInputV2.error.recipientInvalid'], {
    ns: 'workflow',
  })

  return (
    <div className="nokey px-4 pt-2">
      <div className="mb-1 flex min-h-6 items-center gap-0.5">
        <h3
          id={`${nodeId}-recipients-label`}
          className="system-sm-semibold-uppercase text-text-secondary"
        >
          {t(($) => $['nodes.humanInputV2.recipients.title'], { ns: 'workflow' })}
        </h3>
        <Infotip>
          <InfotipTrigger
            aria-label={t(($) => $['nodes.humanInputV2.recipients.help'], { ns: 'workflow' })}
          />
          <InfotipContent>
            {t(($) => $['nodes.humanInputV2.recipients.help'], { ns: 'workflow' })}
          </InfotipContent>
        </Infotip>
      </div>
      <Combobox<string, true, PickerItem>
        multiple
        autoHighlight
        modal={false}
        readOnly={readonly}
        items={items}
        filteredItems={isDebouncing ? [] : options}
        filter={null}
        value={selectedKeys}
        inputValue={query}
        open={open}
        onOpenChange={(next, details) => {
          setOpen(next)
          if (!next && details.reason === 'escape-key')
            inputRef.current?.focus({ preventScroll: true })
        }}
        onInputValueChange={(next) => {
          setQuery(next)
          setEmailError(false)
        }}
        onItemHighlighted={(key, details) => {
          // Typing highlights the first match on its own; only a row the user moved to is previewed.
          const row =
            details.reason === 'none'
              ? undefined
              : listRef.current?.querySelectorAll('[role="option"]')[details.index]
          setHighlight(key === undefined ? undefined : { key, row })
        }}
        onValueChange={(next, details) => {
          if (readonly || details.reason === 'escape-key') {
            details.cancel()
            return
          }
          const added = next.find((key) => !selectedKeys.includes(key))
          if (added) {
            const item = itemMap.get(added)
            if (!item) return
            if ('action' in item) details.cancel()
            choose(item)
          } else {
            onChange(
              selectedItems.filter((item) => next.includes(item.key)).map((item) => item.recipient),
            )
            if (details.reason !== 'item-press') setOpen(false)
          }
        }}
      >
        <ComboboxInputGroup className="min-h-20 flex-col items-stretch pb-1.25 data-readonly:opacity-70">
          <ComboboxValue<string, true>>
            {() => (
              <ComboboxChips
                aria-label={
                  value.length
                    ? t(($) => $['nodes.humanInputV2.recipients.title'], { ns: 'workflow' })
                    : undefined
                }
              >
                {selectedItems.map((item, index) => {
                  const recipient = item.recipient
                  const initiatorUnavailable = isUnavailableInitiator(recipient)
                  const invalid =
                    initiatorUnavailable ||
                    !!getRecipientValidationError(recipient) ||
                    value.findIndex(
                      (other) =>
                        getRecipientCanonicalKey(other) === getRecipientCanonicalKey(recipient),
                    ) !== index ||
                    (recipient.type === 'contact' &&
                      resolved.isSuccess &&
                      !(resolved.data?.data ?? []).some(
                        (contact) => contact.id === recipient.contact_id,
                      ))
                  return (
                    <Tooltip key={item.key} disabled={!item.contact}>
                      <TooltipTrigger
                        render={
                          <ComboboxChip
                            {...(readonly && item.contact && { role: 'group', tabIndex: 0 })}
                            aria-label={
                              item.contact
                                ? `${item.label} · ${sourceLabel(item.contact.type)}`
                                : item.label
                            }
                            aria-description={
                              readonly
                                ? undefined
                                : t(($) => $['nodes.humanInputV2.recipients.removeHint'], {
                                    ns: 'workflow',
                                  })
                            }
                            aria-invalid={invalid || undefined}
                            aria-describedby={
                              [
                                initiatorUnavailable
                                  ? initiatorUnavailableId
                                  : invalid
                                    ? `${nodeId}-invalid-${index}`
                                    : undefined,
                                recipient.type === 'contact' && !item.contact
                                  ? `${nodeId}-contact-${index}`
                                  : undefined,
                              ]
                                .filter(Boolean)
                                .join(' ') || undefined
                            }
                            className={cn(
                              'gap-1 rounded-full ps-1',
                              recipientTintClassName[recipient.type],
                            )}
                          />
                        }
                      >
                        {recipient.type === 'initiator' && <InitiatorAvatar size="xxs" />}
                        {recipient.type === 'onetime_email' && !invalid && (
                          <RecipientAvatar
                            identity={recipient.email.trim().toLocaleLowerCase()}
                            name={recipient.email}
                            size="xxs"
                          />
                        )}
                        {invalid && (
                          <span className="i-ri-error-warning-fill size-3.5 shrink-0" aria-hidden />
                        )}
                        {item.contact && (
                          <RecipientAvatar
                            identity={item.contact.id}
                            name={item.contact.name}
                            avatar={item.contact.avatar_url}
                            size="xxs"
                          />
                        )}
                        {recipient.type === 'all_workspace_contacts' && workspaceName && (
                          <span aria-hidden>
                            <WorkspaceAvatar
                              name={workspaceName}
                              size="xs"
                              className="size-4 rounded-full"
                            />
                          </span>
                        )}
                        {recipient.type === 'dynamic_email' ? (
                          <VariableLabelInEditor
                            variables={recipient.selector}
                            nodeType={
                              availableNodes.find((node) => node.id === recipient.selector[0])?.data
                                .type
                            }
                            nodeTitle={
                              availableNodes.find((node) => node.id === recipient.selector[0])?.data
                                .title
                            }
                          />
                        ) : (
                          <ComboboxChipText>{item.contact?.name ?? item.label}</ComboboxChipText>
                        )}
                        {recipient.type === 'all_workspace_contacts' &&
                          workspaceContactCount !== undefined && (
                            <span className="system-xs-regular text-text-tertiary">
                              {workspaceContactCount}
                            </span>
                          )}
                        {invalid && !initiatorUnavailable && (
                          <span id={`${nodeId}-invalid-${index}`} className="sr-only">
                            {invalidMessage}
                          </span>
                        )}
                        {recipient.type === 'contact' && !item.contact && (
                          <span id={`${nodeId}-contact-${index}`} className="sr-only">
                            {recipient.contact_id}
                          </span>
                        )}
                        {!readonly && (
                          <ComboboxChipRemove
                            aria-label={t(($) => $['nodes.humanInputV2.recipients.remove'], {
                              ns: 'workflow',
                              recipient: item.label,
                            })}
                          />
                        )}
                      </TooltipTrigger>
                      {item.contact && (
                        <TooltipContent className="flex items-center gap-1">
                          <span className="min-w-24 wrap-anywhere">{item.label}</span>
                          <Badge size="xs">{sourceLabel(item.contact.type)}</Badge>
                        </TooltipContent>
                      )}
                    </Tooltip>
                  )
                })}
                {!readonly && (
                  <ComboboxInput
                    ref={inputRef}
                    type="search"
                    className="[&::-webkit-search-cancel-button]:appearance-none"
                    aria-label={t(($) => $['nodes.humanInputV2.recipients.placeholder'], {
                      ns: 'workflow',
                    })}
                    aria-describedby={`${nodeId}-selection-hint${emailError ? ` ${nodeId}-recipient-email-error` : ''}`}
                    aria-invalid={emailError}
                    placeholder={t(($) => $['nodes.humanInputV2.recipients.placeholder'], {
                      ns: 'workflow',
                    })}
                    onKeyDown={(event) => {
                      if (isImeComposing(event)) return
                      if (
                        event.key === 'Tab' &&
                        !event.shiftKey &&
                        open &&
                        activeSourceRef.current
                      ) {
                        event.preventDefault()
                        activeSourceRef.current.focus()
                        return
                      }
                      if (event.key === '/' && !query.trim()) {
                        event.preventDefault()
                        variableTriggerRef.current?.click()
                      }
                      if (event.key === 'Enter' && event.repeat) {
                        event.preventDefault()
                        event.preventBaseUIHandler()
                        return
                      }
                      if (event.key === 'Enter' && query.trim() && (!open || !highlight)) {
                        event.preventDefault()
                        event.preventBaseUIHandler()
                        submitQuery()
                      }
                    }}
                  />
                )}
              </ComboboxChips>
            )}
          </ComboboxValue>
          <p id={`${nodeId}-selection-hint`} className="sr-only">
            {inputHint}
          </p>
          {value.some(isUnavailableInitiator) && (
            <p id={initiatorUnavailableId} className="px-1 system-xs-regular text-text-destructive">
              {initiatorUnavailableMessage}
            </p>
          )}
          {emailError && (
            <p
              id={`${nodeId}-recipient-email-error`}
              role="alert"
              className="px-1 system-xs-regular text-text-destructive"
            >
              {t(($) => $['nodes.humanInputV2.recipients.emailInvalidOrDuplicate'], {
                ns: 'workflow',
              })}
            </p>
          )}
          {!value.length && readonly && (
            <p className="px-1 system-xs-regular text-text-tertiary">
              {t(($) => $['nodes.humanInputV2.recipients.empty'], { ns: 'workflow' })}
            </p>
          )}
          {!readonly && (
            <div className="-ms-1.25 me-0.25 mt-auto flex items-center gap-1 pt-1.5">
              <Button
                variant="ghost"
                size="sm"
                className="text-text-tertiary"
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => {
                  setOpen(true)
                  inputRef.current?.focus()
                }}
              >
                <span className="i-ri-account-circle-line size-3.5" aria-hidden />
                {t(($) => $['nodes.humanInputV2.recipients.addContact'], { ns: 'workflow' })}
              </Button>
              <VarReferencePicker
                className="flex"
                nodeId={nodeId}
                readonly={readonly}
                value={[]}
                isShowNodeName
                filterVar={(variable: Var) =>
                  variable.type === VarType.string || variable.type === VarType.secret
                }
                trigger={
                  <Button
                    ref={variableTriggerRef}
                    variant="ghost"
                    size="sm"
                    className="text-text-tertiary"
                  >
                    <span
                      className="i-custom-vender-line-others-global-variable size-3.5"
                      aria-hidden
                    />
                    {t(($) => $['nodes.humanInputV2.recipients.insertVariable'], {
                      ns: 'workflow',
                    })}
                  </Button>
                }
                onChange={(selector) => {
                  if (Array.isArray(selector))
                    commit(addRecipient(value, { type: 'dynamic_email', selector }))
                }}
              />
              <Infotip>
                <InfotipTrigger
                  className="ms-auto"
                  aria-label={t(($) => $['nodes.humanInputV2.recipients.inputHelp'], {
                    ns: 'workflow',
                  })}
                />
                <InfotipContent>
                  {t(($) => $['nodes.humanInputV2.recipients.inputHelp'], { ns: 'workflow' })}
                </InfotipContent>
              </Infotip>
            </div>
          )}
        </ComboboxInputGroup>
        <ComboboxPortal>
          <ComboboxPositioner align="start">
            <ComboboxPopup className="nokey">
              <SegmentedControl<SourceFilter>
                aria-label={t(($) => $['nodes.humanInputV2.recipients.contactSourceLabel'], {
                  ns: 'workflow',
                })}
                value={activeSource}
                onValueChange={setSource}
                onKeyDown={(event) => {
                  if (event.key !== 'Tab') return
                  inputRef.current?.focus()
                  if (event.shiftKey) event.preventDefault()
                }}
                className="m-1 max-w-[calc(100%-0.5rem)] shrink-0 self-start overflow-x-auto"
              >
                {sourceFilters
                  .filter((filter) => filter !== 'platform' || centrallyManaged)
                  .map((filter) => (
                    <SegmentedControlItem
                      key={filter}
                      value={filter}
                      ref={filter === activeSource ? activeSourceRef : undefined}
                    >
                      {filter === 'all'
                        ? t(($) => $['nodes.humanInputV2.recipients.contactSource.all'], {
                            ns: 'workflow',
                          })
                        : sourceLabel(filter)}
                    </SegmentedControlItem>
                  ))}
              </SegmentedControl>
              <ComboboxStatus
                className={cn(
                  !isDebouncing &&
                    !search.isPending &&
                    !search.isError &&
                    (results.length > 0 || query.includes('@')) &&
                    'sr-only',
                )}
              >
                {isDebouncing || search.isPending
                  ? t(($) => $['nodes.humanInputV2.recipients.loading'], { ns: 'workflow' })
                  : search.isError
                    ? describeRequestError(
                        search.error,
                        t(($) => $['nodes.humanInputV2.recipients.loadError'], { ns: 'workflow' }),
                      )
                    : t(($) => $['nodes.humanInputV2.recipients.resultCount'], {
                        ns: 'workflow',
                        count: results.length,
                      })}
              </ComboboxStatus>
              <ComboboxList<PickerItem> ref={listRef}>
                {(item) => {
                  const disabled = isDisabled(item)
                  if ('action' in item) {
                    return (
                      <ComboboxItem<string>
                        key={item.key}
                        value={item.key}
                        disabled={disabled}
                        className="flex"
                      >
                        <span className="flex size-6 shrink-0 items-center justify-center">
                          {disabled ? (
                            <SpinnerIcon />
                          ) : (
                            <span
                              className={cn(
                                'size-4 text-text-tertiary',
                                actionIconClassName[item.action],
                              )}
                              aria-hidden
                            />
                          )}
                        </span>
                        <ComboboxItemText>{item.label}</ComboboxItemText>
                      </ComboboxItem>
                    )
                  }
                  if (item.contact) {
                    const conflict = disabled ? undefined : findConflict(item.contact)
                    return (
                      <ContactOptionItem
                        key={item.key}
                        value={item.key}
                        contact={item.contact}
                        added={disabled}
                        sourceLabel={sourceLabel(item.contact.type)}
                        conflictMessage={
                          conflict &&
                          t(($) => $['nodes.humanInputV2.recipients.duplicateSource'], {
                            ns: 'workflow',
                            name: conflict.name,
                            source: sourceLabel(conflict.type),
                          })
                        }
                      />
                    )
                  }
                  const isInitiator = item.recipient.type === 'initiator'
                  const initiatorUnavailable = isUnavailableInitiator(item.recipient)
                  const optionLabelId = `${nodeId}-${item.key}-option-label`
                  const optionDescriptionId = `${nodeId}-${item.key}-option-description`
                  const workspaceCountId = `${nodeId}-workspace-option-count`
                  const showWorkspaceCount = !isInitiator && workspaceContactCount !== undefined
                  return (
                    <Fragment key={item.key}>
                      {results[results.indexOf(item) - 1]?.contact && <ComboboxSeparator />}
                      <ComboboxItem<string>
                        value={item.key}
                        disabled={disabled}
                        aria-labelledby={optionLabelId}
                        aria-describedby={
                          showWorkspaceCount
                            ? `${optionDescriptionId} ${workspaceCountId}`
                            : optionDescriptionId
                        }
                        className="group/special py-1 pe-3 data-disabled:opacity-100"
                      >
                        <span
                          className={cn(
                            'flex min-w-0 items-center gap-2',
                            !initiatorUnavailable && 'group-data-disabled/special:opacity-50',
                          )}
                        >
                          {isInitiator ? (
                            <InitiatorAvatar
                              size="sm"
                              className={initiatorUnavailable ? 'opacity-30' : undefined}
                            />
                          ) : (
                            <WorkspaceAvatar name={workspaceName} className="rounded-full" />
                          )}
                          <span className="min-w-0">
                            <span className="flex items-center gap-1">
                              <span
                                id={optionLabelId}
                                className={cn(
                                  'truncate system-sm-medium text-util-colors-indigo-indigo-700',
                                  initiatorUnavailable && 'text-text-disabled',
                                )}
                              >
                                {item.label}
                              </span>
                              {showWorkspaceCount && (
                                <Badge id={workspaceCountId} size="xs">
                                  {workspaceContactCount}
                                </Badge>
                              )}
                            </span>
                            <span
                              id={optionDescriptionId}
                              className="block system-xs-regular wrap-break-word text-text-tertiary"
                            >
                              {isInitiator
                                ? initiatorOptionDescription
                                : workspaceOptionDescription}
                            </span>
                          </span>
                        </span>
                        {isAdded(item.recipient) && (
                          <span className="system-xs-regular text-text-tertiary">
                            {t(($) => $['nodes.humanInputV2.recipients.added'], { ns: 'workflow' })}
                          </span>
                        )}
                      </ComboboxItem>
                    </Fragment>
                  )
                }}
              </ComboboxList>
              <RecipientContactPreview
                preview={
                  previewed && { contact: previewed, sourceLabel: sourceLabel(previewed.type) }
                }
                anchor={highlight?.row}
              />
            </ComboboxPopup>
          </ComboboxPositioner>
        </ComboboxPortal>
      </Combobox>
    </div>
  )
}

const Recipients = (props: RecipientsProps) => {
  const { id, name } = useAtomValue(currentWorkspaceAtom)
  return (
    <RecipientsContent
      key={id}
      {...props}
      readonly={props.readonly || !id}
      workspaceId={id}
      workspaceName={name}
    />
  )
}

export default Recipients
