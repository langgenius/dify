import type {
  PersonalAccessTokenCreatePayload,
  PersonalAccessTokenDetailResponse,
  PersonalAccessTokenResourceResponse,
  PersonalAccessTokenResponse,
  PersonalAccessTokenWorkspaceResponse,
} from '@dify/contracts/api/console/account/types.gen'
import type { ReactNode, SubmitEvent } from 'react'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { DialogClose, DialogTitle } from '@langgenius/dify-ui/dialog'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset } from '@langgenius/dify-ui/fieldset'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Input } from '@langgenius/dify-ui/input'
import { SegmentedControl, SegmentedControlItem } from '@langgenius/dify-ui/segmented-control'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemText,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useMutation } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { v4 as uuid4 } from 'uuid'
import { TextLink } from '@/app/components/base/text-link'
import { useDocLink } from '@/context/i18n'
import { consoleQuery } from '@/service/console'
import { getHttpErrorStatus } from '@/service/http-error'
import { getErrorMessage } from '@/utils/error-message'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { PickerListFrame, PickerListLoading } from './picker-list'
import ResourcePicker from './resource-picker'
import { useTokenClipboard } from './use-token-clipboard'
import WorkspacePicker from './workspace-picker'

type ScopeMode = PersonalAccessTokenResponse['resource_scope_mode']

