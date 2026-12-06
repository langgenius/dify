'use client'

import type { ImBinding, ImIdentity } from '@dify/contracts/api/console/workspaces/types.gen'
import type { Ref } from 'react'
import type { ContactView } from './types'
import { Avatar, AvatarFallback } from '@langgenius/dify-ui/avatar'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Combobox,
  ComboboxIcon,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxItem,
  ComboboxList,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
  ComboboxStatus,
  ComboboxTrigger,
} from '@langgenius/dify-ui/combobox'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Field, FieldDescription, FieldItem, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@langgenius/dify-ui/menu'
import { Radio, RadioGroup } from '@langgenius/dify-ui/radio-group'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { ORPCError } from '@orpc/client'
import { skipToken, useInfiniteQuery, useMutation, useQuery } from '@tanstack/react-query'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SkeletonRectangle } from '@/app/components/base/skeleton'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { ContactChannelIcon } from './channel-icon'
import { getContactChannelLabel } from './channel-utils'
import { useContactsFeatureContext } from './composition-context'
import { ContactAvatar } from './contact-avatar'
import { formatContactRelativeTime } from './relative-time'

function imErrorKey(error: unknown) {
  const code =
    error instanceof ORPCError &&
    error.data &&
    typeof error.data === 'object' &&
    'code' in error.data
      ? error.data.code
      : undefined
  if (code === 'im_integration_not_configured') return 'imBinding.notConfigured'
  if (code === 'im_binding_conflict') return 'imBinding.conflict'
  if (
    code === 'contact_not_found' ||
    code === 'im_identity_not_found' ||
    code === 'im_binding_not_found'
  )
    return 'imBinding.notFound'
  return undefined
}

const imIdentityAvatarColors = [
  'bg-components-icon-bg-blue-solid',
  'bg-components-icon-bg-blue-light-solid',
  'bg-components-icon-bg-indigo-solid',
  'bg-components-icon-bg-violet-solid',
  'bg-components-icon-bg-green-solid',
  'bg-components-icon-bg-teal-solid',
  'bg-components-icon-bg-pink-solid',
  'bg-components-icon-bg-orange-dark-solid',
  'bg-components-icon-bg-red-solid',
  'bg-components-icon-bg-orange-solid',
  'bg-components-icon-bg-midnight-solid',
] as const

type IMIdentityOption = Pick<ImIdentity, 'id' | 'display_name' | 'email' | 'provider_user_id'>

function getBoundIMIdentity(contact: ContactView, binding?: ImBinding) {
  if (!binding) return undefined
  return contact.im_binding_details?.find(
    (detail) =>
      detail.id === binding.id &&
      detail.provider === binding.provider &&
      detail.scope === binding.scope,
  )?.identity
}

function IMIdentityAvatar({
  identity,
  size = 'sm',
}: {
  identity: IMIdentityOption
  size?: 'xs' | 'sm'
}) {
  const name = identity.display_name || identity.email || identity.provider_user_id
  const colorIndex = Array.from(identity.id).reduce(
    (hash, character) => (hash * 31 + character.charCodeAt(0)) >>> 0,
    0,
  )
  return (
    <Avatar
      size={size}
      className={cn(
        'border border-divider-regular',
        imIdentityAvatarColors[colorIndex % imIdentityAvatarColors.length],
      )}
    >
      <AvatarFallback
        aria-hidden
        className={cn(
          'bg-linear-to-br from-components-avatar-bg-mask-stop-0 to-components-avatar-bg-mask-stop-100 leading-[1.2] font-semibold',
          size === 'sm' ? 'text-[13px]' : 'text-xs',
        )}
      >
        <span className="bg-linear-to-b from-components-avatar-shape-fill-stop-0 to-components-avatar-shape-fill-stop-100 bg-clip-text text-transparent opacity-90 text-shadow-[0_0.25px_0.5px_rgb(0_0_0/0.2)]">
          {name[0]?.toLocaleUpperCase()}
        </span>
      </AvatarFallback>
    </Avatar>
  )
}

function IMIdentityDetails({ identity }: { identity: IMIdentityOption }) {
  const name = identity.display_name || identity.email || identity.provider_user_id
  const identifiers = [...new Set([identity.email, identity.provider_user_id])].filter(
    (value) => value && value !== name,
  )
  return (
    <span className="flex min-w-0 flex-1 flex-col gap-0.5 text-start whitespace-normal">
      <span className="system-sm-medium wrap-anywhere">{name}</span>
      {identifiers.length > 0 && (
        <span className="system-xs-regular wrap-anywhere text-text-tertiary">
          {identifiers.join(' · ')}
        </span>
      )}
    </span>
  )
}

