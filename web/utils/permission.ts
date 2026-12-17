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

export type ResourceMaintainerPermissionOptions = {
  currentUserId?: string | null
  resourceMaintainer?: string | null
  workspacePermissionKeys?: readonly PermissionKey[] | null
  isRbacEnabled?: boolean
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
  options: ResourceMaintainerPermissionOptions | undefined,
  createPermissionKey: PermissionKey,
) => {
  if (!options?.currentUserId || !options?.resourceMaintainer) return false

  return (
    options.currentUserId === options.resourceMaintainer &&
    hasPermission(options.workspacePermissionKeys, createPermissionKey)
  )
}

const createResourcePermissionChecker = (
  permissionKeys: readonly PermissionKey[] | null | undefined,
  options: ResourceMaintainerPermissionOptions | undefined,
  createPermissionKey: PermissionKey,
) => {
  const hasMaintainerPermissions = shouldGrantMaintainerPermissions(options, createPermissionKey)
  return (permissionKey: PermissionKey) =>
    hasMaintainerPermissions || hasPermission(permissionKeys, permissionKey)
}

export const getAppACLCapabilities = (
  permissionKeys: readonly PermissionKey[] | null | undefined,
  options?: ResourceMaintainerPermissionOptions,
): AppACLCapabilities => {
  const can = createResourcePermissionChecker(
    permissionKeys,
    options,
    'app.create_and_management',
  )
  const canViewLayout = can(AppACLPermission.ViewLayout)
  const canTestAndRun = can(AppACLPermission.TestAndRun)
  const canEdit = can(AppACLPermission.Edit)
  return {
    canManageAccessPoint: can(AppACLPermission.AccessPointManage),
    canViewAccessPoint: can(AppACLPermission.AccessPointView),
    canViewLayout,
    canTestAndRun,
    canEdit,
    canAccessLayout: canViewLayout || canTestAndRun || canEdit,
    canPreviewApp: canViewLayout || canTestAndRun,
    canImportExportDSL: can(AppACLPermission.ImportExportDSL),
    canDelete: can(AppACLPermission.Delete),
    canReleaseAndVersion: can(AppACLPermission.ReleaseAndVersion),
    canDeploy: hasPermission(permissionKeys, AppACLPermission.Deploy),
    canMonitor: can(AppACLPermission.Monitor),
    canConfigureTracing: can(AppACLPermission.TracingConfig),
    canAccessLogAndAnnotation: can(AppACLPermission.LogAndAnnotation),
    canAccessConfig: Boolean(options?.isRbacEnabled) && can(AppACLPermission.AccessConfig),
  }
}

export const getDatasetACLCapabilities = (
  permissionKeys: readonly PermissionKey[] | null | undefined,
  options?: ResourceMaintainerPermissionOptions,
): DatasetACLCapabilities => {
  const can = createResourcePermissionChecker(
    permissionKeys,
    options,
    'dataset.create_and_management',
  )

  return {
    canReadonly: can(DatasetACLPermission.Readonly),
    canEdit: can(DatasetACLPermission.Edit),
    canImportExportDSL: can(DatasetACLPermission.ImportExportDSL),
    canPipelineTest: can(DatasetACLPermission.PipelineTest),
    canDocumentDownload: can(DatasetACLPermission.DocumentDownload),
    canRetrievalRecall: can(DatasetACLPermission.RetrievalRecall),
    canUse: can(DatasetACLPermission.Use),
    canDeleteFile: can(DatasetACLPermission.DeleteFile),
    canPipelineRelease: can(DatasetACLPermission.PipelineRelease),
    canDelete: can(DatasetACLPermission.Delete),
    canAccessConfig: Boolean(options?.isRbacEnabled) && can(DatasetACLPermission.AccessConfig),
  }
}
