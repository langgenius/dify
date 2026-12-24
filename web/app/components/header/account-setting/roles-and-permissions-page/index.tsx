import type {
  AccessPolicy,
  RbacResourceType,
  RbacRole,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { AccountSettingTab } from '../constants'
import type { PermissionSetEditorTarget } from './permission-set-editor'
import type { PermissionSetViewerTarget } from './permission-set-viewer'
import type { RoleEditorTarget } from './role-editor'
import { createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { SegmentedControl, SegmentedControlItem } from '@langgenius/dify-ui/segmented-control'
import { createSheetHandle } from '@langgenius/dify-ui/sheet'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { useMutation, usePrefetchQuery, useQuery } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { TextLink } from '@/app/components/base/text-link'
import { getEnterpriseDocUrl } from '@/context/i18n'
import { getAccessControlTemplateLanguage, getDocLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { ACCOUNT_SETTING_TAB } from '../constants'
import { RESOURCE_TYPES } from './access-levels'
import { DuplicateRoleDialog } from './duplicate-role-dialog'
import { EditorSheet } from './editor-sheet'
import { PermissionSetEditor } from './permission-set-editor'
import { PermissionSetList, PermissionSetListSkeleton } from './permission-set-list'
import { PermissionSetViewer } from './permission-set-viewer'
import { memberListOptions, permissionSetListOptions, roleListOptions } from './queries'
import { RoleEditor } from './role-editor'
import { RoleList } from './role-list'
import { RoleTableSkeleton } from './role-table-skeleton'
import { RoleViewer } from './role-viewer'
import { SettingsBoundary } from './settings-boundary'
import { ViewerSheet } from './viewer-sheet'

type RolesAndPermissionsTab = Extract<AccountSettingTab, 'permission-set' | 'roles-and-permissions'>

export function RolesAndPermissionsPage({
  tab,
  onTabChange,
}: {
  tab: RolesAndPermissionsTab
  onTabChange: (tab: RolesAndPermissionsTab) => void
}) {
  const { t } = useTranslation(['navigation', 'permission'])
  const language = getAccessControlTemplateLanguage(useLocale())
  // Start together what the lists and the editors read one after another.
  usePrefetchQuery(roleListOptions(language))
  usePrefetchQuery(permissionSetListOptions('app', language))
  usePrefetchQuery(permissionSetListOptions('dataset', language))
  usePrefetchQuery(permissionSetListOptions('agent', language))
  usePrefetchQuery(memberListOptions(language))
  usePrefetchQuery(
    consoleQuery.workspaces.current.rbac.rolePermissions.catalog.get.queryOptions({ input: {} }),
  )

  return (
    <Tabs value={tab} onValueChange={(nextTab: RolesAndPermissionsTab) => onTabChange(nextTab)}>
      <TabsList className="border-b border-divider-subtle">
        <TabsTab value={ACCOUNT_SETTING_TAB.ROLES_AND_PERMISSIONS}>
          {t(($) => $['role.tab'], { ns: 'permission' })}
        </TabsTab>
        <TabsTab value={ACCOUNT_SETTING_TAB.PERMISSION_SET}>
          {t(($) => $['settings.permissionSet'], { ns: 'navigation' })}
        </TabsTab>
        <TabsIndicator />
      </TabsList>
      <TabsPanel value={ACCOUNT_SETTING_TAB.ROLES_AND_PERMISSIONS} className="pt-5">
        <RolesPanel />
      </TabsPanel>
      <TabsPanel value={ACCOUNT_SETTING_TAB.PERMISSION_SET} className="pt-5">
        <PermissionSetsPanel />
      </TabsPanel>
    </Tabs>
  )
}

function RolesPanel() {
  const { t } = useTranslation(['permission'])
  const locale = useLocale()
  const [editorHandle] = useState(() => createSheetHandle<RoleEditorTarget>())
  const [viewerHandle] = useState(() => createSheetHandle<RbacRole>())
  const [duplicateHandle] = useState(() => createAlertDialogHandle<RbacRole>())
  const { data: members } = useQuery(memberListOptions(getAccessControlTemplateLanguage(locale)))
  const duplication = useMutation(
    consoleQuery.workspaces.current.rbac.roles.byRoleId.copy.post.mutationOptions(),
  )
  const duplicateRole = (role: RbacRole) => {
    if (duplication.isPending && duplication.variables.params.role_id === role.id) return
    const hasNoMembers =
      members && !members.accounts.some(({ roles }) => roles?.some(({ id }) => id === role.id))
    if (hasNoMembers)
      duplication.mutate({ params: { role_id: role.id }, body: { copy_member: false } })
    else duplicateHandle.openWithPayload(role)
  }
  const addRoleRef = useRef<HTMLButtonElement>(null)

  return (
    <>
      <div className="mb-2 flex items-start justify-between gap-4">
        <p className="min-w-0 py-1.5 system-sm-regular text-text-tertiary">
          {t(($) => $['role.workspaceRoles.description'])}{' '}
          <TextLink
            href={getEnterpriseDocUrl(
              '/use/workspace/permission-reference',
              getDocLanguage(locale),
            )}
            target="_blank"
          >
            {t(($) => $['permissionSet.learnMore'])}
          </TextLink>
        </p>
        <Button
          ref={addRoleRef}
          variant="primary"
          className="shrink-0"
          onClick={() => editorHandle.openWithPayload({})}
        >
          <span aria-hidden className="i-ri-add-line size-4" />
          {t(($) => $['role.addRole'])}
        </Button>
      </div>
      <SettingsBoundary fallback={<RoleTableSkeleton />}>
        <RoleList
          editorHandle={editorHandle}
          viewerHandle={viewerHandle}
          addRoleRef={addRoleRef}
          onDuplicate={duplicateRole}
        />
      </SettingsBoundary>
      <ViewerSheet handle={viewerHandle}>
        {(role) => (
          <RoleViewer
            key={role.id}
            role={role}
            isDuplicating={duplication.isPending}
            onDuplicate={() => duplicateRole(role)}
          />
        )}
      </ViewerSheet>
      <DuplicateRoleDialog handle={duplicateHandle} />
      <EditorSheet
        handle={editorHandle}
        onOpenChange={(open) => {
          if (open) viewerHandle.close()
        }}
      >
        {(target, refs) => (
          <RoleEditor {...target} {...refs} onSaved={() => editorHandle.close()} />
        )}
      </EditorSheet>
    </>
  )
}

function PermissionSetsPanel() {
  const { t } = useTranslation(['permission'])
  const [resourceType, setResourceType] = useState<RbacResourceType>('app')
  const language = getAccessControlTemplateLanguage(useLocale())
  const [editorHandle] = useState(() => createSheetHandle<PermissionSetEditorTarget>())
  const [viewerHandle] = useState(() => createSheetHandle<PermissionSetViewerTarget>())
  const duplication = useMutation(
    consoleQuery.workspaces.current.rbac.accessPolicies.byPolicyId.copy.post.mutationOptions(),
  )
  const duplicateSet = (policy: AccessPolicy) => {
    if (duplication.isPending && duplication.variables.params.policy_id === policy.id) return
    duplication.mutate({ params: { policy_id: policy.id }, query: { language } })
  }
  const addSetRef = useRef<HTMLButtonElement>(null)

  return (
    <>
      <div className="mb-4 flex items-start justify-between gap-4">
        <p className="min-w-0 py-1.5 system-sm-regular text-text-tertiary">
          {t(($) => $['permissionSet.description'])}
        </p>
        <Button
          ref={addSetRef}
          variant="primary"
          className="shrink-0"
          onClick={() => editorHandle.openWithPayload({ resourceType })}
        >
          <span aria-hidden className="i-ri-add-line size-4" />
          {t(($) => $['accessRule.newPermissionSet'])}
        </Button>
      </div>
      <div className="mb-1">
        <SegmentedControl<RbacResourceType>
          aria-label={t(($) => $['permissionSet.resourceType'])}
          value={resourceType}
          onValueChange={(nextType) => {
            viewerHandle.close()
            setResourceType(nextType)
          }}
        >
          {RESOURCE_TYPES.map((type) => (
            <SegmentedControlItem<RbacResourceType> key={type} value={type}>
              {t(($) => $[`group.${type}`])}
            </SegmentedControlItem>
          ))}
        </SegmentedControl>
      </div>
      <SettingsBoundary key={resourceType} fallback={<PermissionSetListSkeleton />}>
        <PermissionSetList
          resourceType={resourceType}
          editorHandle={editorHandle}
          viewerHandle={viewerHandle}
          addSetRef={addSetRef}
          onDuplicate={duplicateSet}
        />
      </SettingsBoundary>
      <ViewerSheet handle={viewerHandle}>
        {(target) => (
          <PermissionSetViewer
            key={target.policy.id}
            {...target}
            isDuplicating={duplication.isPending}
            onDuplicate={() => duplicateSet(target.policy)}
          />
        )}
      </ViewerSheet>
      <EditorSheet
        handle={editorHandle}
        onOpenChange={(open) => {
          if (open) viewerHandle.close()
        }}
      >
        {(target, refs) => (
          <PermissionSetEditor {...target} {...refs} onSaved={() => editorHandle.close()} />
        )}
      </EditorSheet>
    </>
  )
}