function ImBindingEditor({
  contact,
  provider,
  binding,
  saving,
  unbinding,
  error,
  onSave,
  onRestore,
  onUnbind,
}: {
  contact: ContactView
  provider: string
  binding?: ImBinding
  saving: boolean
  unbinding: boolean
  error: unknown
  onSave: (identityId: string) => void
  onRestore: () => void
  onUnbind?: () => void
}) {
  const { t } = useTranslation(['contacts'])
  const describeRequestError = useRequestErrorDescriber()
  const imErrorMessage = (error: unknown, fallback: string) => {
    const key = imErrorKey(error)
    return key ? t(($) => $[key]) : describeRequestError(error, fallback)
  }
  const { imCentrallyManaged: centrallyManaged } = useContactsFeatureContext()
  const providerLabel = getContactChannelLabel(provider)
  const boundIdentity = getBoundIMIdentity(contact, binding)
  const organizationIdentity = binding?.scope === 'organization' ? boundIdentity : undefined
  const [mode, setMode] = useState(
    !centrallyManaged || binding?.scope === 'workspace' ? 'workspace' : 'organization',
  )
  const [search, setSearch] = useState('')
  const [pickerOpen, setPickerOpen] = useState(false)
  const [identity, setIdentity] = useState<IMIdentityOption | null>(() =>
    !centrallyManaged || binding?.scope === 'workspace' ? (boundIdentity ?? null) : null,
  )
  const identityDescriptionId = useId()
  const identities = useInfiniteQuery(
    consoleQuery.workspaces.current.humanInput.v2.imIdentities.get.infiniteOptions({
      input: (page: number) => ({
        query: { keyword: search.trim() || undefined, page, limit: 20 },
      }),
      initialPageParam: 1,
      getNextPageParam: (page) => (page.page * page.limit < page.total ? page.page + 1 : undefined),
      meta: { errorToast: false },
    }),
  )
  const options = [
    ...new Map<string, IMIdentityOption>(
      [
        ...(identity && !search.trim() ? [identity] : []),
        ...(identities.data?.pages.flatMap((page) => page.data) ?? []).filter(
          (identity) => identity.provider === provider,
        ),
      ].map((identity) => [identity.id, identity]),
    ).values(),
  ]
  const canSave = !centrallyManaged
    ? identity !== null && (binding?.scope !== 'organization' || identity.id !== boundIdentity?.id)
    : mode === 'workspace'
      ? identity !== null && (binding?.scope !== 'workspace' || identity.id !== boundIdentity?.id)
      : binding?.scope === 'workspace'
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        if (!canSave || saving) return
        if ((!centrallyManaged || mode === 'workspace') && identity) onSave(identity.id)
        else if (mode === 'organization') onRestore()
      }}
      className="relative flex flex-col"
    >
      <div className="ps-6 pe-14 pt-6 pb-2">
        <DialogTitle>
          {t(($) => $['imBinding.changeTitle'], { provider: providerLabel })}
        </DialogTitle>
        <DialogDescription>
          {centrallyManaged
            ? t(($) => $['imBinding.modeDescription'], {
                name: contact.name,
                provider: providerLabel,
              })
            : t(($) => $['imBinding.description'])}
        </DialogDescription>
      </div>
      <DialogClose
        render={
          <IconButton
            aria-label={t(($) => $['action.close'])}
            size="lg"
            className="absolute inset-e-5 top-5"
            disabled={saving}
          >
            <span aria-hidden className="i-ri-close-line size-4.5" />
          </IconButton>
        }
      />
      <div className="px-6 pt-2">
        {centrallyManaged && (
          <Field>
            <Fieldset
              render={
                <RadioGroup
                  className="flex-col items-stretch gap-5"
                  value={mode}
                  onValueChange={(value) => {
                    setMode(value)
                    setPickerOpen(false)
                  }}
                  disabled={saving}
                />
              }
            >
              <FieldsetLegend className="sr-only">
                {t(($) => $['imBinding.modeLabel'])}
              </FieldsetLegend>
              <FieldItem className="space-y-1.5">
                <FieldLabel className="flex min-h-5 cursor-pointer items-center gap-2 system-sm-medium text-text-secondary">
                  <Radio value="organization" aria-describedby={identityDescriptionId} />
                  {t(($) => $['imBinding.organizationMode'])}
                </FieldLabel>
                <FieldDescription
                  id={identityDescriptionId}
                  className="ms-6 flex h-9 items-center gap-1.5 rounded-lg bg-components-input-bg-normal px-2.5 system-xs-regular text-text-tertiary"
                >
                  {organizationIdentity ? (
                    <>
                      <IMIdentityAvatar identity={organizationIdentity} size="xs" />
                      <span className="truncate text-text-secondary">
                        {organizationIdentity.display_name ||
                          organizationIdentity.email ||
                          organizationIdentity.provider_user_id}
                      </span>
                      {organizationIdentity.display_name && (
                        <span className="truncate">{organizationIdentity.email}</span>
                      )}
                    </>
                  ) : binding ? (
                    t(($) => $['imBinding.organizationUnavailable'])
                  ) : (
                    t(($) => $['imBinding.noOrganizationBinding'])
                  )}
                </FieldDescription>
              </FieldItem>
              <FieldItem className="space-y-1.5">
                <FieldLabel className="flex min-h-5 cursor-pointer items-center gap-2 system-sm-medium text-text-secondary">
                  <Radio value="workspace" />
                  {t(($) => $['imBinding.workspaceMode'])}
                </FieldLabel>
              </FieldItem>
            </Fieldset>
          </Field>
        )}
        {(!centrallyManaged || mode === 'workspace') && (
          <div className={cn(centrallyManaged && 'ms-6 mt-1.5')}>
            <Combobox
              items={options}
              filter={null}
              highlightItemOnHover={false}
              value={identity}
              onValueChange={setIdentity}
              inputValue={search}
              onInputValueChange={setSearch}
              open={pickerOpen}
              onOpenChange={(nextOpen) => {
                setPickerOpen(nextOpen)
                if (nextOpen) setSearch('')
              }}
              itemToStringLabel={(item) => item.display_name || item.email || item.provider_user_id}
              isItemEqualToValue={(item, value) => item.id === value.id}
              disabled={saving}
            >
              <ComboboxTrigger
                aria-label={t(($) => $['imBinding.contactLabel'])}
                className="flex h-auto min-h-9 w-full min-w-0 items-center gap-2 rounded-lg bg-components-input-bg-normal py-1.5 ps-1.5 pe-2.5 text-start text-components-input-text-filled transition-colors hover:bg-state-base-hover-alt focus-visible:bg-state-base-hover-alt data-disabled:cursor-not-allowed data-popup-open:bg-state-base-hover-alt motion-reduce:transition-none"
              >
                {identity ? (
                  <span className="flex min-w-0 flex-1 items-center gap-1.5">
                    <IMIdentityAvatar identity={identity} />
                    <IMIdentityDetails identity={identity} />
                  </span>
                ) : (
                  <span className="min-w-0 flex-1 px-2 text-components-input-text-placeholder">
                    {binding?.scope === 'workspace'
                      ? t(($) => $['imBinding.currentWorkspaceIdentity'])
                      : t(($) => $['imBinding.select'])}
                  </span>
                )}
                <ComboboxIcon className="text-text-quaternary" />
              </ComboboxTrigger>
              <ComboboxPortal>
                <ComboboxPositioner>
                  <ComboboxPopup
                    aria-label={t(($) => $['imBinding.contactLabel'])}
                    className="max-w-(--available-width) bg-components-panel-bg-blur backdrop-blur-[5px]"
                    onKeyDown={(event) => {
                      if (event.key === 'Escape') {
                        event.stopPropagation()
                        setPickerOpen(false)
                      }
                    }}
                  >
                    <div className="p-2 pb-1">
                      <ComboboxInputGroup className="h-8 border-0 shadow-none hover:bg-components-input-bg-normal has-[input:focus]:bg-components-input-bg-normal has-[input:focus]:shadow-none data-focused:bg-components-input-bg-normal data-focused:shadow-none data-popup-open:bg-components-input-bg-normal">
                        <span
                          aria-hidden
                          className="ms-2 i-ri-search-line size-4 shrink-0 text-text-quaternary"
                        />
                        <ComboboxInput
                          aria-label={t(($) => $['imBinding.searchProvider'], {
                            provider: providerLabel,
                          })}
                          placeholder={t(($) => $['imBinding.searchProvider'], {
                            provider: providerLabel,
                          })}
                          className="h-8 py-0 ps-1.5"
                        />
                      </ComboboxInputGroup>
                    </div>
                    <ComboboxStatus>
                      {identities.isPending ? t(($) => $['imBinding.loading']) : null}
                    </ComboboxStatus>
                    {identities.isError && (
                      <div className="px-3 py-2">
                        <p role="alert" className="system-xs-regular text-text-destructive">
                          {imErrorMessage(
                            identities.error,
                            t(($) => $['imBinding.loadFailed']),
                          )}
                        </p>
                        <Button
                          className="mt-2"
                          onClick={() => {
                            void identities.refetch()
                          }}
                        >
                          {t(($) => $['action.retry'])}
                        </Button>
                      </div>
                    )}
                    {!identities.isPending && !identities.isError && options.length === 0 && (
                      <p className="px-3 py-2 system-xs-regular text-text-tertiary">
                        {t(($) => $['imBinding.empty'])}
                      </p>
                    )}
                    <ComboboxList<IMIdentityOption>>
                      {(option) => (
                        <ComboboxItem
                          key={option.id}
                          value={option}
                          className="flex min-h-12 gap-2 py-2 ps-2 pe-3"
                        >
                          <IMIdentityAvatar identity={option} />
                          <IMIdentityDetails identity={option} />
                        </ComboboxItem>
                      )}
                    </ComboboxList>
                    {identities.hasNextPage && (
                      <div className="p-2 pt-1">
                        <Button
                          className="w-full"
                          loading={identities.isFetchingNextPage}
                          onClick={() => {
                            void identities.fetchNextPage()
                          }}
                        >
                          {t(($) => $['action.loadMore'])}
                        </Button>
                      </div>
                    )}
                  </ComboboxPopup>
                </ComboboxPositioner>
              </ComboboxPortal>
            </Combobox>
          </div>
        )}
        {Boolean(error) && (
          <p role="alert" className="mt-2 system-xs-regular text-text-destructive">
            {imErrorMessage(
              error,
              t(($) => $['imBinding.failed']),
            )}
          </p>
        )}
      </div>
      <div className="flex h-19 items-center justify-end gap-2 px-6 pt-4 pb-6">
        {onUnbind && (
          <Button
            className="me-auto"
            variant="ghost"
            tone="destructive"
            loading={unbinding}
            disabled={saving && !unbinding}
            onClick={onUnbind}
          >
            {t(($) => $['imBinding.remove'])}
          </Button>
        )}
        <DialogClose render={<Button className="min-w-18" disabled={saving} />}>
          {t(($) => $['action.cancel'])}
        </DialogClose>
        <Button
          type="submit"
          className="min-w-18"
          variant="primary"
          loading={saving && !unbinding}
          disabled={!canSave || saving}
        >
          {t(($) => $['imBinding.saveBinding'])}
        </Button>
      </div>
    </form>
  )
}

