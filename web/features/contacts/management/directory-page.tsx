'use client'

import type { ComponentProps, ReactNode } from 'react'
import type { ContactTypeFilter, ContactView } from './types'
import {
  AlertDialog,
  AlertDialogBody,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { CheckboxGroup } from '@langgenius/dify-ui/checkbox-group'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle, Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@langgenius/dify-ui/menu'
import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaCorner,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import {
  SegmentedControl,
  SegmentedControlDivider,
  SegmentedControlItem,
} from '@langgenius/dify-ui/segmented-control'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { Spinner } from '@langgenius/dify-ui/spinner'
import {
  skipToken,
  useInfiniteQuery,
  useIsMutating,
  useMutation,
  useQueries,
  useQuery,
} from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { parseAsString, parseAsStringLiteral, useQueryState, useQueryStates } from 'nuqs'
import { Fragment, useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { InfiniteScrollSentinel } from '@/app/components/base/infinite-scroll-sentinel'
import { SearchInput } from '@/app/components/base/search-input'
import { consoleQuery } from '@/service/console'
import { isNotFoundError } from '@/service/http-error'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import UserCommunityIcon from './assets/user-community.svg'
import { ContactChannelIcon } from './channel-icon'
import { getContactChannelLabel } from './channel-utils'
import { useContactsFeatureContext } from './composition-context'
import { ContactAvatar } from './contact-avatar'
import { ContactDetailsPanel } from './contact-details-panel'
import { ExternalContactDialogContent } from './external-contact-dialog'
import { PlatformContactPickerDialogContent } from './platform-contact-picker-dialog'
import { formatContactRelativeTime } from './relative-time'

type RemovalTarget = {
  contactIds: string[]
  contactName?: string
}

function RemoveContactsConfirm({
  canManage,
  onRemoved,
  target,
}: {
  canManage: boolean
  onRemoved: (removedIds: string[]) => void
  target: RemovalTarget
}) {
  const { t } = useTranslation(['contacts'])
  const { t: tCommon } = useTranslation(['common'])
  const describeRequestError = useRequestErrorDescriber()
  const removeContacts = useMutation(
    consoleQuery.workspaces.current.humanInput.v2.contacts.remove.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  function confirmRemoval() {
    if (!target.contactIds.length || !canManage || removeContacts.isPending) return
    removeContacts.mutate(
      { body: { contact_ids: target.contactIds } },
      { onSuccess: (result) => onRemoved(result.removed_contact_ids) },
    )
  }

  return (
    <>
      <AlertDialogHeader>
        <AlertDialogTitle>
          {target.contactName
            ? t(($) => $['directory.removalSingleTitle'], { name: target.contactName })
            : t(($) => $['directory.removalCountTitle'], { count: target.contactIds.length })}
        </AlertDialogTitle>
        <AlertDialogDescription>
          {target.contactName
            ? t(($) => $['directory.removalSingleDescription'], { name: target.contactName })
            : t(($) => $['directory.removalDescription'])}
        </AlertDialogDescription>
      </AlertDialogHeader>
      {removeContacts.isError && (
        <AlertDialogBody>
          <p role="alert" className="system-sm-regular text-text-destructive">
            {describeRequestError(
              removeContacts.error,
              t(
                ($) =>
                  $[
                    target.contactName ? 'directory.removalSingleFailed' : 'directory.removalFailed'
                  ],
              ),
            )}
          </p>
        </AlertDialogBody>
      )}
      <AlertDialogFooter>
        <AlertDialogCancelButton disabled={removeContacts.isPending}>
          {tCommon(($) => $['operation.cancel'])}
        </AlertDialogCancelButton>
        <AlertDialogConfirmButton loading={removeContacts.isPending} onClick={confirmRemoval}>
          {t(($) => $['directory.removeSelected'])}
        </AlertDialogConfirmButton>
      </AlertDialogFooter>
    </>
  )
}

const contactKindFilters = ['all', 'workspace', 'platform', 'external'] as const
const searchParser = parseAsString.withDefault('')
const kindParser = parseAsStringLiteral(contactKindFilters).withDefault('all')
const contactIdParser = parseAsString

function ContactTypeLabel({ type }: { type: ContactView['type'] }) {
  const { t } = useTranslation(['contacts'])
  return (
    <span className="system-sm-regular text-text-secondary">{t(($) => $[`type.${type}`])}</span>
  )
}

function ContactRowLayout({
  channels,
  className,
  identity,
  joined,
  selection,
  selectionEnabled,
  type,
  ...props
}: Omit<ComponentProps<'tr'>, 'children'> & {
  channels: ReactNode
  identity: ReactNode
  joined: ReactNode
  selection?: ReactNode
  selectionEnabled: boolean
  type: ReactNode
}) {
  return (
    <tr
      className={cn(
        'relative isolate h-12 shadow-[inset_0_-1px_0_0_var(--color-divider-subtle)]',
        className,
      )}
      {...props}
    >
      {selectionEnabled && <td className="relative z-10 w-8 px-2 py-2">{selection}</td>}
      <td className="p-0">{identity}</td>
      <td className="px-3 py-2">{type}</td>
      <td className="px-3 py-2">
        <span className="flex items-center gap-2 text-text-tertiary">{channels}</span>
      </td>
      <td className="px-3 py-2 system-sm-regular whitespace-nowrap text-text-tertiary">{joined}</td>
    </tr>
  )
}

function ContactRowSkeleton({ selectionEnabled }: { selectionEnabled: boolean }) {
  return (
    <ContactRowLayout
      aria-hidden="true"
      selectionEnabled={selectionEnabled}
      identity={
        <div className="flex h-12 w-full min-w-64 items-center gap-2.5 py-1 ps-3 pe-2">
          <Skeleton className="size-8 rounded-full" />
          <div className="min-w-0 py-0.5">
            <SkeletonText className="w-28 system-md-medium" />
            <SkeletonText className="w-44 system-xs-regular" />
          </div>
        </div>
      }
      type={<SkeletonText className="w-16 system-sm-regular" />}
      channels={<Skeleton className="size-6 rounded-md" />}
      joined={<SkeletonText className="w-20" />}
    />
  )
}

function ContactRow({
  contact,
  onOpen,
  registerTrigger,
  selectionEnabled,
  expanded,
  panelId,
}: {
  contact: ContactView
  onOpen: () => void
  registerTrigger: (element: HTMLButtonElement | null) => void
  selectionEnabled: boolean
  expanded: boolean
  panelId: string
}) {
  const { i18n, t } = useTranslation(['contacts'])
  return (
    <ContactRowLayout
      className="hover:bg-state-base-hover"
      selectionEnabled={selectionEnabled}
      selection={
        contact.type !== 'workspace' && (
          <div className="flex items-center justify-center">
            <Checkbox
              aria-label={t(($) => $['directory.selectContact'], { name: contact.name })}
              value={contact.id}
            />
          </div>
        )
      }
      identity={
        <button
          ref={registerTrigger}
          type="button"
          aria-controls={panelId}
          aria-expanded={expanded}
          className="flex h-12 w-full min-w-64 items-center gap-2.5 py-1 ps-3 pe-2 text-start after:absolute after:inset-0 after:content-[''] focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
          onClick={onOpen}
        >
          <ContactAvatar avatar={contact.avatar_url} name={contact.name} size="md" />
          <span className="min-w-0 py-0.5">
            <span className="block truncate system-md-medium text-text-secondary">
              {contact.name}
            </span>
            <span className="block truncate system-xs-regular text-text-tertiary">
              {contact.email}
            </span>
          </span>
        </button>
      }
      type={<ContactTypeLabel type={contact.type} />}
      channels={
        <>
          <span
            role="img"
            aria-label={t(($) => $['directory.channel.email'])}
            className="flex size-6 items-center justify-center rounded-md border border-divider-regular bg-components-panel-on-panel-item-bg backdrop-blur-[4px]"
          >
            <ContactChannelIcon provider="email" />
          </span>
          {(contact.im_bindings ?? []).map((binding) => (
            <span
              key={binding.id}
              role="img"
              aria-label={getContactChannelLabel(binding.provider)}
              className="flex size-6 items-center justify-center rounded-md border border-divider-regular bg-components-panel-on-panel-item-bg backdrop-blur-[4px]"
            >
              <ContactChannelIcon provider={binding.provider} />
            </span>
          ))}
        </>
      }
      joined={formatContactRelativeTime(contact.created_at, i18n.resolvedLanguage ?? 'en')}
    />
  )
}

function DirectoryState({
  action,
  className,
  description,
  icon,
  iconSrc,
  title,
}: {
  action?: ReactNode
  className?: string
  description: string
  icon: string
  iconSrc?: string
  title: string
}) {
  return (
    <div
      className={cn(
        'flex min-h-full flex-1 flex-col items-center justify-center px-6 py-16 text-center',
        className,
      )}
    >
      <span className="flex size-14 items-center justify-center rounded-xl border border-dashed border-divider-regular bg-components-card-bg backdrop-blur-[6px]">
        {iconSrc ? (
          <img alt="" aria-hidden className="size-6" src={iconSrc} />
        ) : (
          <span aria-hidden className={cn(icon, 'size-6 text-text-tertiary')} />
        )}
      </span>
      <h2 className="mt-3 system-md-semibold text-text-secondary">{title}</h2>
      <p className="mt-1 max-w-120 system-sm-regular text-text-tertiary">{description}</p>
      {Boolean(action) && <div className="mt-3">{action}</div>}
    </div>
  )
}

export function ContactsDirectoryPage() {
  const { t } = useTranslation(['contacts'])
  const { t: tCommon } = useTranslation(['common'])
  const describeRequestError = useRequestErrorDescriber()
  const context = useContactsFeatureContext()
  const [browsing, setBrowsing] = useQueryStates({
    contact_kind: kindParser,
    contact_search: searchParser,
  })
  const search = browsing.contact_search
  const keyword = search.trim()
  const debouncedKeyword = useDebouncedValue(keyword, 300)
  const platformFilterUnavailable =
    browsing.contact_kind === 'platform' && context.imCentrallyManaged === false
  const kind = platformFilterUnavailable ? 'all' : browsing.contact_kind
  const [contactId, setContactId] = useQueryState('contact_id', contactIdParser)
  const [selectedContactIds, setSelectedContactIds] = useState<string[]>([])
  const [externalDialog] = useState(() => createDialogHandle<ContactView | undefined>())
  const [platformDialog] = useState(() => createDialogHandle())
  const [removalDialog] = useState(() => createAlertDialogHandle<RemovalTarget>())
  const pageHeadingId = useId()
  const detailsPanelId = useId()
  const searchRef = useRef<HTMLInputElement>(null)
  const detailsHeadingRef = useRef<HTMLHeadingElement>(null)
  const scrollContainerRef = useRef<HTMLDivElement>(null)
  const rowTriggersRef = useRef(new Map<string, HTMLButtonElement>())
  const selectedContactIdRef = useRef<string | null>(null)
  const removedContactIdsRef = useRef<string[] | null>(null)
  const api = consoleQuery.workspaces.current.humanInput.v2.contacts
  const directoryQuery = useInfiniteQuery(
    api.get.infiniteOptions({
      input: (page: number) => ({
        query: {
          page,
          limit: 20,
          group: kind === 'all' ? undefined : kind,
          keyword: debouncedKeyword || undefined,
        },
      }),
      initialPageParam: 1,
      getNextPageParam: (page) => (page.page * page.limit < page.total ? page.page + 1 : undefined),
      enabled:
        Boolean(context.workspaceId) &&
        context.permissions.canViewContacts &&
        context.imCentrallyManaged !== undefined,
      placeholderData: keepPreviousDataForKey(api.get.key({ type: 'infinite' })),
      meta: { errorToast: false },
    }),
  )
  const isShowingPreviousContacts = directoryQuery.isPlaceholderData || keyword !== debouncedKeyword
  const contacts = [
    ...new Map(
      (directoryQuery.data?.pages.flatMap((page) => page.data) ?? []).map((contact) => [
        contact.id,
        contact,
      ]),
    ).values(),
  ]
  const detailsQuery = useQuery(
    api.byContactId.get.queryOptions({
      input:
        contactId && context.workspaceId && context.permissions.canViewContacts
          ? { params: { contact_id: contactId } }
          : skipToken,
      select: (response) => ({
        ...response.contact,
        im_binding_details: response.im_binding_details,
      }),
      retry: false,
      meta: { errorToast: false },
    }),
  )
  const kinds = ['workspace', 'platform', 'external'] as const
  const counts = useQueries({
    queries: kinds.map((group) =>
      api.get.queryOptions({
        input: { query: { group, page: 1, limit: 1 } },
        enabled:
          Boolean(context.workspaceId) &&
          context.permissions.canViewContacts &&
          context.imCentrallyManaged !== undefined &&
          (group !== 'platform' || context.imCentrallyManaged === true),
        select: (page) => page.total,
        // Filter counts are optional; a failed count shows a dash.
        meta: { errorToast: false },
      }),
    ),
  })
  const contactCounts = {
    workspace: counts[0]?.data,
    platform: counts[1]?.data,
    external: counts[2]?.data,
  }
  const isRemoving = useIsMutating({ mutationKey: api.remove.post.key({ type: 'mutation' }) }) > 0
  const externalContactBusy =
    useIsMutating({ mutationKey: api.external.post.key({ type: 'mutation' }) }) +
      useIsMutating({ mutationKey: api.external.byContactId.patch.key({ type: 'mutation' }) }) +
      useIsMutating({ mutationKey: consoleQuery.files.upload.post.key({ type: 'mutation' }) }) >
    0
  const platformPickerBusy =
    useIsMutating({ mutationKey: api.platform.post.key({ type: 'mutation' }) }) > 0
  const fetchNextPage = directoryQuery.fetchNextPage
  const filters = contactKindFilters.filter(
    (filter) => filter !== 'platform' || context.imCentrallyManaged,
  )
  const hasFilters = Boolean(search) || kind !== 'all'
  const selectedContact = detailsQuery.data
  const detailsFailed = detailsQuery.isError && !isNotFoundError(detailsQuery.error)
  const selectedContactId = selectedContact?.id
  const isLoadingContacts =
    directoryQuery.isPending ||
    (isShowingPreviousContacts && !contacts.length && !directoryQuery.isError)
  const removableContactIds = contacts
    .filter((contact) => contact.type !== 'workspace')
    .map((contact) => contact.id)
  const activeSelectedContactIds = context.permissions.canManageContacts
    ? selectedContactIds.filter((id) => removableContactIds.includes(id))
    : []

  useEffect(() => {
    if (platformFilterUnavailable) {
      void setBrowsing({ contact_kind: null })
    }
  }, [platformFilterUnavailable, setBrowsing])

  useEffect(() => {
    if (contactId && selectedContactId) detailsHeadingRef.current?.focus()
  }, [contactId, selectedContactId])

  function focusDirectory(exclude: readonly string[] = []) {
    const next = contacts.find((contact) => !exclude.includes(contact.id))
    const trigger = next ? rowTriggersRef.current.get(next.id) : null
    return trigger?.isConnected ? trigger : searchRef.current
  }

  function updateSearch(value: string) {
    setSelectedContactIds([])
    void setBrowsing({ contact_search: value || null })
  }

  function updateKind(value: ContactTypeFilter) {
    setSelectedContactIds([])
    void setBrowsing({
      contact_kind: value === 'all' ? null : value,
    })
  }

  function openDetails(id: string) {
    selectedContactIdRef.current = id
    void setContactId(id)
  }

  function closeDetails() {
    const trigger = selectedContactIdRef.current
      ? rowTriggersRef.current.get(selectedContactIdRef.current)
      : null
    void setContactId(null).then(() => {
      if (trigger?.isConnected) trigger.focus()
      else searchRef.current?.focus()
    })
  }

  function clearFilters() {
    setSelectedContactIds([])
    void setBrowsing({ contact_kind: null, contact_search: null })
  }

  function handleSelectedContactsChange(nextIds: string[]) {
    setSelectedContactIds(nextIds)
  }

  async function loadMore() {
    await fetchNextPage({ cancelRefetch: false })
  }

  const stateHeader = (
    <h1 id={pageHeadingId} className="px-8 pt-4 title-2xl-semi-bold text-text-primary">
      {t(($) => $['directory.title'])}
    </h1>
  )
  if (!context.permissionsLoading && !context.permissions.canViewContacts) {
    return (
      <div className="flex h-full flex-col">
        {stateHeader}
        <DirectoryState
          description={t(($) => $['directory.noAccessDescription'])}
          icon="i-ri-lock-2-line"
          title={t(($) => $['directory.noAccessTitle'])}
        />
      </div>
    )
  }

  if (
    !context.permissionsLoading &&
    context.imCentrallyManaged === undefined &&
    context.imCapabilityError
  ) {
    return (
      <div className="flex h-full flex-col">
        {stateHeader}
        <DirectoryState
          action={
            <Button onClick={context.retryIMCapability}>{t(($) => $['action.retry'])}</Button>
          }
          description={t(($) => $['directory.errorDescription'])}
          icon="i-ri-error-warning-line"
          title={t(($) => $['directory.errorTitle'])}
        />
      </div>
    )
  }

  const contactsTable = (
    <table aria-labelledby={pageHeadingId} className="w-full min-w-180 border-collapse">
      <colgroup>
        {context.permissions.canManageContacts && <col className="w-8" />}
        <col />
        <col className="w-40" />
        <col className="w-40" />
        <col className="w-40" />
      </colgroup>
      <thead className="system-xs-medium-uppercase text-text-tertiary">
        <tr className="h-7">
          {context.permissions.canManageContacts && (
            <th scope="col" className="w-8 px-2">
              <div className="flex items-center justify-center">
                <Checkbox
                  aria-label={t(($) => $['directory.selectAll'])}
                  parent={removableContactIds.length > 0}
                  checked={removableContactIds.length === 0 ? false : undefined}
                  disabled={!removableContactIds.length || isRemoving || isShowingPreviousContacts}
                />
              </div>
            </th>
          )}
          <th scope="col" className="ps-3 pe-2 text-start">
            {t(($) => $['directory.column.name'])}
          </th>
          <th scope="col" className="px-3 text-start">
            {t(($) => $['directory.column.type'])}
          </th>
          <th scope="col" className="px-3 text-start">
            {t(($) => $['directory.column.channels'])}
          </th>
          <th scope="col" className="px-3 text-start">
            {t(($) => $['directory.column.joined'])}
          </th>
        </tr>
      </thead>
      <tbody className={cn(isShowingPreviousContacts && 'opacity-60 transition-opacity')}>
        {isLoadingContacts &&
          Array.from({ length: 10 }, (_, index) => (
            <ContactRowSkeleton
              key={index}
              selectionEnabled={context.permissions.canManageContacts}
            />
          ))}
        {contacts.map((contact) => (
          <ContactRow
            key={contact.id}
            contact={contact}
            panelId={detailsPanelId}
            expanded={contact.id === contactId}
            selectionEnabled={context.permissions.canManageContacts}
            registerTrigger={(element) => {
              if (element) rowTriggersRef.current.set(contact.id, element)
              else rowTriggersRef.current.delete(contact.id)
            }}
            onOpen={() => openDetails(contact.id)}
          />
        ))}
      </tbody>
    </table>
  )

  return (
    <div className="relative flex h-full min-w-0 flex-1 flex-col overflow-hidden bg-background-body">
      <div className="shrink-0 px-4 pt-4 pb-2 sm:px-8">
        <div className="flex h-6 items-center gap-2">
          <h1 id={pageHeadingId} className="title-2xl-semi-bold text-text-primary">
            {t(($) => $['directory.title'])}
          </h1>
        </div>
        <div className="mt-3.5 flex min-w-0 flex-col gap-2 lg:flex-row lg:items-center">
          <SegmentedControl
            aria-label={t(($) => $['directory.filters'])}
            className="max-w-full shrink-0 self-start overflow-x-auto"
            value={kind}
            onValueChange={updateKind}
          >
            {filters.map((filter, index) => (
              <Fragment key={filter}>
                <SegmentedControlItem value={filter} className="gap-1 px-2.5">
                  <span>{t(($) => $[`filter.${filter}`])}</span>
                  {filter !== 'all' && <Badge size="xs">{contactCounts[filter] ?? '—'}</Badge>}
                </SegmentedControlItem>
                {index < filters.length - 1 && <SegmentedControlDivider />}
              </Fragment>
            ))}
          </SegmentedControl>
          <SearchInput
            ref={searchRef}
            aria-label={t(($) => $['directory.search'])}
            className="min-w-0 lg:w-50 lg:shrink-0"
            placeholder={t(($) => $['directory.search'])}
            value={search}
            onValueChange={updateSearch}
          />
          {context.permissions.canManageContacts && context.imCentrallyManaged !== undefined && (
            <div className="flex shrink-0 lg:ms-auto">
              {context.imCentrallyManaged ? (
                <Menu>
                  <MenuTrigger render={<Button variant="primary" />}>
                    <span aria-hidden className="me-1 i-ri-add-line size-4" />
                    {t(($) => $['directory.addContact'])}
                    <span aria-hidden className="ms-1 i-ri-arrow-down-s-line size-4" />
                  </MenuTrigger>
                  <MenuContent className="min-w-48">
                    <MenuItem className="gap-2" onClick={() => platformDialog.open(null)}>
                      <span
                        aria-hidden
                        className="i-ri-building-2-line size-4 text-text-tertiary"
                      />
                      {t(($) => $['directory.addFromPlatform'])}
                    </MenuItem>
                    <MenuItem
                      className="gap-2"
                      onClick={() => externalDialog.openWithPayload(undefined)}
                    >
                      <span
                        aria-hidden
                        className="i-ri-contacts-book-line size-4 text-text-tertiary"
                      />
                      {t(($) => $['directory.addExternal'])}
                    </MenuItem>
                  </MenuContent>
                </Menu>
              ) : (
                <DialogTrigger
                  handle={externalDialog}
                  payload={undefined}
                  render={<Button variant="primary" />}
                >
                  <span aria-hidden className="me-1 i-ri-add-line size-4" />
                  {t(($) => $['directory.addExternal'])}
                </DialogTrigger>
              )}
            </div>
          )}
        </div>
        {!context.permissionsLoading && !context.permissions.canManageContacts && (
          <p className="mt-3 system-xs-regular text-text-tertiary">
            {t(($) => $['directory.viewOnly'])}
          </p>
        )}
      </div>
      <div className="flex min-h-0 flex-1 gap-1 overflow-hidden px-4 pt-1 pb-1 sm:px-8">
        <ScrollArea className="min-h-0 min-w-0 flex-1 overflow-hidden rounded-xl bg-components-panel-bg">
          <ScrollAreaViewport
            ref={scrollContainerRef}
            role="region"
            aria-labelledby={pageHeadingId}
            aria-busy={isLoadingContacts || isShowingPreviousContacts || undefined}
            className="overscroll-contain"
          >
            <ScrollAreaContent
              className={cn(
                'flex min-h-full flex-col',
                activeSelectedContactIds.length > 0 && 'pb-24',
              )}
            >
              {directoryQuery.isError && !contacts.length && (
                <DirectoryState
                  action={
                    <Button onClick={() => directoryQuery.refetch()}>
                      {t(($) => $['action.retry'])}
                    </Button>
                  }
                  description={describeRequestError(
                    directoryQuery.error,
                    t(($) => $['directory.errorDescription']),
                  )}
                  icon="i-ri-error-warning-line"
                  title={t(($) => $['directory.errorTitle'])}
                />
              )}
              {!isLoadingContacts && !directoryQuery.isError && !contacts.length && (
                <DirectoryState
                  action={
                    hasFilters && !(kind === 'external' && !search) ? (
                      <Button onClick={clearFilters}>{t(($) => $['action.clearFilters'])}</Button>
                    ) : context.permissions.canManageContacts ? (
                      <DialogTrigger
                        handle={externalDialog}
                        payload={undefined}
                        render={<Button />}
                      >
                        <span aria-hidden className="i-ri-add-line size-4" />
                        {t(($) => $['directory.addExternal'])}
                      </DialogTrigger>
                    ) : undefined
                  }
                  className={cn(!(hasFilters && !(kind === 'external' && !search)) && 'pt-1 pb-12')}
                  description={t(
                    ($) =>
                      $[
                        hasFilters && !(kind === 'external' && !search)
                          ? 'directory.noResultsDescription'
                          : 'directory.externalEmptyDescription'
                      ],
                  )}
                  icon={hasFilters && !(kind === 'external' && !search) ? 'i-ri-search-line' : ''}
                  iconSrc={
                    hasFilters && !(kind === 'external' && !search)
                      ? undefined
                      : UserCommunityIcon.src
                  }
                  title={t(
                    ($) =>
                      $[
                        hasFilters && !(kind === 'external' && !search)
                          ? 'directory.noResultsTitle'
                          : 'directory.externalEmptyTitle'
                      ],
                  )}
                />
              )}
              {(isLoadingContacts || contacts.length > 0) && (
                <div className="min-h-full overflow-hidden rounded-xl bg-components-panel-bg px-1 pt-1.5">
                  {context.permissions.canManageContacts ? (
                    <CheckboxGroup
                      value={activeSelectedContactIds}
                      onValueChange={handleSelectedContactsChange}
                      allValues={removableContactIds}
                      disabled={isRemoving || isShowingPreviousContacts}
                    >
                      {contactsTable}
                    </CheckboxGroup>
                  ) : (
                    contactsTable
                  )}
                  {directoryQuery.isFetchingNextPage && (
                    <div className="flex w-full items-center justify-center py-3">
                      <Spinner aria-label={tCommon(($) => $.loading)} />
                    </div>
                  )}
                  {directoryQuery.hasNextPage && (
                    <>
                      {directoryQuery.isFetchNextPageError && (
                        <div className="flex flex-col items-center gap-2 p-3">
                          <p role="alert" className="system-xs-regular text-text-destructive">
                            {describeRequestError(
                              directoryQuery.error,
                              t(($) => $['directory.pageError']),
                            )}
                          </p>
                          <Button loading={directoryQuery.isFetchingNextPage} onClick={loadMore}>
                            {t(($) => $['action.retry'])}
                          </Button>
                        </div>
                      )}
                      <InfiniteScrollSentinel
                        canLoadMore={
                          !directoryQuery.isFetching && !directoryQuery.isFetchNextPageError
                        }
                        onLoadMore={() => void loadMore()}
                        preloadDistance={100}
                        scrollContainerRef={scrollContainerRef}
                      />
                    </>
                  )}
                </div>
              )}
            </ScrollAreaContent>
          </ScrollAreaViewport>
          <ScrollAreaScrollbar>
            <ScrollAreaThumb />
          </ScrollAreaScrollbar>
          <ScrollAreaScrollbar orientation="horizontal">
            <ScrollAreaThumb />
          </ScrollAreaScrollbar>
          <ScrollAreaCorner />
        </ScrollArea>
        {contactId && (
          <ContactDetailsPanel
            state={
              selectedContact
                ? { status: 'ready', contact: selectedContact }
                : detailsQuery.isPending
                  ? { status: 'loading' }
                  : detailsFailed
                    ? {
                        status: 'error',
                        message: describeRequestError(
                          detailsQuery.error,
                          t(($) => $['details.error']),
                        ),
                        onRetry: () => void detailsQuery.refetch(),
                      }
                    : { status: 'not-found' }
            }
            id={detailsPanelId}
            headingRef={detailsHeadingRef}
            removing={isRemoving}
            onClose={closeDetails}
            onEdit={(contact) => externalDialog.openWithPayload(contact)}
            onRemove={(contact) =>
              removalDialog.openWithPayload({
                contactIds: [contact.id],
                contactName: contact.name,
              })
            }
          />
        )}
      </div>
      <p role="status" aria-atomic="true" className="sr-only">
        {activeSelectedContactIds.length
          ? t(($) => $['platformPicker.selected'], { count: activeSelectedContactIds.length })
          : !isLoadingContacts && !isShowingPreviousContacts && !directoryQuery.isError
            ? t(($) => $['directory.resultCount'], {
                count: directoryQuery.data?.pages[0]?.total ?? 0,
              })
            : ''}
      </p>
      {activeSelectedContactIds.length > 0 && (
        <div className="pointer-events-none absolute inset-s-0 inset-e-0 bottom-6 z-20 flex justify-center px-4">
          <div className="pointer-events-auto flex flex-col items-center gap-1">
            <div className="flex items-center gap-1 rounded-[10px] border border-components-actionbar-border-accent bg-components-actionbar-bg-accent p-1 shadow-xl shadow-shadow-shadow-5 backdrop-blur-[5px]">
              <div className="inline-flex items-center gap-2 py-1 ps-2 pe-3">
                <span className="flex size-5 items-center justify-center rounded-md bg-text-accent system-xs-medium text-text-primary-on-surface">
                  {activeSelectedContactIds.length}
                </span>
                <span className="system-sm-semibold text-text-accent">
                  {t(($) => $['directory.selected'])}
                </span>
              </div>
              <span aria-hidden className="mx-0.5 h-3.5 w-px bg-divider-regular" />
              <AlertDialogTrigger
                handle={removalDialog}
                payload={{ contactIds: [...activeSelectedContactIds] }}
                render={
                  <Button
                    variant="ghost"
                    tone="destructive"
                    className="gap-0.5 px-3"
                    loading={isRemoving}
                  />
                }
              >
                <span aria-hidden className="i-ri-delete-bin-line size-4" />
                {t(($) => $['directory.removeSelected'])}
              </AlertDialogTrigger>
              <Button
                variant="ghost"
                className="px-3"
                disabled={isRemoving}
                onClick={() => {
                  focusDirectory()?.focus()
                  setSelectedContactIds([])
                }}
              >
                {t(($) => $['directory.cancelSelection'])}
              </Button>
            </div>
          </div>
        </div>
      )}
      {context.permissions.canManageContacts && (
        <>
          <AlertDialog
            handle={removalDialog}
            onOpenChange={(open, details) => {
              if (open) {
                removedContactIdsRef.current = null
                return
              }
              if (details.reason !== 'imperative-action' && isRemoving) {
                details.cancel()
              }
            }}
          >
            {({ payload: target }) =>
              target && (
                <AlertDialogContent
                  finalFocus={() =>
                    removedContactIdsRef.current
                      ? focusDirectory(removedContactIdsRef.current)
                      : true
                  }
                >
                  <RemoveContactsConfirm
                    target={target}
                    canManage={context.permissions.canManageContacts}
                    onRemoved={(removedIds) => {
                      removedContactIdsRef.current = removedIds
                      setSelectedContactIds((current) =>
                        current.filter((id) => !removedIds.includes(id)),
                      )
                      if (contactId && removedIds.includes(contactId)) void setContactId(null)
                      removalDialog.close()
                    }}
                  />
                </AlertDialogContent>
              )
            }
          </AlertDialog>
          <Dialog
            handle={externalDialog}
            disablePointerDismissal={externalContactBusy}
            onOpenChange={(open, details) => {
              if (!open && details.reason !== 'imperative-action' && externalContactBusy) {
                details.cancel()
              }
            }}
          >
            {({ payload: contact }) => (
              <ExternalContactDialogContent
                contact={contact}
                onClose={() => externalDialog.close()}
                onCreated={openDetails}
              />
            )}
          </Dialog>
          {context.imCentrallyManaged && (
            <Dialog
              handle={platformDialog}
              disablePointerDismissal={platformPickerBusy}
              onOpenChange={(open, details) => {
                if (!open && details.reason !== 'imperative-action' && platformPickerBusy) {
                  details.cancel()
                }
              }}
            >
              <PlatformContactPickerDialogContent onClose={() => platformDialog.close()} />
            </Dialog>
          )}
        </>
      )}
    </div>
  )
}
