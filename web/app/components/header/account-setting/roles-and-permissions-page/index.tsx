import type { AccessPolicy, RbacRole } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ReactNode } from 'react'
import type { AccountSettingTab } from '../constants'
import type { PermissionSetEditorTarget } from './permission-set-editor'
import type { PermissionSetViewerTarget } from './permission-set-viewer'
import type { RoleEditorTarget } from './role-editor'
import { createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@langgenius/dify-ui/menu'
import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import { createSheetHandle } from '@langgenius/dify-ui/sheet'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import {
  useMutation,
  usePrefetchQuery,
  useQueries,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import { useId, useRef, useState } from 'react'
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
import { GroupIcon } from './group-icon'
import { PermissionSetEditor } from './permission-set-editor'
import { PermissionSetList, PermissionSetListSkeleton } from './permission-set-list'
import { PermissionSetViewer } from './permission-set-viewer'
import {
  getRoleMembers,
  memberListOptions,
  permissionSetCatalogOptions,
  permissionSetListOptions,
  roleCatalogOptions,
  roleListOptions,
} from './queries'
import { RoleEditor } from './role-editor'
import { RoleList } from './role-list'
import { RoleTableSkeleton } from './role-table-skeleton'
import { RoleViewer } from './role-viewer'
import { LoadError, SettingsBoundary } from './settings-boundary'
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
  usePrefetchQuery(roleCatalogOptions())

  return (
    <Tabs
      value={tab}
      onValueChange={(nextTab: RolesAndPermissionsTab) => onTabChange(nextTab)}
      className="flex min-h-0 flex-1 flex-col pt-6"
    >
      <TabsList className="mx-4 shrink-0 border-b border-divider-subtle sm:mx-8">
        <TabsTab value={ACCOUNT_SETTING_TAB.ROLES_AND_PERMISSIONS}>
          {t(($) => $['role.tab'], { ns: 'permission' })}
        </TabsTab>
        <TabsTab value={ACCOUNT_SETTING_TAB.PERMISSION_SET}>
          {t(($) => $['settings.permissionSet'], { ns: 'navigation' })}
        </TabsTab>
        <TabsIndicator />
      </TabsList>
      <ScrollPanel value={ACCOUNT_SETTING_TAB.ROLES_AND_PERMISSIONS}>
        <RolesPanel />
      </ScrollPanel>
      <ScrollPanel value={ACCOUNT_SETTING_TAB.PERMISSION_SET}>
        <PermissionSetsPanel />
      </ScrollPanel>
    </Tabs>
  )
}

/** Scrolls on its own, so the tabs stay in reach and each panel starts at its top. */
function ScrollPanel({ value, children }: { value: RolesAndPermissionsTab; children: ReactNode }) {
  return (
    <TabsPanel
      value={value}
      // The viewport takes focus while it can scroll.
      tabIndex={-1}
      render={<ScrollArea />}
      className="min-h-0 flex-1"
    >
      <ScrollAreaViewport style={{ overflowX: 'hidden' }} className="overscroll-contain">
        <ScrollAreaContent style={{ minWidth: 0 }} className="px-4 pt-5 pb-4 sm:px-8">
          {children}
        </ScrollAreaContent>
      </ScrollAreaViewport>
      <ScrollAreaScrollbar>
        <ScrollAreaThumb />
      </ScrollAreaScrollbar>
    </TabsPanel>
  )
}

function RolesPanel() {
  const { t } = useTranslation(['permission'])
  const locale = useLocale()
  const [editorHandle] = useState(() => createSheetHandle<RoleEditorTarget>())
  const [viewerHandle] = useState(() => createSheetHandle<RbacRole>())
  const [duplicateHandle] = useState(() => createAlertDialogHandle<RbacRole>())
  const { data: members } = useQuery(memberListOptions(getAccessControlTemplateLanguage(locale)))
  const client = useQueryClient()
  const copy = consoleQuery.workspaces.current.rbac.roles.byRoleId.copy.post
  const duplication = useMutation(copy.mutationOptions())
  const duplicateRole = (role: RbacRole) => {
    const isDuplicating = client.isMutating({
      mutationKey: copy.mutationKey(),
      predicate: ({ state }) =>
        (state.variables as typeof duplication.variables)?.params.role_id === role.id,
    })
    if (isDuplicating) return
    const hasNoMembers = members && getRoleMembers(members, role.id).length === 0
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
            isDuplicating={
              duplication.isPending && duplication.variables.params.role_id === role.id
            }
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
  const language = getAccessControlTemplateLanguage(useLocale())
  const [editorHandle] = useState(() => createSheetHandle<PermissionSetEditorTarget>())
  const [viewerHandle] = useState(() => createSheetHandle<PermissionSetViewerTarget>())
  const client = useQueryClient()
  const copy = consoleQuery.workspaces.current.rbac.accessPolicies.byPolicyId.copy.post
  const duplication = useMutation(copy.mutationOptions())
  const duplicateSet = (policy: AccessPolicy) => {
    const isDuplicating = client.isMutating({
      mutationKey: copy.mutationKey(),
      predicate: ({ state }) =>
        (state.variables as typeof duplication.variables)?.params.policy_id === policy.id,
    })
    if (isDuplicating) return
    duplication.mutate({ params: { policy_id: policy.id }, query: { language } })
  }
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
      <div className="flex items-start justify-between gap-4">
        <p className="min-w-0 py-1.5 system-sm-regular text-text-tertiary">
          {t(($) => $['permissionSet.description'])}
        </p>
        <Menu>
          <MenuTrigger render={<Button ref={addSetRef} variant="primary" className="shrink-0" />}>
            <span aria-hidden className="i-ri-add-line size-4" />
            {t(($) => $['accessRule.newPermissionSet'])}
          </MenuTrigger>
          <MenuContent align="end" className="min-w-(--anchor-width)">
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
                addSetRef={addSetRef}
                onDuplicate={duplicateSet}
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
            key={target.policy.id}
            {...target}
            isDuplicating={
              duplication.isPending && duplication.variables.params.policy_id === target.policy.id
            }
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
