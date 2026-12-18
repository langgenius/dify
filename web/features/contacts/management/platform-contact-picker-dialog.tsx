'use client'

import type { DialogActions, DialogProps } from '@langgenius/dify-ui/dialog'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useInfiniteQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SearchInput } from '@/app/components/base/search-input'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { availablePlatformCandidatesOptions } from './available-platform-candidates'
import { useContactsFeatureContext } from './composition-context'
import { ContactAvatar } from './contact-avatar'

function PlatformContactPickerContent({
  onClose,
  onBusyChange,
}: {
  onClose: () => void
  onBusyChange: (busy: boolean) => void
}) {
  const { t } = useTranslation(['contacts'])
  const describeRequestError = useRequestErrorDescriber()
  const context = useContactsFeatureContext()
  const [search, setSearch] = useState('')
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const searchRef = useRef<HTMLInputElement>(null)
  const canImport = Boolean(
    context.workspaceId && context.imCentrallyManaged && context.permissions.canManageContacts,
  )
  const keyword = search.trim()
  const isSearching = canImport && keyword.length > 0
  const api = consoleQuery.workspaces.current.humanInput.v2
  const queryClient = useQueryClient()
  const candidates = useInfiniteQuery({
    ...availablePlatformCandidatesOptions(queryClient, context.workspaceId, keyword),
    enabled: isSearching,
  })
  const contacts = isSearching ? (candidates.data?.pages.flatMap((page) => page.data) ?? []) : []
  const pending = isSearching && candidates.isPending
  const error = isSearching ? candidates.error : null
  const add = useMutation(
    api.contacts.platform.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  useEffect(() => {
    onBusyChange(add.isPending)
  }, [add.isPending, onBusyChange])

  function toggleContact(id: string, checked: boolean) {
    add.reset()
    setSelectedIds((current) =>
      checked ? [...new Set([...current, id])] : current.filter((candidate) => candidate !== id),
    )
  }
  const addError =
    add.error && 'status' in add.error && add.error.status === 403
      ? t(($) => $['platformPicker.addForbidden'])
      : add.error && 'status' in add.error && add.error.status === 409
        ? t(($) => $['platformPicker.addConflict'])
        : describeRequestError(
            add.error,
            t(($) => $['platformPicker.addFailed']),
          )
  return (
    <>
      <DialogHeader>
        <DialogTitle>{t(($) => $['platformPicker.title'])}</DialogTitle>
        <DialogDescription className="sr-only">
          {t(($) => $['platformPicker.description'])}
        </DialogDescription>
        <DialogHeaderCloseButton
          aria-label={t(($) => $['action.close'])}
          disabled={add.isPending}
        />
      </DialogHeader>
      <div className="shrink-0 px-2 pt-2 pb-1">
        <SearchInput
          ref={searchRef}
          aria-label={t(($) => $['platformPicker.search'])}
          className="h-8 bg-components-input-bg-normal shadow-none"
          disabled={add.isPending || !canImport}
          placeholder={t(($) => $['platformPicker.search'])}
          value={search}
          onValueChange={setSearch}
        />
      </div>
      <p role="status" aria-atomic="true" className="sr-only">
        {selectedIds.length
          ? t(($) => $['platformPicker.selected'], { count: selectedIds.length })
          : isSearching && !pending && !error
            ? t(($) => $['directory.resultCount'], { count: contacts.length })
            : ''}
      </p>
      <div className="min-h-0 flex-1 overflow-y-auto p-1" aria-busy={pending}>
        {!canImport && (
          <p role="alert" className="p-3 system-sm-regular">
            {t(($) => $['platformPicker.addForbidden'])}
          </p>
        )}
        {pending && (
          <div className="space-y-2 p-3">
            {[0, 1, 2].map((key) => (
              <div
                key={key}
                className="h-12 animate-pulse rounded-lg bg-background-default-subtle"
              />
            ))}
          </div>
        )}
        {error && !candidates.isFetchNextPageError && (
          <div
            role="alert"
            className="flex min-h-40 flex-col items-center justify-center gap-3 text-center"
          >
            <p className="system-sm-regular text-text-secondary">
              {describeRequestError(
                error,
                t(($) => $['platformPicker.error']),
              )}
            </p>
            <Button
              size="sm"
              onClick={() => {
                void candidates.refetch()
              }}
            >
              {t(($) => $['action.retry'])}
            </Button>
          </div>
        )}
        {isSearching && !pending && !error && contacts.length === 0 && (
          <p className="flex min-h-24 items-center justify-center p-3 text-center system-sm-regular text-text-tertiary">
            {t(($) => $['platformPicker.empty'])}
          </p>
        )}
        {!pending &&
          contacts.map((contact) => (
            <label
              key={contact.id}
              className="group flex min-h-8 cursor-pointer items-center gap-2 rounded-lg py-1 ps-2 pe-3 focus-within:outline-2 focus-within:outline-offset-0 focus-within:outline-state-accent-solid focus-within:outline-solid hover:bg-state-base-hover"
            >
              <Checkbox
                aria-label={t(($) => $['platformPicker.selectContact'], { name: contact.name })}
                checked={selectedIds.includes(contact.id)}
                disabled={add.isPending}
                onCheckedChange={(checked) => toggleContact(contact.id, checked)}
              />
              <ContactAvatar avatar={contact.avatar_url} name={contact.name} size="sm" />
              <span className="min-w-0 flex-1 truncate system-sm-medium text-text-secondary">
                {contact.name}
              </span>
              <span className="max-w-[55%] shrink-0 truncate system-xs-regular text-text-quaternary group-hover:text-text-tertiary">
                {contact.email}
              </span>
            </label>
          ))}
        {isSearching && candidates.hasNextPage && (
          <div className="p-2">
            {candidates.isFetchNextPageError && (
              <p role="alert" className="mb-2 system-xs-regular text-text-destructive">
                {describeRequestError(
                  error,
                  t(($) => $['platformPicker.error']),
                )}
              </p>
            )}
            <Button
              disabled={add.isPending}
              loading={candidates.isFetchingNextPage}
              onClick={() => {
                void candidates.fetchNextPage().then((result) => {
                  if (!result.hasNextPage) searchRef.current?.focus()
                })
              }}
            >
              {candidates.isFetchNextPageError
                ? t(($) => $['action.retry'])
                : t(($) => $['action.loadMore'])}
            </Button>
          </div>
        )}
      </div>
      <div className="shrink-0 border-t border-divider-subtle px-3 py-2">
        {add.isError && (
          <p role="alert" className="mb-3 system-sm-regular text-text-destructive">
            {addError}
          </p>
        )}
        <div className="flex items-center justify-between gap-3">
          <span className="system-xs-regular text-text-tertiary">
            {t(($) => $['platformPicker.selected'], { count: selectedIds.length })}
          </span>
          <div className="flex gap-2">
            <DialogClose render={<Button disabled={add.isPending} />}>
              {t(($) => $['action.cancel'])}
            </DialogClose>
            <Button
              variant="primary"
              disabled={!canImport || !selectedIds.length}
              loading={add.isPending}
              onClick={() => {
                if (canImport && selectedIds.length)
                  add.mutate({ body: { candidate_ids: selectedIds } }, { onSuccess: onClose })
              }}
            >
              {t(($) => $['platformPicker.add'])}
            </Button>
          </div>
        </div>
      </div>
    </>
  )
}

export function PlatformContactPickerDialog({
  onOpenChange,
  open,
}: Required<Pick<DialogProps, 'open' | 'onOpenChange'>>) {
  const actionsRef = useRef<DialogActions>(null)
  const [busy, setBusy] = useState(false)
  return (
    <Dialog
      open={open}
      actionsRef={actionsRef}
      onOpenChange={(nextOpen, details) => {
        if (!nextOpen && details.reason !== 'imperative-action' && busy) {
          details.cancel()
          return
        }
        onOpenChange(nextOpen, details)
      }}
      disablePointerDismissal={busy}
    >
      <DialogContent className="h-84 w-86.5 overflow-hidden">
        <PlatformContactPickerContent
          onClose={() => actionsRef.current?.close()}
          onBusyChange={setBusy}
        />
      </DialogContent>
    </Dialog>
  )
}
