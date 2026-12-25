import type { PermissionKey } from '@/models/access-control'

export const AppACLPermission = {
  AccessPointManage: 'app.acl.access_point_manage',
  AccessPointView: 'app.acl.access_point_view',
  Preview: 'app.acl.preview',
  ViewLayout: 'app.acl.view_layout',
  TestAndRun: 'app.acl.test_and_run',
  Edit: 'app.acl.edit',
  ImportExportDSL: 'app.acl.import_export_dsl',
  Delete: 'app.acl.delete',
  ReleaseAndVersion: 'app.acl.release_and_version',
  Deploy: 'app.acl.deploy',
  Monitor: 'app.acl.monitor',
  TracingConfig: 'app.acl.tracing_config',
  LogAndAnnotation: 'app.acl.log_and_annotation',
  AccessConfig: 'app.acl.access_config',
} as const

export const DatasetACLPermission = {
  Preview: 'dataset.acl.preview',
  Readonly: 'dataset.acl.readonly',
  Edit: 'dataset.acl.edit',
  ImportExportDSL: 'dataset.acl.import_export_dsl',
  PipelineTest: 'dataset.acl.pipeline_test',
  DocumentDownload: 'dataset.acl.document_download',
  RetrievalRecall: 'dataset.acl.retrieval_recall',
  Use: 'dataset.acl.use',
  DeleteFile: 'dataset.acl.delete_file',
  PipelineRelease: 'dataset.acl.pipeline_release',
  Delete: 'dataset.acl.delete',
  AccessConfig: 'dataset.acl.access_config',
} as const

export type PermissionContext = {
  currentUserId: string | null | undefined
  workspacePermissionKeys: readonly PermissionKey[] | null | undefined
  appDeployEnabled: boolean
  resourceAccessConfigAvailable: boolean
}

export type PermissionResource = {
  permission_keys?: readonly PermissionKey[] | null
  maintainer?: string | null
}

type AppACLCapabilities = {
  canManageAccessPoint: boolean
  canViewAccessPoint: boolean
  canViewLayout: boolean
  canTestAndRun: boolean
  canEdit: boolean
  canAccessLayout: boolean
  canPreviewApp: boolean
  canImportExportDSL: boolean
  canDelete: boolean
  canReleaseAndVersion: boolean
  canDeploy: boolean
  canMonitor: boolean
  canConfigureTracing: boolean
  canAccessLogAndAnnotation: boolean
  canAccessConfig: boolean
}

type DatasetACLCapabilities = {
  canReadonly: boolean
  canEdit: boolean
  canImportExportDSL: boolean
  canPipelineTest: boolean
  canDocumentDownload: boolean
  canRetrievalRecall: boolean
  canUse: boolean
  canDeleteFile: boolean
  canPipelineRelease: boolean
  canDelete: boolean
  canAccessConfig: boolean
}

export const hasPermission = (
  permissionKeys: readonly PermissionKey[] | null | undefined,
  permissionKeySet: PermissionKey | PermissionKey[],
) => {
  if (!permissionKeys) return false

  if (Array.isArray(permissionKeySet)) {
    return permissionKeySet.some((key) => permissionKeys.includes(key))
  }
  const singlePermissionKey = permissionKeySet
  return permissionKeys.includes(singlePermissionKey)
}

export const hasOnlyAppPreviewPermission = (
  permissionKeys: readonly PermissionKey[] | null | undefined,
) => {
  return permissionKeys?.length === 1 && permissionKeys[0] === AppACLPermission.Preview
}

export const hasOnlyDatasetPreviewPermission = (
  permissionKeys: readonly PermissionKey[] | null | undefined,
) => {
  return permissionKeys?.length === 1 && permissionKeys[0] === DatasetACLPermission.Preview
}

const shouldGrantMaintainerPermissions = (
  resourceMaintainer: string | null | undefined,
  context: PermissionContext,
  createPermissionKey: PermissionKey,
) => {
  if (!context.currentUserId || !resourceMaintainer) return false

  return (
    context.currentUserId === resourceMaintainer &&
    hasPermission(context.workspacePermissionKeys, createPermissionKey)
  )
}

const hasResourcePermission = (
  permissionKeys: readonly PermissionKey[] | null | undefined,
  permissionKey: PermissionKey,
  hasMaintainerPermissions: boolean,
) => hasMaintainerPermissions || hasPermission(permissionKeys, permissionKey)

