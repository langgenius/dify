'use client'

import type { ContactOption } from '@dify/contracts/api/console/workspaces/types.gen'
import type { HumanInputV2Recipient } from '../types'
import type { Node, Var } from '@/app/components/workflow/types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Combobox,
  ComboboxChip,
  ComboboxChipRemove,
  ComboboxChips,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxItem,
  ComboboxItemIndicator,
  ComboboxList,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
  ComboboxRow,
  ComboboxStatus,
  ComboboxTrigger,
  ComboboxValue,
  createComboboxItems,
} from '@langgenius/dify-ui/combobox'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Infotip, InfotipContent, InfotipTitle, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { SegmentedControl, SegmentedControlItem } from '@langgenius/dify-ui/segmented-control'
import { skipToken, useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useDebounce } from 'ahooks'
import { useAtomValue } from 'jotai'
import { useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { WorkspaceAvatar } from '@/app/components/base/workspace-avatar'
import VarReferencePicker from '@/app/components/workflow/nodes/_base/components/variable/var-reference-picker'
import { VariableLabelInEditor } from '@/app/components/workflow/nodes/_base/components/variable/variable-label'
import { VarType } from '@/app/components/workflow/types'
import { currentWorkspaceAtom } from '@/context/workspace-state'
import { selectIMCentrallyManaged } from '@/features/contacts/im-capability'
import { canViewContactsAtom } from '@/features/contacts/permissions'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { getContactRecipientQueryOptions } from '../contact-queries'
import {
  addRecipient,
  findConflictingContact,
  getRecipientCanonicalKey,
  getRecipientValidationError,
  hasDuplicateRecipients,
  replaceContactRecipient,
} from '../recipient-utils'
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
type SourceFilter = 'all' | 'workspace' | 'organization' | 'external'
type RecipientItem = {
  key: string
  label: string
  recipient: HumanInputV2Recipient
  contact?: ContactOption
}
const sourceFilters: SourceFilter[] = ['all', 'workspace', 'organization', 'external']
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
  const keyword = useDebounce(query.trim(), { wait: 300 })
  const isDebouncing = keyword !== query.trim()
  const [source, setSource] = useState<SourceFilter>('all')
  const [emailError, setEmailError] = useState(false)
  const [highlighted, setHighlighted] = useState<string>()
  const inputRef = useRef<HTMLInputElement>(null)
  const activeSourceRef = useRef<HTMLButtonElement>(null)
  const variableTriggerRef = useRef<HTMLButtonElement>(null)
  const canViewContacts = useAtomValue(canViewContactsAtom)
  const contactIds = value.flatMap((recipient) =>
    recipient.type === 'contact' ? [recipient.contact_id] : [],
  )
  const resolved = useQuery(getContactRecipientQueryOptions(workspaceId, contactIds))
  const features = useQuery(
    consoleQuery.features.get.queryOptions({ select: selectIMCentrallyManaged, retry: false }),
  )
  const centrallyManaged = features.isSuccess && features.data
  const activeSource = source === 'organization' && !centrallyManaged ? 'all' : source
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
  const { selectedItems, results, itemMap, items } = useMemo(() => {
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
        .filter(
          (contact) =>
            activeSource === 'all' ||
            contact.type === (activeSource === 'organization' ? 'platform' : activeSource),
        )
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
            labelFor(recipient).toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()),
        )
        .map((recipient) => ({ key: recipient.type, label: labelFor(recipient), recipient })),
    ]
    const itemMap = new Map([...results, ...selectedItems].map((item) => [item.key, item]))
    const items = createComboboxItems([...itemMap.values()], {
      getValue: (item) => item.key,
      getLabel: (item) => item.label,
    })
    return { selectedItems, results, itemMap, items }
  }, [
    search.data,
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
    canViewContacts &&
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
    inputRef.current?.focus()
  }
  const infoName = (name: string) =>
    t(($) => $['nodes.humanInputV2.recipients.contactInfo'], { ns: 'workflow', name })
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
      <Combobox<string, true, RecipientItem>
        multiple
        grid
        modal={false}
        readOnly={readonly}
        items={items}
        filteredItems={isDebouncing ? [] : results}
        filter={null}
        value={selectedKeys}
        inputValue={query}
        open={open}
        onOpenChange={(next, details) => {
          if (readonly) return

          setOpen(next)
          if (!next) {
            setQuery('')
            if (details.reason === 'escape-key') inputRef.current?.focus({ preventScroll: true })
          }
        }}
        onInputValueChange={(next) => {
          setQuery(next)
          setEmailError(false)
        }}
        onItemHighlighted={setHighlighted}
        onValueChange={(next, details) => {
          if (readonly || details.reason === 'escape-key') {
            details.cancel()
            return
          }
          const added = next.find((key) => !selectedKeys.includes(key))
          if (added) {
            const item = itemMap.get(added)
            if (!item) return
            if (isUnavailableInitiator(item.recipient)) {
              details.cancel()
              return
            }
            if (
              item.contact &&
              findConflictingContact(
                value,
                { id: item.contact.id, email: item.contact.email ?? '' },
                selectedContacts.map((contact) => ({ ...contact, email: contact.email ?? '' })),
              )
            )
              return
            commit(addRecipient(value, item.recipient))
          } else {
            onChange(
              selectedItems.filter((item) => next.includes(item.key)).map((item) => item.recipient),
            )
            if (details.reason !== 'item-press') setOpen(false)
          }
        }}
      >
        <ComboboxInputGroup className="min-h-20 flex-col items-stretch py-2 data-readonly:opacity-70">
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
                  const recipientDetails =
                    recipient.type === 'onetime_email'
                      ? {
                          title: t(($) => $['nodes.humanInputV2.recipients.emailLabel'], {
                            ns: 'workflow',
                          }),
                          description: recipient.email,
                        }
                      : recipient.type === 'all_workspace_contacts'
                        ? {
                            title: item.label,
                            description: t(
                              ($) =>
                                $['nodes.humanInputV2.recipients.allWorkspaceContactsDescription'],
                              { ns: 'workflow' },
                            ),
                          }
                        : undefined
                  return (
                    <ComboboxChip
                      key={item.key}
                      onKeyDown={(event) => {
                        // The chip owns keys only while the chip itself is focused. Its
                        // information button and portalled content own their own commands.
                        if (event.target !== event.currentTarget) event.preventBaseUIHandler()
                      }}
                      aria-label={item.label}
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
                        'rounded-full aria-invalid:bg-state-destructive-hover aria-invalid:text-text-destructive data-[recipient-type=dynamic_email]:bg-util-colors-blue-blue-50 data-[recipient-type=dynamic_email]:text-text-accent data-[recipient-type=initiator]:bg-util-colors-indigo-indigo-100 data-[recipient-type=initiator]:text-util-colors-indigo-indigo-700',
                        recipient.type === 'all_workspace_contacts' &&
                          'bg-util-colors-indigo-indigo-100 text-util-colors-indigo-indigo-700',
                      )}
                      data-recipient-type={recipient.type}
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
                        <span className="max-w-65 truncate">
                          {item.contact?.name ?? item.label}
                        </span>
                      )}
                      {recipient.type === 'all_workspace_contacts' &&
                        workspaceContactCount !== undefined && <span>{workspaceContactCount}</span>}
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
                      {item.contact && (
                        <RecipientContactPreview contact={item.contact}>
                          <IconButton size="xs" aria-label={infoName(item.contact.name)}>
                            <span className="i-ri-information-line size-3" aria-hidden />
                          </IconButton>
                        </RecipientContactPreview>
                      )}
                      {!invalid && recipientDetails && (
                        <Infotip>
                          <InfotipTrigger
                            aria-label={infoName(item.label)}
                            iconVariant="information"
                            size="sm"
                            className="m-0.5"
                          />
                          <InfotipContent side="left" align="start">
                            <InfotipTitle className="wrap-anywhere">
                              {recipientDetails.title}
                            </InfotipTitle>
                            <p className="wrap-anywhere">{recipientDetails.description}</p>
                          </InfotipContent>
                        </Infotip>
                      )}
                      {!readonly && (
                        <ComboboxChipRemove
                          aria-label={t(($) => $['nodes.humanInputV2.recipients.remove'], {
                            ns: 'workflow',
                            recipient: item.label,
                          })}
                        />
                      )}
                    </ComboboxChip>
                  )
                })}
                {!readonly && (
                  <ComboboxInput
                    ref={inputRef}
                    aria-label={t(($) => $['nodes.humanInputV2.recipients.placeholder'], {
                      ns: 'workflow',
                    })}
                    aria-describedby={`${nodeId}-selection-hint${emailError ? ` ${nodeId}-recipient-email-error` : ''}`}
                    aria-invalid={emailError}
                    placeholder={
                      value.length
                        ? ''
                        : t(($) => $['nodes.humanInputV2.recipients.placeholder'], {
                            ns: 'workflow',
                          })
                    }
                    className="min-w-4 py-0.5"
                    onKeyDown={(event) => {
                      if (event.nativeEvent.isComposing) return
                      // oxlint-disable-next-line typescript/no-deprecated -- Safari can report 229 without isComposing while confirming IME text.
                      if (event.nativeEvent.keyCode === 229) return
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
                      if (
                        event.key === 'Enter' &&
                        query.trim() &&
                        (!open || !highlighted) &&
                        !event.defaultPrevented
                      ) {
                        event.preventDefault()
                        const candidate =
                          !query.includes(',') &&
                          !isDebouncing &&
                          !search.isFetching &&
                          !search.isError &&
                          results.find(
                            (item) =>
                              !value.some(
                                (recipient) =>
                                  getRecipientCanonicalKey(recipient) ===
                                  getRecipientCanonicalKey(item.recipient),
                              ) &&
                              (!query.includes('@') ||
                                item.contact?.email?.toLocaleLowerCase() ===
                                  query.trim().toLocaleLowerCase()),
                          )
                        if (candidate && isUnavailableInitiator(candidate.recipient)) return
                        if (
                          candidate &&
                          (!candidate.contact ||
                            !findConflictingContact(
                              value,
                              { id: candidate.contact.id, email: candidate.contact.email ?? '' },
                              selectedContacts.map((contact) => ({
                                ...contact,
                                email: contact.email ?? '',
                              })),
                            ))
                        )
                          commit(addRecipient(value, candidate.recipient))
                        else addEmail()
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
            <div className="flex items-center gap-1 pt-1">
              <ComboboxTrigger
                aria-haspopup="grid"
                render={
                  <Button
                    variant="ghost"
                    size="small"
                    onClick={() => {
                      inputRef.current?.focus()
                    }}
                  >
                    <span className="i-ri-account-circle-line size-3.5" aria-hidden />
                    {t(($) => $['nodes.humanInputV2.recipients.addContact'], { ns: 'workflow' })}
                  </Button>
                }
              />
              <VarReferencePicker
                nodeId={nodeId}
                readonly={readonly}
                value={[]}
                isShowNodeName
                filterVar={(variable: Var) =>
                  variable.type === VarType.string || variable.type === VarType.secret
                }
                trigger={
                  <Button ref={variableTriggerRef} variant="ghost" size="small">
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
              {!open && query.includes('@') && (
                <Button size="small" onClick={addEmail}>
                  {t(($) => $['nodes.humanInputV2.recipients.addEmail'], { ns: 'workflow' })}
                </Button>
              )}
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
            <ComboboxPopup
              className="nokey"
              onFocus={(event) => {
                if (event.target instanceof HTMLButtonElement) event.preventBaseUIHandler()
              }}
            >
              <SegmentedControl<SourceFilter>
                aria-label={t(($) => $['nodes.humanInputV2.recipients.contactSourceLabel'], {
                  ns: 'workflow',
                })}
                value={activeSource}
                onValueChange={setSource}
                onKeyDown={(event) => {
                  if (event.key === 'Tab' && event.shiftKey) {
                    event.preventDefault()
                    inputRef.current?.focus()
                  }
                }}
                className="m-1 shrink-0 overflow-x-auto"
              >
                {sourceFilters
                  .filter((filter) => filter !== 'organization' || centrallyManaged)
                  .map((filter) => (
                    <SegmentedControlItem
                      key={filter}
                      value={filter}
                      ref={filter === activeSource ? activeSourceRef : undefined}
                    >
                      {filter === 'organization'
                        ? t(($) => $['type.platform'], { ns: 'contacts' })
                        : t(($) => $[`nodes.humanInputV2.recipients.contactSource.${filter}`], {
                            ns: 'workflow',
                          })}
                    </SegmentedControlItem>
                  ))}
              </SegmentedControl>
              <ComboboxStatus>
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
              <ComboboxList<RecipientItem>
                onKeyDown={(event) => {
                  if (event.target instanceof HTMLButtonElement) event.preventBaseUIHandler()
                }}
              >
                {(item, index) => {
                  const { contact } = item
                  const isInitiator = item.recipient.type === 'initiator'
                  const isWorkspace = item.recipient.type === 'all_workspace_contacts'
                  const isSpecialRecipient = isInitiator || isWorkspace
                  const initiatorUnavailable = isUnavailableInitiator(item.recipient)
                  const optionLabelId = isSpecialRecipient
                    ? `${nodeId}-${item.key}-option-label`
                    : undefined
                  const optionDescriptionId = isSpecialRecipient
                    ? `${nodeId}-${item.key}-option-description`
                    : undefined
                  const showWorkspaceCount = isWorkspace && workspaceContactCount !== undefined
                  const workspaceCountId = `${nodeId}-workspace-option-count`
                  const added = value.some(
                    (recipient) =>
                      getRecipientCanonicalKey(recipient) ===
                      getRecipientCanonicalKey(item.recipient),
                  )
                  const conflict =
                    contact &&
                    findConflictingContact(
                      value,
                      { id: contact.id, email: contact.email ?? '' },
                      selectedContacts.map((contact) => ({
                        ...contact,
                        email: contact.email ?? '',
                      })),
                    )
                  return (
                    <ComboboxRow
                      key={item.key}
                      className={cn(
                        'flex items-center gap-1',
                        isSpecialRecipient &&
                          results[index - 1]?.recipient.type === 'contact' &&
                          'relative mt-1 pt-1 before:pointer-events-none before:absolute before:-inset-s-1 before:-inset-e-1 before:top-0 before:border-t before:border-divider-subtle',
                      )}
                    >
                      <ComboboxItem<string>
                        value={item.key}
                        disabled={initiatorUnavailable || added || !!conflict}
                        aria-labelledby={optionLabelId}
                        aria-describedby={
                          showWorkspaceCount
                            ? `${optionDescriptionId} ${workspaceCountId}`
                            : optionDescriptionId
                        }
                        className={cn(
                          'min-w-0 grow',
                          isSpecialRecipient && 'py-1 pe-3',
                          initiatorUnavailable && 'data-disabled:opacity-100',
                        )}
                      >
                        <span className="flex min-w-0 items-center gap-2">
                          {contact && (
                            <RecipientAvatar
                              identity={contact.id}
                              name={contact.name}
                              avatar={contact.avatar_url}
                              size="sm"
                            />
                          )}
                          {isInitiator && (
                            <InitiatorAvatar
                              size="sm"
                              className={initiatorUnavailable ? 'opacity-30' : undefined}
                            />
                          )}
                          {isWorkspace && (
                            <WorkspaceAvatar name={workspaceName} className="rounded-full" />
                          )}
                          <span className="min-w-0">
                            <span className="flex items-center gap-0.5">
                              <span
                                id={optionLabelId}
                                className={cn(
                                  'block truncate system-sm-medium',
                                  isSpecialRecipient && 'text-util-colors-indigo-indigo-700',
                                  initiatorUnavailable && 'text-text-disabled',
                                )}
                              >
                                {contact?.name ?? item.label}
                              </span>
                              {showWorkspaceCount && (
                                <span
                                  id={workspaceCountId}
                                  className="inline-flex h-4 min-w-4 shrink-0 items-center justify-center rounded-[5px] bg-components-badge-bg-dimm px-1 system-2xs-medium-uppercase text-text-tertiary inset-ring-1 inset-ring-divider-deep"
                                >
                                  {workspaceContactCount}
                                </span>
                              )}
                            </span>
                            {isSpecialRecipient && (
                              <span
                                id={optionDescriptionId}
                                className="block system-xs-regular wrap-break-word text-text-tertiary"
                              >
                                {isInitiator
                                  ? initiatorOptionDescription
                                  : workspaceOptionDescription}
                              </span>
                            )}
                            {contact?.email && (
                              <span className="block truncate system-xs-regular text-text-tertiary">
                                {contact.email}
                              </span>
                            )}
                          </span>
                          {conflict && (
                            <span className="sr-only">
                              {t(($) => $['nodes.humanInputV2.recipients.emailAlreadySelected'], {
                                ns: 'workflow',
                              })}
                            </span>
                          )}
                        </span>
                        <ComboboxItemIndicator />
                      </ComboboxItem>
                      {contact && (
                        <div role="gridcell" className="shrink-0 pe-1">
                          <RecipientContactPreview
                            contact={contact}
                            conflictingContact={conflict}
                            onReplace={
                              conflict
                                ? () => {
                                    commit(replaceContactRecipient(value, conflict.id, contact.id))
                                    inputRef.current?.focus()
                                  }
                                : undefined
                            }
                          >
                            <IconButton aria-label={infoName(contact.name)}>
                              <span className="i-ri-information-line size-4" aria-hidden />
                            </IconButton>
                          </RecipientContactPreview>
                        </div>
                      )}
                    </ComboboxRow>
                  )
                }}
              </ComboboxList>
              {query.includes('@') && (
                <Button size="small" onClick={addEmail}>
                  {t(($) => $['nodes.humanInputV2.recipients.addEmail'], { ns: 'workflow' })}
                </Button>
              )}
              {search.isError && (
                <Button size="small" onClick={() => void search.refetch()}>
                  {t(($) => $['operation.retry'], { ns: 'common' })}
                </Button>
              )}
              {(search.hasNextPage || (search.data?.pages.length ?? 0) > 1) && (
                <Button
                  size="small"
                  loading={search.isFetchingNextPage}
                  aria-disabled={!search.hasNextPage || search.isFetchingNextPage}
                  onClick={() => {
                    if (search.hasNextPage && !search.isFetchingNextPage)
                      void search.fetchNextPage()
                  }}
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
