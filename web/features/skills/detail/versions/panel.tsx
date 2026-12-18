'use client'

import type { SkillVersionResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { RefObject } from 'react'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  createDialogHandle,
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
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'
import { Popover, PopoverClose, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { useMutation } from '@tanstack/react-query'
import { useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import useTimestamp from '@/hooks/use-timestamp'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { getAdjacentFocusTargets } from '@/utils/get-adjacent-focus-targets'
import { RestoreVersionDialogContent } from './restore-dialog'
import { getSkillVersionTitle } from './title'

type VersionFilterValue = 'all' | 'onlyNamed'

type DeleteVersionDialogPayload = {
  version: SkillVersionResponse
  adjacentFocusTargets: HTMLElement[]
  fallbackFocus: { current: HTMLElement | null }
}

function VersionTimelineDot({
  isActive,
  isFirst,
  isLast,
}: {
  isActive: boolean
  isFirst: boolean
  isLast: boolean
}) {
  return (
    <div className="relative flex w-4.5 shrink-0 justify-center pt-1.5">
      {!isFirst && <div className="absolute top-0 h-2 w-0.5 bg-divider-subtle" />}
      <span
        aria-hidden
        className={cn(
          'relative z-1 size-2 rounded-full border-2 bg-components-panel-bg',
          isActive ? 'border-text-accent' : 'border-text-quaternary',
        )}
      />
      {!isLast && <div className="absolute top-3 -bottom-4.5 w-0.5 bg-divider-subtle" />}
    </div>
  )
}

function CurrentDraftItem({
  buttonRef,
  isActive,
  isLast,
  onSelect,
}: {
  buttonRef: RefObject<HTMLButtonElement | null>
  isActive: boolean
  isLast: boolean
  onSelect: () => void
}) {
  const { t } = useTranslation(['skill'])

  return (
    <button
      ref={buttonRef}
      type="button"
      aria-current={isActive ? 'true' : undefined}
      onClick={onSelect}
      className={cn(
        'flex w-full items-start gap-1 rounded-lg py-1 ps-2 pe-1.25 text-start outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
        isActive ? 'bg-state-accent-active' : 'hover:bg-state-base-hover',
      )}
    >
      <VersionTimelineDot isActive={isActive} isFirst isLast={isLast} />
      <span
        className={cn(
          'min-w-0 flex-1 truncate py-1 system-sm-semibold',
          isActive ? 'text-text-accent' : 'text-text-secondary',
        )}
      >
        {t(($) => $['skillManagement.detail.currentDraft'])}
      </span>
    </button>
  )
}

function VersionFilter({
  value,
  onChange,
}: {
  value: VersionFilterValue
  onChange: (value: VersionFilterValue) => void
}) {
  const { t } = useTranslation(['skill'])
  const { t: tWorkflow } = useTranslation(['workflowHistory'])
  const isFiltering = value !== 'all'

  return (
    <Popover>
      <PopoverTrigger
        render={
          <button
            type="button"
            aria-label={`${t(($) => $['skillManagement.detail.versions'])}: ${
              value === 'all'
                ? tWorkflow(($) => $['versionHistory.filter.all'], { ns: 'workflowHistory' })
                : tWorkflow(($) => $['versionHistory.filter.onlyShowNamedVersions'], {
                    ns: 'workflowHistory',
                  })
            }`}
            className={cn(
              'flex size-6 shrink-0 items-center justify-center rounded-md p-0.5',
              isFiltering
                ? 'bg-state-accent-active-alt text-text-accent'
                : 'text-text-tertiary hover:bg-state-base-hover hover:text-text-secondary',
            )}
          >
            <span aria-hidden className="i-ri-filter-3-line size-4" />
          </button>
        }
      />
      <PopoverContent
        align="end"
        sideOffset={4}
        alignOffset={55}
        className="border-none bg-transparent shadow-none"
      >
        <div className="flex w-62 flex-col rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur p-1 shadow-lg shadow-shadow-shadow-5 backdrop-blur-[5px]">
          {(['all', 'onlyNamed'] as const).map((filterValue) => (
            <PopoverClose
              key={filterValue}
              render={
                <button
                  type="button"
                  className="flex h-8 w-full items-center justify-between gap-1 rounded-lg px-2 text-start outline-hidden hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                  onClick={() => onChange(filterValue)}
                />
              }
            >
              <span className="min-w-0 flex-1 truncate system-md-regular text-text-primary">
                {filterValue === 'all'
                  ? tWorkflow(($) => $['versionHistory.filter.all'], { ns: 'workflowHistory' })
                  : tWorkflow(($) => $['versionHistory.filter.onlyShowNamedVersions'], {
                      ns: 'workflowHistory',
                    })}
              </span>
              {value === filterValue && (
                <span aria-hidden className="i-ri-check-line size-4 shrink-0 text-text-accent" />
              )}
            </PopoverClose>
          ))}
        </div>
      </PopoverContent>
    </Popover>
  )
}

function VersionRow({
  isFirst,
  isLast,
  onDelete,
  onRename,
  onRestore,
  onSelect,
  selected,
  version,
}: {
  isFirst: boolean
  isLast: boolean
  onDelete: (item: HTMLLIElement | null) => void
  onRename: () => void
  onRestore: () => void
  onSelect: (versionId: string | null) => void
  selected: boolean
  version: SkillVersionResponse
}) {
  const { t } = useTranslation(['skill'])
  const { t: tCommon } = useTranslation(['common'])
  const { formatTime } = useTimestamp()
  const rowRef = useRef<HTMLLIElement>(null)
  const publishedBy = version.published_by_name ?? version.published_by ?? '-'
  const versionTitle = getSkillVersionTitle(version)
  const versionInfoLabel = version.is_latest
    ? t(($) => $['skillManagement.detail.editVersionInfo'])
    : t(($) => $['skillManagement.detail.nameThisVersion'])

  return (
    <li ref={rowRef} className="group relative">
      <div
        className={cn(
          'relative flex w-full items-start gap-1 rounded-lg py-1 ps-2 pe-1.25 text-start outline-hidden focus-within:outline-2 focus-within:outline-offset-0 focus-within:outline-state-accent-solid focus-within:outline-solid',
          selected ? 'bg-state-accent-active' : 'hover:bg-state-base-hover',
        )}
      >
        <VersionTimelineDot isActive={selected} isFirst={isFirst} isLast={isLast} />
        <button
          type="button"
          aria-current={selected ? 'true' : undefined}
          className="min-w-0 flex-1 py-0.5 text-start outline-hidden"
          onClick={() => onSelect(version.id)}
        >
          <span className="flex min-w-0 flex-col gap-0.5">
            <span className="flex min-w-0 items-center gap-1 py-px pe-6">
              <span
                className={cn(
                  'min-w-0 flex-1 truncate system-sm-semibold',
                  selected ? 'text-text-accent' : 'text-text-secondary',
                )}
              >
                {versionTitle}
              </span>
              {version.is_latest && (
                <Badge tone="accent" size="xs">
                  {t(($) => $['skillManagement.detail.latest'])}
                </Badge>
              )}
            </span>
            {version.publish_note && (
              <span className="block system-xs-regular wrap-break-word text-text-secondary">
                {version.publish_note}
              </span>
            )}
            <span className="block truncate pt-0.5 system-xs-regular text-text-tertiary">
              {t(($) => $['skillManagement.detail.versionPublishedMeta'], {
                name: publishedBy,
                time: formatTime(
                  version.created_at,
                  t(($) => $['skillManagement.dateTimeFormat']),
                ),
              })}
            </span>
          </span>
        </button>
        <Menu modal={false}>
          <MenuTrigger
            aria-label={tCommon(($) => $['operation.more'])}
            className="absolute inset-e-1 top-1 flex size-6 shrink-0 items-center justify-center overflow-hidden rounded-md border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg p-1 opacity-0 shadow-xs group-hover:opacity-100 focus-visible:opacity-100 data-popup-open:opacity-100"
          >
            <span aria-hidden className="i-ri-more-fill size-4 text-text-tertiary" />
          </MenuTrigger>
          <MenuContent align="end" className="w-46">
            <MenuItem onClick={onRestore}>
              {t(($) => $['skillManagement.detail.restoreVersion'])}
            </MenuItem>
            <MenuItem onClick={onRename}>{versionInfoLabel}</MenuItem>
            {!version.is_latest && (
              <>
                <MenuSeparator />
                <MenuItem variant="destructive" onClick={() => onDelete(rowRef.current)}>
                  {tCommon(($) => $['operation.delete'])}
                </MenuItem>
              </>
            )}
          </MenuContent>
        </Menu>
      </div>
    </li>
  )
}

export function SkillVersionPanel({
  onClose,
  onSelect,
  selectedVersionId,
  skillId,
  versions,
}: {
  onClose: () => void
  onSelect: (versionId: string | null) => void
  selectedVersionId: string | null
  skillId: string
  versions: SkillVersionResponse[]
}) {
  const { t } = useTranslation(['skill'])
  const { t: tCommon } = useTranslation(['common'])
  const { t: tWorkflow } = useTranslation(['workflowHistory'])
  const currentDraftRef = useRef<HTMLButtonElement>(null)
  const [filterValue, setFilterValue] = useState<VersionFilterValue>('all')
  const [renameHandle] = useState(() => createDialogHandle<SkillVersionResponse>())
  const [restoreHandle] = useState(() => createAlertDialogHandle<SkillVersionResponse>())
  const [deleteHandle] = useState(() => createAlertDialogHandle<DeleteVersionDialogPayload>())
  const titleId = useId()
  const renameMutation = useMutation(
    consoleQuery.workspaces.current.skills.bySkillId.versions.byVersionId.patch.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const restoreMutation = useMutation(
    consoleQuery.workspaces.current.skills.bySkillId.restore.post.mutationOptions(),
  )
  const deleteMutation = useMutation(
    consoleQuery.workspaces.current.skills.bySkillId.versions.byVersionId.delete.mutationOptions(),
  )
  const filteredVersions = versions.filter((version) => {
    if (filterValue === 'onlyNamed') return !!version.version_name

    return true
  })

  return (
    <section aria-labelledby={titleId} className="flex w-67 shrink-0 flex-col py-1">
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-s-lg bg-components-panel-bg">
        <div className="flex shrink-0 items-center gap-2 ps-4 pe-3 pt-3">
          <h2 id={titleId} className="min-w-0 flex-1 truncate system-xl-semibold text-text-primary">
            {t(($) => $['skillManagement.detail.versions'])}
          </h2>
          <VersionFilter value={filterValue} onChange={setFilterValue} />
          <div className="h-3.5 w-px shrink-0 bg-divider-regular" />
          <button
            type="button"
            aria-label={t(($) => $['skillManagement.detail.closeVersions'])}
            className="flex size-6 shrink-0 items-center justify-center rounded-md p-0.5 text-text-tertiary outline-hidden hover:bg-state-base-hover hover:text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
            onClick={onClose}
          >
            <span aria-hidden className="i-ri-close-line size-4" />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-x-hidden overflow-y-auto px-3 py-2">
          <div className="flex min-w-0 flex-col gap-px">
            <CurrentDraftItem
              buttonRef={currentDraftRef}
              isActive={selectedVersionId === null}
              isLast={filteredVersions.length === 0}
              onSelect={() => onSelect(null)}
            />
            {versions.length === 0 && (
              <p className="rounded-lg px-3 py-6 text-center system-sm-regular text-text-tertiary">
                {t(($) => $['skillManagement.detail.noVersions'])}
              </p>
            )}
            {versions.length > 0 && filteredVersions.length === 0 && (
              <div className="rounded-lg px-3 py-6 text-center">
                <p className="system-sm-regular text-text-tertiary">
                  {tWorkflow(($) => $['versionHistory.filter.empty'], { ns: 'workflowHistory' })}
                </p>
                <button
                  type="button"
                  className="mt-2 rounded-md px-2 py-1 system-xs-medium text-text-accent outline-hidden hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                  onClick={() => setFilterValue('all')}
                >
                  {tWorkflow(($) => $['versionHistory.filter.reset'], { ns: 'workflowHistory' })}
                </button>
              </div>
            )}
            {filteredVersions.length > 0 && (
              <ul className="flex flex-col gap-px">
                {filteredVersions.map((version, index) => (
                  <VersionRow
                    key={version.id}
                    isFirst={false}
                    isLast={index === filteredVersions.length - 1}
                    version={version}
                    selected={selectedVersionId === version.id}
                    onSelect={onSelect}
                    onRename={() => renameHandle.openWithPayload(version)}
                    onRestore={() => restoreHandle.openWithPayload(version)}
                    onDelete={(item) =>
                      deleteHandle.openWithPayload({
                        version,
                        adjacentFocusTargets: getAdjacentFocusTargets(item, (sibling) =>
                          sibling.querySelector<HTMLElement>('button'),
                        ),
                        fallbackFocus: { current: null },
                      })
                    }
                  />
                ))}
              </ul>
            )}
          </div>
        </div>
      </div>
      <Dialog
        handle={renameHandle}
        onOpenChange={(open, details) => {
          if (!open && renameMutation.isPending && details.reason !== 'imperative-action')
            details.cancel()
        }}
      >
        {({ payload }) => {
          if (!payload) return null
          const versionInfoLabel = payload.is_latest
            ? t(($) => $['skillManagement.detail.editVersionInfo'])
            : t(($) => $['skillManagement.detail.nameThisVersion'])
          return (
            <DialogContent className="w-120">
              <DialogHeader>
                <DialogTitle>{versionInfoLabel}</DialogTitle>
                <DialogDescription className="sr-only">
                  {t(($) => $['skillManagement.detail.renameVersionPrompt'])}
                </DialogDescription>
                <DialogHeaderCloseButton aria-label={tCommon(($) => $['operation.close'])} />
              </DialogHeader>
              <Form<{ versionTitle: string; publishNote: string }>
                className="contents"
                onFormSubmit={({ versionTitle, publishNote }) => {
                  if (renameMutation.isPending) return
                  renameMutation.mutate(
                    {
                      params: {
                        skill_id: skillId,
                        version_id: payload.id,
                      },
                      body: {
                        publish_note: publishNote,
                        version_name: versionTitle.trim(),
                      },
                    },
                    {
                      onSuccess: () => renameHandle.close(),
                      onError: (error) => {
                        toast.error(
                          getErrorMessage(error) ??
                            t(($) => $['skillManagement.detail.renameVersionFailed']),
                        )
                      },
                    },
                  )
                }}
              >
                <DialogBody className="flex flex-col gap-y-4">
                  <Field name="versionTitle">
                    <FieldLabel className="system-sm-semibold">
                      {t(($) => $['skillManagement.detail.versionTitle'])}
                    </FieldLabel>
                    <Input
                      defaultValue={payload.version_name}
                      placeholder={t(($) => $['skillManagement.detail.nameThisVersion'])}
                      disabled={renameMutation.isPending}
                    />
                  </Field>
                  <Field name="publishNote">
                    <FieldLabel className="system-sm-semibold">
                      {t(($) => $['skillManagement.detail.versionPublishNote'])}
                    </FieldLabel>
                    <Textarea
                      defaultValue={payload.publish_note}
                      placeholder={t(
                        ($) => $['skillManagement.detail.versionPublishNotePlaceholder'],
                      )}
                      disabled={renameMutation.isPending}
                    />
                  </Field>
                </DialogBody>
                <DialogFooter>
                  <DialogClose render={<Button disabled={renameMutation.isPending} />}>
                    {tCommon(($) => $['operation.cancel'])}
                  </DialogClose>
                  <Button variant="primary" loading={renameMutation.isPending} type="submit">
                    {t(($) => $['skillManagement.detail.publish'])}
                  </Button>
                </DialogFooter>
              </Form>
            </DialogContent>
          )
        }}
      </Dialog>
      <AlertDialog
        handle={restoreHandle}
        onOpenChange={(open, details) => {
          if (!open && restoreMutation.isPending && details.reason !== 'imperative-action')
            details.cancel()
        }}
      >
        {({ payload }) =>
          payload && (
            <RestoreVersionDialogContent
              isPending={restoreMutation.isPending}
              versionTitle={getSkillVersionTitle(payload)}
              onConfirm={() => {
                if (restoreMutation.isPending) return
                restoreMutation.mutate(
                  {
                    params: { skill_id: skillId },
                    body: { version_id: payload.id, version_name: payload.version_name },
                  },
                  {
                    onSuccess: () => {
                      restoreHandle.close()
                      onSelect(null)
                    },
                  },
                )
              }}
            />
          )
        }
      </AlertDialog>
      <AlertDialog
        handle={deleteHandle}
        onOpenChange={(open, details) => {
          if (!open && deleteMutation.isPending && details.reason !== 'imperative-action')
            details.cancel()
        }}
      >
        {({ payload }) => (
          <AlertDialogContent
            finalFocus={() => {
              const fallback = payload?.fallbackFocus.current
              if (!fallback) return true
              const target =
                payload.adjacentFocusTargets.find((element) => element.isConnected) ?? fallback
              target.focus({ preventScroll: true })
              return false
            }}
          >
            {payload && (
              <>
                <AlertDialogHeader>
                  <AlertDialogTitle>
                    {t(($) => $['skillManagement.detail.deleteVersionConfirm'])}
                  </AlertDialogTitle>
                  <AlertDialogDescription>
                    {getSkillVersionTitle(payload.version)}
                  </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancelButton disabled={deleteMutation.isPending}>
                    {tCommon(($) => $['operation.cancel'])}
                  </AlertDialogCancelButton>
                  <AlertDialogConfirmButton
                    loading={deleteMutation.isPending}
                    onClick={() => {
                      if (deleteMutation.isPending) return
                      deleteMutation.mutate(
                        { params: { skill_id: skillId, version_id: payload.version.id } },
                        {
                          onSuccess: () => {
                            payload.fallbackFocus.current = currentDraftRef.current
                            deleteHandle.close()
                            onSelect(null)
                          },
                        },
                      )
                    }}
                  >
                    {tCommon(($) => $['operation.delete'])}
                  </AlertDialogConfirmButton>
                </AlertDialogFooter>
              </>
            )}
          </AlertDialogContent>
        )}
      </AlertDialog>
    </section>
  )
}