export const getAppACLCapabilities = (
  resource: PermissionResource | null | undefined,
  context: PermissionContext,
): AppACLCapabilities => {
  const permissionKeys = resource?.permission_keys
  const hasMaintainerPermissions = shouldGrantMaintainerPermissions(
    resource?.maintainer,
    context,
    'app.create_and_management',
  )
  const canViewLayout = hasResourcePermission(
    permissionKeys,
    AppACLPermission.ViewLayout,
    hasMaintainerPermissions,
  )
  const canTestAndRun = hasResourcePermission(
    permissionKeys,
    AppACLPermission.TestAndRun,
    hasMaintainerPermissions,
  )
  const canEdit = hasResourcePermission(
    permissionKeys,
    AppACLPermission.Edit,
    hasMaintainerPermissions,
  )
  return {
    canManageAccessPoint: hasResourcePermission(
      permissionKeys,
      AppACLPermission.AccessPointManage,
      hasMaintainerPermissions,
    ),
    canViewAccessPoint: hasResourcePermission(
      permissionKeys,
      AppACLPermission.AccessPointView,
      hasMaintainerPermissions,
    ),
    canViewLayout,
    canTestAndRun,
    canEdit,
    canAccessLayout: canViewLayout || canTestAndRun || canEdit,
    canPreviewApp: canViewLayout || canTestAndRun,
    canImportExportDSL: hasResourcePermission(
      permissionKeys,
      AppACLPermission.ImportExportDSL,
      hasMaintainerPermissions,
    ),
    canDelete: hasResourcePermission(
      permissionKeys,
      AppACLPermission.Delete,
      hasMaintainerPermissions,
    ),
    canReleaseAndVersion: hasResourcePermission(
      permissionKeys,
      AppACLPermission.ReleaseAndVersion,
      hasMaintainerPermissions,
    ),
    canDeploy: context.appDeployEnabled && hasPermission(permissionKeys, AppACLPermission.Deploy),
    canMonitor: hasResourcePermission(
      permissionKeys,
      AppACLPermission.Monitor,
      hasMaintainerPermissions,
    ),
    canConfigureTracing: hasResourcePermission(
      permissionKeys,
      AppACLPermission.TracingConfig,
      hasMaintainerPermissions,
    ),
    canAccessLogAndAnnotation: hasResourcePermission(
      permissionKeys,
      AppACLPermission.LogAndAnnotation,
      hasMaintainerPermissions,
    ),
    canAccessConfig:
      context.resourceAccessConfigAvailable &&
      hasResourcePermission(
        permissionKeys,
        AppACLPermission.AccessConfig,
        hasMaintainerPermissions,
      ),
  }
}

export const getDatasetACLCapabilities = (
  resource: PermissionResource | null | undefined,
  context: PermissionContext,
): DatasetACLCapabilities => {
  const permissionKeys = resource?.permission_keys
  const hasMaintainerPermissions = shouldGrantMaintainerPermissions(
    resource?.maintainer,
    context,
    'dataset.create_and_management',
  )

  return {
    canReadonly: hasResourcePermission(
      permissionKeys,
      DatasetACLPermission.Readonly,
      hasMaintainerPermissions,
    ),
    canEdit: hasResourcePermission(
      permissionKeys,
      DatasetACLPermission.Edit,
      hasMaintainerPermissions,
    ),
    canImportExportDSL: hasResourcePermission(
      permissionKeys,
      DatasetACLPermission.ImportExportDSL,
      hasMaintainerPermissions,
    ),
    canPipelineTest: hasResourcePermission(
      permissionKeys,
      DatasetACLPermission.PipelineTest,
      hasMaintainerPermissions,
    ),
    canDocumentDownload: hasResourcePermission(
      permissionKeys,
      DatasetACLPermission.DocumentDownload,
      hasMaintainerPermissions,
    ),
    canRetrievalRecall: hasResourcePermission(
      permissionKeys,
      DatasetACLPermission.RetrievalRecall,
      hasMaintainerPermissions,
    ),
    canUse: hasResourcePermission(
      permissionKeys,
      DatasetACLPermission.Use,
      hasMaintainerPermissions,
    ),
    canDeleteFile: hasResourcePermission(
      permissionKeys,
      DatasetACLPermission.DeleteFile,
      hasMaintainerPermissions,
    ),
    canPipelineRelease: hasResourcePermission(
      permissionKeys,
      DatasetACLPermission.PipelineRelease,
      hasMaintainerPermissions,
    ),
    canDelete: hasResourcePermission(
      permissionKeys,
      DatasetACLPermission.Delete,
      hasMaintainerPermissions,
    ),
    canAccessConfig:
      context.resourceAccessConfigAvailable &&
      hasResourcePermission(
        permissionKeys,
        DatasetACLPermission.AccessConfig,
        hasMaintainerPermissions,
      ),
  }
}