export default function TokenForm({
  listedToken,
  initial: initialData,
  loadError,
  onReload,
  duplicate = false,
  onSaved,
}: {
  /** The saved token as its list shows it, displayed read-only until `initial` arrives. */
  listedToken?: PersonalAccessTokenResponse
  initial?: PersonalAccessTokenDetailResponse
  /** Shown in place of the form when `initial` could not load. */
  loadError?: ReactNode
  duplicate?: boolean
  onSaved?: () => void
  onReload?: () => Promise<void>
}) {
  const { t, i18n } = useTranslation(['accountSettings', 'common'])
  const docLink = useDocLink()
  // The draft and its optimistic-lock version belong to the same editing session.
  const [initial, setInitial] = useState(initialData)
  if (!initial && initialData) setInitial(initialData)
  const savedToken = initial?.token ?? listedToken
  const loading = savedToken !== undefined && !initial
  const [reloading, setReloading] = useState(false)
  const isEdit = savedToken !== undefined && !duplicate
  const editExpired = isEdit && initialData?.token.status === 'expired'
  const excludedResources = duplicate
    ? (initial?.resources.filter((resource) => !resource.available).length ?? 0)
    : 0
  const excludedWorkspaces = duplicate
    ? (initial?.workspaces.filter((workspace) => !workspace.available).length ?? 0)
    : 0
  const excludedItems = [
    excludedResources > 0
      ? t(($) => $['personalAccessToken.resourcesCount'], { count: excludedResources })
      : null,
    excludedWorkspaces > 0
      ? t(($) => $['personalAccessToken.workspacesCount'], { count: excludedWorkspaces })
      : null,
  ]
    .flatMap((item) => (item === null ? [] : [item]))
    .join(' and ')
  const [nameDraft, setNameDraft] = useState<string>()
  const name = nameDraft ?? savedToken?.name ?? ''
  const [expiration, setExpiration] =
    useState<NonNullable<PersonalAccessTokenCreatePayload['expiration']>>('90_days')
  const [resourceModeDraft, setResourceModeDraft] = useState<ScopeMode>()
  const resourceMode = resourceModeDraft ?? savedToken?.resource_scope_mode ?? 'all'
  const [workspaceModeDraft, setWorkspaceModeDraft] = useState<ScopeMode>()
  const workspaceMode = workspaceModeDraft ?? savedToken?.workspace_scope_mode ?? 'none'
  const [resourcesDraft, setResourcesDraft] = useState<PersonalAccessTokenResourceResponse[]>()
  const resources =
    resourcesDraft ?? initial?.resources.filter((item) => !duplicate || item.available) ?? []
  const [workspacesDraft, setWorkspacesDraft] = useState<PersonalAccessTokenWorkspaceResponse[]>()
  const workspaces =
    workspacesDraft ?? initial?.workspaces.filter((item) => !duplicate || item.available) ?? []
  const [expanded, setExpanded] = useState<'resources' | 'workspaces'>('resources')
  const { copied, failed: copyFailed, copySecret } = useTokenClipboard()
  const attemptRef = useRef<{ fingerprint: string; key: string } | null>(null)
  const create = useMutation(
    consoleQuery.account.personalAccessTokens.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const created = create.data
  const update = useMutation(
    consoleQuery.account.personalAccessTokens.byTokenId.patch.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const pending = create.isPending || update.isPending
  const options = [
    { value: '30_days', label: t(($) => $['personalAccessToken.days'], { count: 30 }) },
    { value: '90_days', label: t(($) => $['personalAccessToken.days'], { count: 90 }) },
    { value: '180_days', label: t(($) => $['personalAccessToken.days'], { count: 180 }) },
    { value: '365_days', label: t(($) => $['personalAccessToken.days'], { count: 365 }) },
    { value: 'never', label: t(($) => $['personalAccessToken.never']) },
  ] satisfies {
    value: NonNullable<PersonalAccessTokenCreatePayload['expiration']>
    label: string
  }[]
  const resourceCount = loading ? savedToken.resource_count : resources.length
  const workspaceCount = loading ? savedToken.workspace_count : workspaces.length
  const validScope =
    (resourceMode !== 'selected' || resourceCount > 0) &&
    (workspaceMode !== 'selected' || workspaceCount > 0)
  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (loading || !name.trim() || !validScope || editExpired || pending) return
    const body: PersonalAccessTokenCreatePayload = {
      name: name.trim(),
      expiration,
      resource_scope: {
        mode: resourceMode,
        resources:
          resourceMode === 'selected'
            ? resources.map(({ resource_id, resource_type }) => ({ resource_id, resource_type }))
            : [],
      },
      workspace_scope: {
        mode: workspaceMode,
        workspace_ids:
          workspaceMode === 'selected' ? workspaces.map((item) => item.workspace_id) : [],
      },
    }
    const fingerprint = JSON.stringify(body)
    if (initial && !duplicate) {
      update.mutate(
        {
          params: { token_id: initial.token.id },
          body: {
            name: body.name,
            resource_scope: body.resource_scope,
            workspace_scope: body.workspace_scope,
            version: initial.token.version,
          },
        },
        { onSuccess: onSaved },
      )
      return
    }
    if (attemptRef.current?.fingerprint !== fingerprint)
      attemptRef.current = { fingerprint, key: uuid4() }
    create.mutate({ body, headers: { 'Idempotency-Key': attemptRef.current.key } })
  }
  return (
    <>
      <div className="ps-6 pe-14 pt-6 pb-3">
        <DialogTitle>
          {created
            ? t(($) => $['personalAccessToken.createdTitle'])
            : isEdit
              ? t(($) => $['personalAccessToken.editTitle'])
              : duplicate
                ? t(($) => $['personalAccessToken.duplicateTitle'])
                : t(($) => $['personalAccessToken.createTitle'])}
        </DialogTitle>
        <DialogClose
          render={
            <IconButton
              aria-label={t(($) => $['operation.close'], { ns: 'common' })}
              className="absolute inset-e-5 top-5"
              disabled={pending}
            >
              <span aria-hidden="true" className="i-ri-close-line size-4" />
            </IconButton>
          }
        />
      </div>
      {created && (
        <div data-pat-created className="px-6 pb-5">
          <p className="mb-6 system-sm-regular text-text-secondary">
            {created.name} · {t(($) => $['personalAccessToken.expires'])}{' '}
            {created.expires_at
              ? new Date(created.expires_at).toLocaleDateString(i18n.language)
              : t(($) => $['personalAccessToken.never'])}
          </p>
          {created.secret ? (
            <div className="flex items-center gap-2">
              <Input
                aria-label={t(($) => $['resourceAccessToken.token'])}
                readOnly
                value={created.secret}
                className="font-mono"
              />
              <Button
                variant="primary"
                onClick={() => {
                  return copySecret(created.secret ?? '')
                }}
              >
                {copied
                  ? t(($) => $['operation.copied'], { ns: 'common' })
                  : t(($) => $['operation.copy'], { ns: 'common' })}
              </Button>
            </div>
          ) : (
            <p role="alert" className="system-xs-regular text-text-warning">
              {t(($) => $['personalAccessToken.secretUnavailable'])}
            </p>
          )}
          {copyFailed && (
            <p role="alert" className="mt-2 system-xs-regular text-text-warning">
              {t(($) => $['personalAccessToken.copyFailed'])}
            </p>
          )}
          <p className="mt-2 system-xs-regular text-text-tertiary">
            {t(($) => $['personalAccessToken.copyNow'])}
          </p>
          <div className="mt-12 flex items-center justify-between gap-4">
            <TextLink
              href={docLink('/cli/access-tokens')}
              target="_blank"
              className="shrink-0 system-xs-medium"
            >
              {t(($) => $['personalAccessToken.howToUseIt'])}
            </TextLink>
          </div>
          <div className="mt-6 flex justify-end">
            <DialogClose render={<Button />}>{t(($) => $['resourceAccessToken.done'])}</DialogClose>
          </div>
        </div>
      )}
      {!created && loadError}
      {!created && !loadError && (
        <form onSubmit={submit} aria-busy={loading || undefined}>
          <Fieldset disabled={pending || loading} className="flex flex-col gap-5 px-6 py-3">
            {duplicate && (
              <p className="system-xs-regular text-text-tertiary">
                {t(($) => $['personalAccessToken.duplicateDescription'])}
              </p>
            )}
            {duplicate && loading && savedToken.unavailable_count > 0 && (
              <SkeletonText className="w-80 system-xs-regular" />
            )}
            {duplicate && excludedItems && (
              <p className="system-xs-regular text-text-warning">
                {t(($) => $['personalAccessToken.excludedAccess'], { items: excludedItems })}
              </p>
            )}
            <div className="flex flex-wrap gap-4">
              <Field name="name" className="min-w-48 flex-1">
                <FieldLabel>{t(($) => $['resourceAccessToken.name'])}</FieldLabel>
                <Input
                  required
                  maxLength={255}
                  value={name}
                  onChange={(event) => setNameDraft(event.target.value)}
                />
              </Field>
              {!isEdit && (
                <div className="grid w-49.25 gap-1">
                  <Select
                    value={expiration}
                    items={options}
                    onValueChange={(value) => {
                      if (value) setExpiration(value)
                    }}
                  >
                    <SelectLabel>{t(($) => $['personalAccessToken.expiration'])}</SelectLabel>
                    <SelectTrigger>
                      <SelectValue />
                      <SelectIcon />
                    </SelectTrigger>
                    <SelectContent>
                      {options.map((option) => (
                        <SelectItem key={option.value} value={option.value}>
                          <SelectItemText>{option.label}</SelectItemText>
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              )}
            </div>
            <div className="grid grid-cols-1 items-center gap-x-3 border-t border-components-panel-border pt-4 sm:grid-cols-[auto_minmax(0,1fr)]">
              <h3
                id="pat-call-apps"
                className="col-span-full mb-2 system-sm-semibold text-text-secondary"
              >
                {t(($) => $['resourceAccessToken.resources'])}
              </h3>
              <SegmentedControl
                className="justify-self-start"
                aria-labelledby="pat-call-apps"
                value={resourceMode}
                onValueChange={(value) => {
                  setResourceModeDraft(value)
                  if (value === 'selected' || workspaceMode === 'selected') setExpanded('resources')
                }}
              >
                <SegmentedControlItem value="all" className="data-checked:text-text-primary">
                  {t(($) => $['personalAccessToken.all'])}
                </SegmentedControlItem>
                <SegmentedControlItem value="selected" className="data-checked:text-text-primary">
                  {t(($) => $['personalAccessToken.selected'])}
                  {resourceMode === 'selected' && resourceCount > 0 && (
                    <Badge aria-hidden size="xs" className="ms-1">
                      {resourceCount}
                    </Badge>
                  )}
                </SegmentedControlItem>
                <SegmentedControlItem value="none" className="data-checked:text-text-primary">
                  {t(($) => $['personalAccessToken.none'])}
                </SegmentedControlItem>
              </SegmentedControl>
              {loading && resourceMode === 'selected' && (
                <>
                  <Skeleton className="mt-2 h-8 rounded-lg sm:mt-0" />
                  <PickerListFrame>
                    <PickerListLoading
                      label={t(($) => $['resourceAccessToken.loadingResources'])}
                    />
                  </PickerListFrame>
                </>
              )}
              {!loading && resourceMode === 'selected' && expanded === 'resources' && (
                <ResourcePicker
                  selected={resources}
                  onToggle={(resource) =>
                    setResourcesDraft(
                      resources.some(
                        (item) =>
                          item.resource_type === resource.resource_type &&
                          item.resource_id === resource.resource_id,
                      )
                        ? resources.filter(
                            (item) =>
                              item.resource_type !== resource.resource_type ||
                              item.resource_id !== resource.resource_id,
                          )
                        : [...resources, resource],
                    )
                  }
                />
              )}
              {resourceMode === 'selected' ? (
                expanded !== 'resources' && (
                  <Button
                    className="col-span-full mt-2 justify-self-start"
                    variant="ghost-accent"
                    onClick={() => setExpanded('resources')}
                  >
                    {t(($) => $['operation.selectCount'], {
                      ns: 'common',
                      count: resourceCount,
                    })}{' '}
                    · {t(($) => $['operation.edit'], { ns: 'common' })}
                  </Button>
                )
              ) : (
                <p className="col-span-full mt-2 system-xs-regular text-text-tertiary">
                  {resourceMode === 'all'
                    ? t(($) => $['personalAccessToken.allIncludingFuture'])
                    : resourceMode === 'none'
                      ? t(($) => $['personalAccessToken.noResourceCalls'])
                      : t(($) => $['personalAccessToken.scopeRequired'])}
                </p>
              )}
            </div>
            <div className="grid grid-cols-1 items-center gap-x-3 border-t border-components-panel-border pt-4 sm:grid-cols-[auto_minmax(0,1fr)]">
              <h3
                id="pat-manage-workspaces"
                className="col-span-full mb-2 system-sm-semibold text-text-secondary"
              >
                {t(($) => $['personalAccessToken.manageWorkspaces'])}
              </h3>
              <SegmentedControl
                className="justify-self-start"
                aria-labelledby="pat-manage-workspaces"
                value={workspaceMode}
                onValueChange={(value) => {
                  setWorkspaceModeDraft(value)
                  if (value === 'selected' || resourceMode === 'selected') setExpanded('workspaces')
                }}
              >
                <SegmentedControlItem value="all" className="data-checked:text-text-primary">
                  {t(($) => $['personalAccessToken.all'])}
                </SegmentedControlItem>
                <SegmentedControlItem value="selected" className="data-checked:text-text-primary">
                  {t(($) => $['personalAccessToken.selected'])}
                  {workspaceMode === 'selected' && workspaceCount > 0 && (
                    <Badge aria-hidden size="xs" className="ms-1">
                      {workspaceCount}
                    </Badge>
                  )}
                </SegmentedControlItem>
                <SegmentedControlItem value="none" className="data-checked:text-text-primary">
                  {t(($) => $['personalAccessToken.none'])}
                </SegmentedControlItem>
              </SegmentedControl>
              {workspaceMode === 'selected' && expanded === 'workspaces' && (
                <WorkspacePicker
                  selected={workspaces}
                  onToggle={(workspace) =>
                    setWorkspacesDraft(
                      workspaces.some((item) => item.workspace_id === workspace.workspace_id)
                        ? workspaces.filter((item) => item.workspace_id !== workspace.workspace_id)
                        : [...workspaces, workspace],
                    )
                  }
                />
              )}
              {workspaceMode === 'selected' ? (
                expanded !== 'workspaces' && (
                  <Button
                    className="col-span-full mt-2 justify-self-start"
                    variant="ghost-accent"
                    onClick={() => setExpanded('workspaces')}
                  >
                    {t(($) => $['operation.selectCount'], {
                      ns: 'common',
                      count: workspaceCount,
                    })}{' '}
                    · {t(($) => $['operation.edit'], { ns: 'common' })}
                  </Button>
                )
              ) : (
                <p className="col-span-full mt-2 system-xs-regular text-text-tertiary">
                  {workspaceMode === 'all'
                    ? t(($) => $['personalAccessToken.allIncludingFuture'])
                    : workspaceMode === 'none'
                      ? t(($) => $['personalAccessToken.noWorkspaceOperations'])
                      : t(($) => $['personalAccessToken.scopeRequired'])}
                </p>
              )}
            </div>
            {!validScope && (
              <p role="alert" className="system-xs-regular text-text-warning">
                {t(($) => $['personalAccessToken.scopeRequired'])}
              </p>
            )}
          </Fieldset>
          {(create.isError ||
            (update.isError && !editExpired && getHttpErrorStatus(update.error) !== 409)) && (
            <p role="alert" className="px-6 system-xs-regular text-text-warning">
              {getErrorMessage(isEdit ? update.error : create.error) ??
                t(($) => $['api.actionFailed'], { ns: 'common' })}
            </p>
          )}
          {editExpired && (
            <p role="alert" className="px-6 system-xs-regular text-text-warning">
              {t(($) => $['personalAccessToken.expired'])}
            </p>
          )}
          {getHttpErrorStatus(update.error) === 409 && onReload && (
            <div role="alert" className="px-6 py-2">
              <p className="system-xs-regular text-text-warning">
                {t(($) => $['personalAccessToken.conflict'])}
              </p>
              <Button
                loading={reloading}
                onClick={async () => {
                  setReloading(true)
                  await runWithCleanup(
                    async () => {
                      await onReload()
                    },
                    () => {
                      setReloading(false)
                    },
                  )
                }}
              >
                {t(($) => $['personalAccessToken.reload'])}
              </Button>
            </div>
          )}
          <div className="flex justify-end gap-2 px-6 py-4">
            <DialogClose render={<Button disabled={pending} />}>
              {t(($) => $['operation.cancel'], { ns: 'common' })}
            </DialogClose>
            <Button
              type="submit"
              variant="primary"
              loading={pending}
              disabled={loading || !name.trim() || !validScope || editExpired}
            >
              {isEdit
                ? t(($) => $['operation.save'], { ns: 'common' })
                : t(($) => $['operation.create'], { ns: 'common' })}
            </Button>
          </div>
        </form>
      )}
    </>
  )
}
