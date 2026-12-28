import type { RbacRole } from '@dify/contracts/api/console/workspaces/types.gen'
import type { Ref } from 'react'
import type { RoleEditorTarget } from './role-editor'
import { createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { createSheetHandle } from '@langgenius/dify-ui/sheet'
import {
  useMutation,
  useQuery,
  useQueryClient,
  useSuspenseQueries,
  useSuspenseQuery,
} from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { UpgradeBanner } from '@/app/components/billing/upgrade-banner'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { DeleteDialog } from './delete-dialog'
import { DuplicateRoleDialog } from './duplicate-role-dialog'
import { EditorSheet } from './editor-sheet'
import { PermissionReferenceLink } from './permission-reference-link'
import { getRoleMembers, memberListOptions, roleDuplicationFilter } from './queries'
import { RoleEditor } from './role-editor'
import { RoleList } from './role-list'
import { RoleTableSkeleton } from './role-table-skeleton'
import { RoleViewer } from './role-viewer'
import { SettingsBoundary } from './settings-boundary'
import { useViewerCoversList } from './use-viewer-covers-list'
import { ViewerSheet } from './viewer-sheet'

function RolesPanelHeader({
  addRoleRef,
  disabled,
  onAddRole,
}: {
  addRoleRef?: Ref<HTMLButtonElement>
  disabled: boolean
  onAddRole?: () => void
}) {
  const { t } = useTranslation(['permission'])

  return (
    <div className="mb-2 flex items-start justify-between gap-4">
      <p className="min-w-0 py-1.5 system-sm-regular text-text-tertiary">
        {t(($) => $['role.workspaceRoles.description'])} <PermissionReferenceLink />
      </p>
      <Button
        ref={addRoleRef}
        variant="primary"
        className="shrink-0"
        disabled={disabled}
        onClick={onAddRole}
      >
        <span aria-hidden className="i-ri-add-line size-4" />
        {t(($) => $['role.addRole'])}
      </Button>
    </div>
  )
}

function RolesPanelFallback() {
  return (
    <>
      <RolesPanelHeader disabled />
      <RoleTableSkeleton />
    </>
  )
}

function RolesPanelContent() {
  const { t } = useTranslation(['permission'])
  const locale = useLocale()
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })
  const cloudFeatureQueries: Array<ReturnType<typeof consoleQuery.features.get.queryOptions>> =
    deploymentEdition === 'CLOUD' ? [consoleQuery.features.get.queryOptions()] : []
  const requiresUpgrade = useSuspenseQueries({
    queries: cloudFeatureQueries,
    combine: (results) => results[0]?.data.billing.subscription.plan === 'sandbox',
  })
  const [editorHandle] = useState(() => createSheetHandle<RoleEditorTarget>())
  const [viewerHandle] = useState(() => createSheetHandle<RbacRole>())
  const [deleteHandle] = useState(() => createAlertDialogHandle<RbacRole>())
  const [duplicateHandle] = useState(() => createAlertDialogHandle<RbacRole>())
  const { data: members } = useQuery(memberListOptions(getAccessControlTemplateLanguage(locale)))
  // A new item can land below the fold, and saving moves one to the end, so its row scrolls into view.
  const [savedId, setSavedId] = useState<string>()
  const client = useQueryClient()
  const api = consoleQuery.workspaces.current.rbac.roles.byRoleId
  const duplication = useMutation(api.copy.post.mutationOptions())
  const viewerCoversList = useViewerCoversList()
  const duplicateRole = (role: RbacRole) => {
    if (client.isMutating(roleDuplicationFilter(role.id))) return
    const hasNoMembers = members && getRoleMembers(members, role.id).length === 0
    if (hasNoMembers)
      duplication.mutate(
        { params: { role_id: role.id }, body: { copy_member: false } },
        { onSuccess: ({ id }) => setSavedId(id) },
      )
    else duplicateHandle.openWithPayload(role)
  }
  const deletion = useMutation(api.delete.mutationOptions({ meta: { errorToast: false } }))
  const addRoleRef = useRef<HTMLButtonElement>(null)

  return (
    <>
      {requiresUpgrade && (
        <UpgradeBanner
          title={t(($) => $['role.upgradeTip.title'])}
          description={t(($) => $['role.upgradeTip.description'])}
          className="mb-4"
        />
      )}
      <RolesPanelHeader
        addRoleRef={addRoleRef}
        disabled={requiresUpgrade}
        onAddRole={() => editorHandle.openWithPayload({})}
      />
      <SettingsBoundary fallback={<RoleTableSkeleton />}>
        <RoleList
          editorHandle={editorHandle}
          viewerHandle={viewerHandle}
          savedId={savedId}
          readOnly={requiresUpgrade}
          onDuplicate={duplicateRole}
          onDelete={(role) => deleteHandle.openWithPayload(role)}
        />
      </SettingsBoundary>
      <ViewerSheet handle={viewerHandle}>
        {(role) => (
          <RoleViewer
            role={role}
            requiresUpgrade={requiresUpgrade}
            onDuplicate={() => {
              // The copy shows up in the list.
              if (viewerCoversList) viewerHandle.close()
              duplicateRole(role)
            }}
          />
        )}
      </ViewerSheet>
      <DuplicateRoleDialog handle={duplicateHandle} onDuplicated={setSavedId} />
      <DeleteDialog
        handle={deleteHandle}
        deletion={deletion}
        description={t(($) => $['role.deleteDescription'])}
        fallbackFocusRef={addRoleRef}
        onDelete={(role, options) => deletion.mutate({ params: { role_id: role.id } }, options)}
      />
      <EditorSheet
        handle={editorHandle}
        onOpenChange={(open) => {
          if (open) viewerHandle.close()
        }}
      >
        {(target, refs) => (
          <RoleEditor
            {...target}
            {...refs}
            onSaved={(id) => {
              setSavedId(id)
              editorHandle.close()
            }}
          />
        )}
      </EditorSheet>
    </>
  )
}

export function RolesPanel() {
  return (
    <SettingsBoundary fallback={<RolesPanelFallback />}>
      <RolesPanelContent />
    </SettingsBoundary>
  )
}