function ContactIMChannels({
  contact,
  canManage,
  removing,
}: {
  contact: ContactView
  canManage: boolean
  removing: boolean
}) {
  const { t } = useTranslation(['contacts'])
  const describeRequestError = useRequestErrorDescriber()
  const context = useContactsFeatureContext()
  const [editingProvider, setEditingProvider] = useState<string | null>(null)
  const [open, setOpen] = useState(false)
  const api = consoleQuery.workspaces.current.humanInput.v2
  const defaultSave = useMutation(
    api.contacts.byContactId.imBindings.put.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const overrideSave = useMutation(
    api.contacts.byContactId.imOverride.put.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const save = context.imCentrallyManaged ? overrideSave : defaultSave
  const remove = useMutation(
    api.contacts.byContactId.imOverride.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const unbind = useMutation(
    api.contacts.byContactId.imBindings.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const canBind =
    canManage && context.imCentrallyManaged !== undefined && contact.type !== 'external'
  const configured = useQuery(
    api.channels.get.queryOptions({
      input: canBind && context.imCentrallyManaged === false ? undefined : skipToken,
      select: (response) => response.channels.filter((channel) => channel.kind === 'im'),
      retry: false,
      meta: { errorToast: false },
    }),
  )
  const busy = save.isPending || remove.isPending || unbind.isPending || removing
  const bindings = contact.type === 'external' ? [] : (contact.im_bindings ?? [])
  const providers = [
    ...new Set([
      'email',
      ...bindings.map((binding) => binding.provider),
      ...(canBind ? (configured.data ?? []).map((channel) => channel.provider) : []),
    ]),
  ]
  const editingBinding = bindings.find((binding) => binding.provider === editingProvider)
  function openEditor(provider: string) {
    save.reset()
    remove.reset()
    unbind.reset()
    setEditingProvider(provider)
    setOpen(true)
  }
  return (
    <div className="p-4">
      <div className="mb-1 flex min-h-6 items-center gap-0.5">
        <h3 className="system-sm-semibold-uppercase text-text-secondary">
          {t(($) => $['details.channels'])}
        </h3>
        <Infotip>
          <InfotipTrigger aria-label={t(($) => $['details.channels'])} />
          <InfotipContent aria-label={t(($) => $['details.channels'])}>
            {t(($) => $['details.channelsHelp'])}
          </InfotipContent>
        </Infotip>
      </div>
      <div className="space-y-1">
        {providers.map((provider) => {
          const label = getContactChannelLabel(provider)
          const binding = bindings.find((item) => item.provider === provider)
          const identity = getBoundIMIdentity(contact, binding)
          const unbound = provider !== 'email' && !binding
          const changeLabel = t(($) => $['imBinding.changeTitle'], { provider: label })
          return (
            <div
              key={provider}
              className="flex min-h-8 items-center gap-1 rounded-lg bg-components-panel-on-panel-item-bg p-1 shadow-xs inset-ring-[0.5px] inset-ring-components-panel-border focus-within:bg-components-panel-on-panel-item-bg-hover hover:bg-components-panel-on-panel-item-bg-hover"
            >
              <div
                className={cn('flex shrink-0 items-center gap-1.5 p-0.5', unbound && 'opacity-40')}
              >
                <span className="flex size-5 shrink-0 items-center justify-center">
                  <ContactChannelIcon provider={provider} />
                </span>
                <span
                  id={`contact-channel-${contact.id}-${provider}`}
                  className="system-sm-medium text-text-secondary"
                >
                  {label}
                </span>
              </div>
              <div className="flex min-w-0 flex-1 items-center justify-end gap-1.5">
                {provider === 'email' ? (
                  <span className="truncate pe-1 system-xs-regular text-text-tertiary">
                    {contact.email}
                  </span>
                ) : unbound ? (
                  <span className="system-xs-regular text-text-warning">
                    {t(($) => $['imBinding.notBound'])}
                  </span>
                ) : (
                  <>
                    <span className="truncate system-xs-regular text-text-tertiary">
                      {identity
                        ? identity.display_name || identity.email || identity.provider_user_id
                        : t(($) => $['imBinding.identityUnavailable'])}
                    </span>
                    {context.imCentrallyManaged && binding?.scope === 'workspace' && (
                      <span className="shrink-0 rounded-[5px] px-1 system-2xs-medium-uppercase text-text-tertiary inset-ring-1 inset-ring-divider-deep">
                        {t(($) => $['imBinding.customized'])}
                      </span>
                    )}
                  </>
                )}
                {provider !== 'email' &&
                  canBind &&
                  (unbound ? (
                    <Button
                      variant="ghost-accent"
                      size="small"
                      aria-describedby={`contact-channel-${contact.id}-${provider}`}
                      disabled={busy}
                      onClick={() => openEditor(provider)}
                    >
                      {t(($) => $['imBinding.bind'])}
                    </Button>
                  ) : (
                    <Tooltip>
                      <TooltipTrigger
                        render={
                          <IconButton
                            aria-label={changeLabel}
                            size="md"
                            disabled={busy}
                            onClick={() => openEditor(provider)}
                          >
                            <span aria-hidden className="i-ri-equalizer-2-line size-4" />
                          </IconButton>
                        }
                      />
                      <TooltipContent>{changeLabel}</TooltipContent>
                    </Tooltip>
                  ))}
              </div>
            </div>
          )
        })}
      </div>
      {configured.isError && canBind && (
        <div className="mt-2">
          <p role="alert" className="system-xs-regular text-text-destructive">
            {describeRequestError(
              configured.error,
              t(($) => $['imBinding.channelsLoadFailed']),
            )}
          </p>
          <Button
            size="small"
            className="mt-1"
            onClick={() => {
              void configured.refetch()
            }}
          >
            {t(($) => $['action.retry'])}
          </Button>
        </div>
      )}
      {context.imCentrallyManaged && contact.type !== 'external' && (
        <p className="mt-2 system-xs-regular text-text-tertiary">
          {t(($) => $['imBinding.enterpriseReadOnly'])}
        </p>
      )}
      <Dialog
        open={open && canBind}
        onOpenChange={(nextOpen) => {
          if (!busy) setOpen(nextOpen)
        }}
      >
        <DialogContent className="w-140">
          {editingProvider && (
            <ImBindingEditor
              key={`${editingProvider}:${context.imCentrallyManaged}`}
              contact={contact}
              provider={editingProvider}
              binding={editingBinding}
              saving={busy}
              unbinding={unbind.isPending}
              error={save.error || remove.error || unbind.error}
              onUnbind={
                context.imCentrallyManaged === false && editingBinding
                  ? () => {
                      if (!canBind || busy) return
                      save.reset()
                      remove.reset()
                      unbind.mutate(
                        { params: { contact_id: contact.id } },
                        { onSuccess: () => setOpen(false) },
                      )
                    }
                  : undefined
              }
              onSave={(identityId) => {
                if (!canBind || context.imCentrallyManaged === undefined) return
                unbind.reset()
                save.mutate(
                  {
                    params: { contact_id: contact.id },
                    body: { identity_id: identityId },
                  },
                  {
                    onSuccess: () => {
                      if (!context.imCentrallyManaged && editingBinding?.scope === 'workspace') {
                        remove.mutate(
                          { params: { contact_id: contact.id } },
                          { onSuccess: () => setOpen(false) },
                        )
                      } else setOpen(false)
                    },
                  },
                )
              }}
              onRestore={() => {
                if (
                  canBind &&
                  context.imCentrallyManaged &&
                  editingBinding?.scope === 'workspace'
                ) {
                  remove.mutate(
                    { params: { contact_id: contact.id } },
                    { onSuccess: () => setOpen(false) },
                  )
                }
              }}
            />
          )}
        </DialogContent>
      </Dialog>
    </div>
  )
}

function ContactProfile({
  contact,
  headingId,
  headingRef,
}: {
  contact: ContactView | undefined
  headingId: string
  headingRef?: Ref<HTMLHeadingElement>
}) {
  const { t } = useTranslation(['contacts'])

  return (
    <div
      aria-busy={!contact || undefined}
      className="relative flex flex-col items-center gap-2 px-4 pt-10 pb-4 text-center"
    >
      <div
        aria-hidden="true"
        className={cn(
          'pointer-events-none absolute inset-x-1 top-1 h-25 overflow-hidden rounded-lg',
          !contact && 'bg-background-section-burn',
        )}
      >
        {contact && (
          <ContactAvatar
            avatar={contact.avatar_url}
            className="absolute -top-19 left-1/2 size-80 -translate-x-1/2 opacity-20 blur-[80px]"
            name={contact.name}
            size="3xl"
          />
        )}
        <span className="absolute top-5.5 left-1/2 size-31 -translate-x-1/2 rounded-full border border-divider-subtle opacity-60" />
        <span className="absolute top-1.5 left-1/2 size-39 -translate-x-1/2 rounded-full border border-divider-subtle opacity-40" />
      </div>
      <div className="relative size-24 shrink-0 rounded-full border-2 border-components-panel-bg bg-components-panel-bg">
        {contact ? (
          <ContactAvatar
            avatar={contact.avatar_url}
            className="size-full inset-ring-[0.5px] inset-ring-divider-regular"
            name={contact.name}
            size="3xl"
          />
        ) : (
          <div
            aria-hidden
            className="size-full rounded-full bg-text-quaternary/40 motion-safe:animate-pulse"
          />
        )}
      </div>
      {contact ? (
        <>
          <div className="relative flex w-full flex-col items-center gap-0.5">
            <h2
              id={headingId}
              ref={headingRef}
              tabIndex={-1}
              className="max-w-full system-xl-medium wrap-anywhere text-text-primary outline-hidden"
            >
              {contact.name}
            </h2>
            {contact.email && (
              <p className="max-w-full system-xs-regular break-all text-text-tertiary">
                {contact.email}
              </p>
            )}
          </div>
          <span className="relative inline-flex min-w-4 items-center justify-center rounded-[5px] bg-components-badge-bg-dimm px-1 py-0.5 system-2xs-medium-uppercase text-text-tertiary inset-ring-1 inset-ring-divider-deep">
            {t(($) => $[`type.${contact.type}`])}
          </span>
        </>
      ) : (
        <>
          <div
            aria-hidden
            className="relative flex w-full flex-col items-center gap-0.5 motion-safe:animate-pulse"
          >
            <SkeletonRectangle className="h-4 w-24 rounded-full opacity-35" />
            <SkeletonRectangle className="w-36 max-w-full rounded-full opacity-30" />
          </div>
          <div
            aria-hidden
            className="relative h-4 w-16 rounded-[5px] bg-text-quaternary/30 motion-safe:animate-pulse"
          />
        </>
      )}
    </div>
  )
}

type ContactDetailsPanelState =
  | { status: 'ready'; contact: ContactView }
  | { status: 'loading' }
  | { status: 'not-found' }
  | { status: 'error'; message: string; onRetry: () => void }

export function ContactDetailsPanel({
  state,
  removing = false,
  onEdit,
  onClose,
  onRemove,
  id,
  headingRef,
}: {
  id?: string
  headingRef?: Ref<HTMLHeadingElement>
  state: ContactDetailsPanelState
  removing?: boolean
  onEdit: (contact: ContactView) => void
  onClose: () => void
  onRemove: (contact: ContactView) => void
}) {
  const { i18n, t } = useTranslation(['contacts', 'common'])
  const canManage = useContactsFeatureContext().permissions.canManageContacts
  const headingId = useId()
  const contact = state.status === 'ready' ? state.contact : undefined

  return (
    <section
      id={id}
      aria-label={contact ? undefined : t(($) => $['details.title'])}
      aria-labelledby={contact ? headingId : undefined}
      className="relative z-20 flex h-full w-80 max-w-full shrink-0 flex-col overflow-hidden rounded-lg bg-components-panel-bg"
    >
      <div className="absolute inset-e-2 top-2 z-10 flex items-center gap-1">
        {contact && canManage && contact.type !== 'workspace' && (
          <Menu>
            <MenuTrigger
              render={
                <IconButton
                  aria-label={t(($) => $['details.more'])}
                  className="data-popup-open:bg-state-base-hover"
                  size="lg"
                  disabled={removing}
                >
                  <span aria-hidden className="i-ri-more-fill size-4" />
                </IconButton>
              }
            />
            <MenuContent className="min-w-32">
              {contact.type === 'external' && (
                <MenuItem className="gap-2" onClick={() => onEdit(contact)}>
                  <span aria-hidden className="i-ri-edit-line size-4 text-text-tertiary" />
                  {t(($) => $['details.edit'])}
                </MenuItem>
              )}
              <MenuItem variant="destructive" className="gap-2" onClick={() => onRemove(contact)}>
                <span aria-hidden className="i-ri-delete-bin-line size-4" />
                {t(($) => $['details.remove'])}
              </MenuItem>
            </MenuContent>
          </Menu>
        )}
        <IconButton aria-label={t(($) => $['action.close'])} size="lg" onClick={onClose}>
          <span aria-hidden className="i-ri-close-line size-4" />
        </IconButton>
      </div>
      {state.status === 'loading' && (
        <p role="status" className="sr-only">
          {t(($) => $.loading, { ns: 'common' })}
        </p>
      )}
      {state.status === 'error' || state.status === 'not-found' ? (
        <div className="flex min-h-0 flex-1 flex-col overflow-y-auto p-4">
          <p role="alert" className="my-auto text-center system-sm-regular text-text-tertiary">
            {state.status === 'error' ? state.message : t(($) => $['details.notFound'])}
          </p>
          {state.status === 'error' && (
            <Button onClick={state.onRetry}>{t(($) => $['action.retry'])}</Button>
          )}
        </div>
      ) : (
        <div className="min-h-0 flex-1 overflow-y-auto">
          <ContactProfile contact={contact} headingId={headingId} headingRef={headingRef} />
          <div aria-hidden="true" className="flex h-4 items-center">
            <div className="h-px w-full bg-divider-subtle" />
          </div>
          {contact && (
            <ContactIMChannels
              key={contact.id}
              contact={contact}
              canManage={canManage}
              removing={removing}
            />
          )}
        </div>
      )}
      {contact && (
        <p className="shrink-0 px-4 py-4 system-xs-regular text-text-tertiary">
          {t(($) => $['details.joined'])}{' '}
          {formatContactRelativeTime(contact.created_at, i18n.resolvedLanguage ?? 'en')}
        </p>
      )}
    </section>
  )
}
