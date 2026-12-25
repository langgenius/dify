import type { AccessPolicy } from '@dify/contracts/api/console/workspaces/types.gen'
import type { PermissionSetEditorTarget } from './permission-set-editor'
import type { PermissionSetViewerTarget } from './permission-set-viewer'
import { createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@langgenius/dify-ui/menu'
import { createSheetHandle } from '@langgenius/dify-ui/sheet'
import { useMutation, usePrefetchQuery, useQueries, useQueryClient } from '@tanstack/react-query'
import { useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { RESOURCE_TYPES } from './access-levels'
import { DeleteDialog } from './delete-dialog'
import { EditorSheet } from './editor-sheet'
import { GroupIcon } from './group-icon'
import { PermissionReferenceLink } from './permission-reference-link'
import { PermissionSetEditor } from './permission-set-editor'
import { PermissionSetList, PermissionSetListSkeleton } from './permission-set-list'
import { PermissionSetViewer } from './permission-set-viewer'
import {
  permissionSetCatalogOptions,
  permissionSetDuplicationFilter,
  permissionSetListOptions,
} from './queries'
import { RbacUpgradeBanner } from './rbac-upgrade-banner'
import { LoadError } from './settings-boundary'
import { useRbacManagementAccess } from './use-rbac-management-access'
import { useViewerCoversList } from './use-viewer-covers-list'
import { ViewerSheet } from './viewer-sheet'

export function PermissionSetsPanel() {
  const { t } = useTranslation(['permission'])
  const language = getAccessControlTemplateLanguage(useLocale())
  const { canManage, requiresUpgrade, openPricing } = useRbacManagementAccess()
  const readOnly = !canManage
  const [editorHandle] = useState(() => createSheetHandle<PermissionSetEditorTarget>())
  const [viewerHandle] = useState(() => createSheetHandle<PermissionSetViewerTarget>())
  // A new item can land below the fold, and saving moves one to the end, so its row scrolls into view.
  const [savedId, setSavedId] = useState<string>()
  const client = useQueryClient()
  const [deleteHandle] = useState(() => createAlertDialogHandle<AccessPolicy>())
  const api = consoleQuery.workspaces.current.rbac.accessPolicies.byPolicyId
  const duplication = useMutation(api.copy.post.mutationOptions())
  const viewerCoversList = useViewerCoversList()
  const duplicateSet = (policy: AccessPolicy) => {
    if (requiresUpgrade) {
      openPricing()
      return
    }
    if (!canManage) return
    if (client.isMutating(permissionSetDuplicationFilter(policy.id))) return
    duplication.mutate(
      { params: { policy_id: policy.id }, query: { language } },
      { onSuccess: ({ id }) => setSavedId(id) },
    )
  }
  const deletion = useMutation(api.delete.mutationOptions({ meta: { errorToast: false } }))
  const lists = useQueries({
    queries: RESOURCE_TYPES.map((resourceType) => permissionSetListOptions(resourceType, language)),
  })
  // The groups appear together instead of pushing each other down, but do not wait for one whose
  // request has failed.
  const isFirstLoad = lists.some(
    (list) => list.isPending && list.failureCount === 0 && list.errorUpdateCount === 0,
  )
  // The sheets open with their permissions instead of loading them.
  usePrefetchQuery(permissionSetCatalogOptions('app'))
  usePrefetchQuery(permissionSetCatalogOptions('dataset'))
  usePrefetchQuery(permissionSetCatalogOptions('agent'))
  const addSetRef = useRef<HTMLButtonElement>(null)
  const id = useId()

  return (
    <>
      {requiresUpgrade && <RbacUpgradeBanner onUpgrade={openPricing} />}
      <div className="flex items-start justify-between gap-4">
        <p className="min-w-0 py-1.5 system-sm-regular text-text-tertiary">
          {t(($) => $['permissionSet.description'])} <PermissionReferenceLink />
        </p>
        {canManage ? (
          <Menu>
            <MenuTrigger render={<Button ref={addSetRef} variant="primary" className="shrink-0" />}>
              <span aria-hidden className="i-ri-add-line size-4" />
              {t(($) => $['accessRule.newPermissionSet'])}
            </MenuTrigger>
            <MenuContent align="end">
              {RESOURCE_TYPES.map((resourceType) => (
                <MenuItem
                  key={resourceType}
                  onClick={() => editorHandle.openWithPayload({ resourceType })}
                >
                  <GroupIcon groupKey={resourceType} />
                  {t(($) => $[`group.${resourceType}`])}
                </MenuItem>
              ))}
            </MenuContent>
          </Menu>
        ) : (
          <Button
            ref={addSetRef}
            variant="primary"
            className="shrink-0"
            disabled={!requiresUpgrade}
            onClick={openPricing}
          >
            <span aria-hidden className="i-ri-add-line size-4" />
            {t(($) => $['accessRule.newPermissionSet'])}
          </Button>
        )}
      </div>
      {lists.map((list, index) => {
        const resourceType = RESOURCE_TYPES[index]!
        return (
          <section key={resourceType} aria-labelledby={`${id}-${resourceType}`}>
            <h3
              id={`${id}-${resourceType}`}
              className="flex items-center gap-1.5 px-3 pt-5 pb-1 system-xs-semibold text-text-tertiary"
            >
              <GroupIcon groupKey={resourceType} />
              {t(($) => $[`group.${resourceType}`])}
            </h3>
            {!isFirstLoad && list.data ? (
              <PermissionSetList
                matrix={list.data.items ?? []}
                resourceType={resourceType}
                editorHandle={editorHandle}
                viewerHandle={viewerHandle}
                savedId={savedId}
                readOnly={readOnly}
                onDuplicate={duplicateSet}
                onDelete={(policy) => deleteHandle.openWithPayload(policy)}
              />
            ) : list.errorUpdateCount > 0 ? (
              <LoadError isRetrying={list.isFetching} onRetry={() => void list.refetch()} />
            ) : (
              <PermissionSetListSkeleton />
            )}
          </section>
        )
      })}
      <ViewerSheet handle={viewerHandle}>
        {(target) => (
          <PermissionSetViewer
            {...target}
            requiresUpgrade={requiresUpgrade}
            onDuplicate={() => {
              // The copy shows up in the list.
              if (viewerCoversList) viewerHandle.close()
              duplicateSet(target.policy)
            }}
          />
        )}
      </ViewerSheet>
      <DeleteDialog
        handle={deleteHandle}
        deletion={deletion}
        description={t(($) => $['permissionSet.deleteDescription'])}
        fallbackFocusRef={addSetRef}
        onDelete={(policy, options) =>
          deletion.mutate({ params: { policy_id: policy.id } }, options)
        }
      />
      <EditorSheet
        handle={editorHandle}
        onOpenChange={(open) => {
          if (open) viewerHandle.close()
        }}
      >
        {(target, refs) => (
          <PermissionSetEditor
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
