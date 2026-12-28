// @vitest-environment node

/**
 * Test suite for permission utility functions
 */
import type { PermissionContext } from './permission'
import {
  AppACLPermission,
  DatasetACLPermission,
  getAppACLCapabilities,
  getDatasetACLCapabilities,
  hasOnlyAppPreviewPermission,
  hasOnlyDatasetPreviewPermission,
  hasPermission,
} from './permission'

const createPermissionContext = (
  overrides: Partial<PermissionContext> = {},
): PermissionContext => ({
  currentUserId: null,
  workspacePermissionKeys: [],
  appDeployEnabled: true,
  resourceAccessConfigAvailable: false,
  ...overrides,
})

describe('permission', () => {
  describe('hasPermissionKey', () => {
    const permissionKey = 'workspace.member.manage'

    it('returns true when the permission key exists', () => {
      expect(hasPermission(['workspace.role.manage', permissionKey], permissionKey)).toBe(true)
    })

    it('returns false when the permission key does not exist', () => {
      expect(hasPermission(['workspace.role.manage'], permissionKey)).toBe(false)
    })
  })

  describe('getAppACLCapabilities', () => {
    it('allows test-and-run users to access layout without edit', () => {
      const capabilities = getAppACLCapabilities(
        { permission_keys: [AppACLPermission.TestAndRun] },
        createPermissionContext(),
      )

      expect(capabilities.canTestAndRun).toBe(true)
      expect(capabilities.canAccessLayout).toBe(true)
      expect(capabilities.canEdit).toBe(false)
    })

    it('allows view-layout users to preview the app but not run/debug', () => {
      const capabilities = getAppACLCapabilities(
        { permission_keys: [AppACLPermission.ViewLayout] },
        createPermissionContext(),
      )

      expect(capabilities.canPreviewApp).toBe(true)
      expect(capabilities.canAccessLayout).toBe(true)
      expect(capabilities.canTestAndRun).toBe(false)
    })

    it('keeps deployment permission independent from app publishing and version management', () => {
      const deployCapabilities = getAppACLCapabilities(
        { permission_keys: [AppACLPermission.Deploy] },
        createPermissionContext(),
      )
      const releaseCapabilities = getAppACLCapabilities(
        { permission_keys: [AppACLPermission.ReleaseAndVersion] },
        createPermissionContext(),
      )

      expect(deployCapabilities.canDeploy).toBe(true)
      expect(deployCapabilities.canReleaseAndVersion).toBe(false)
      expect(releaseCapabilities.canDeploy).toBe(false)
    })

    it('keeps Access Point view and management permissions independent', () => {
      const viewCapabilities = getAppACLCapabilities(
        { permission_keys: [AppACLPermission.AccessPointView] },
        createPermissionContext(),
      )
      const manageCapabilities = getAppACLCapabilities(
        { permission_keys: [AppACLPermission.AccessPointManage] },
        createPermissionContext(),
      )

      expect(viewCapabilities.canViewAccessPoint).toBe(true)
      expect(viewCapabilities.canManageAccessPoint).toBe(false)
      expect(manageCapabilities.canViewAccessPoint).toBe(false)
      expect(manageCapabilities.canManageAccessPoint).toBe(true)
    })

    it('keeps monitor, tracing config, and log/annotation permissions independent', () => {
      const monitorCapabilities = getAppACLCapabilities(
        { permission_keys: [AppACLPermission.Monitor] },
        createPermissionContext(),
      )
      const tracingCapabilities = getAppACLCapabilities(
        { permission_keys: [AppACLPermission.TracingConfig] },
        createPermissionContext(),
      )
      const logAndAnnotationCapabilities = getAppACLCapabilities(
        { permission_keys: [AppACLPermission.LogAndAnnotation] },
        createPermissionContext(),
      )

      expect(monitorCapabilities.canMonitor).toBe(true)
      expect(monitorCapabilities.canConfigureTracing).toBe(false)
      expect(monitorCapabilities.canAccessLogAndAnnotation).toBe(false)

      expect(tracingCapabilities.canMonitor).toBe(false)
      expect(tracingCapabilities.canConfigureTracing).toBe(true)
      expect(tracingCapabilities.canAccessLogAndAnnotation).toBe(false)

      expect(logAndAnnotationCapabilities.canMonitor).toBe(false)
      expect(logAndAnnotationCapabilities.canConfigureTracing).toBe(false)
      expect(logAndAnnotationCapabilities.canAccessLogAndAnnotation).toBe(true)
    })
  })

  describe('hasOnlyAppPreviewPermission', () => {
    it('should return true when app ACL contains only preview permission', () => {
      expect(hasOnlyAppPreviewPermission([AppACLPermission.Preview])).toBe(true)
    })

    it('should return false when app ACL contains preview permission and another permission', () => {
      expect(
        hasOnlyAppPreviewPermission([AppACLPermission.Preview, AppACLPermission.ViewLayout]),
      ).toBe(false)
    })
  })

  describe('hasOnlyDatasetPreviewPermission', () => {
    it('should return true when dataset ACL contains only preview permission', () => {
      expect(hasOnlyDatasetPreviewPermission([DatasetACLPermission.Preview])).toBe(true)
    })

    it('should return false when dataset ACL contains preview permission and another permission', () => {
      expect(
        hasOnlyDatasetPreviewPermission([
          DatasetACLPermission.Preview,
          DatasetACLPermission.Readonly,
        ]),
      ).toBe(false)
    })
  })

  describe('app maintainer capabilities', () => {
    it('grants all app ACL capabilities without injecting app ACL permission keys', () => {
      const permissionKeys: string[] = []
      const capabilities = getAppACLCapabilities(
        { permission_keys: permissionKeys, maintainer: 'user-1' },
        createPermissionContext({
          currentUserId: 'user-1',
          workspacePermissionKeys: ['app.create_and_management'],
          resourceAccessConfigAvailable: true,
        }),
      )

      expect(capabilities.canViewLayout).toBe(true)
      expect(capabilities.canViewAccessPoint).toBe(true)
      expect(capabilities.canManageAccessPoint).toBe(true)
      expect(capabilities.canTestAndRun).toBe(true)
      expect(capabilities.canEdit).toBe(true)
      expect(capabilities.canImportExportDSL).toBe(true)
      expect(capabilities.canDelete).toBe(true)
      expect(capabilities.canReleaseAndVersion).toBe(true)
      expect(capabilities.canDeploy).toBe(false)
      expect(capabilities.canMonitor).toBe(true)
      expect(capabilities.canConfigureTracing).toBe(true)
      expect(capabilities.canAccessLogAndAnnotation).toBe(true)
      expect(capabilities.canAccessConfig).toBe(true)
      expect(permissionKeys).toEqual([])
    })

    it('keeps app ACL capabilities unchanged when the maintainer lacks app.create_and_management permission', () => {
      const capabilities = getAppACLCapabilities(
        { permission_keys: [AppACLPermission.ViewLayout], maintainer: 'user-1' },
        createPermissionContext({
          currentUserId: 'user-1',
          workspacePermissionKeys: [],
        }),
      )

      expect(capabilities.canViewLayout).toBe(true)
      expect(capabilities.canEdit).toBe(false)
      expect(capabilities.canDelete).toBe(false)
    })

    it('does not grant app access config when resource access config is unavailable', () => {
      const capabilities = getAppACLCapabilities(
        { permission_keys: [AppACLPermission.AccessConfig] },
        createPermissionContext({
          resourceAccessConfigAvailable: false,
        }),
      )

      expect(capabilities.canAccessConfig).toBe(false)
    })
  })

  describe('dataset maintainer capabilities', () => {
    it('grants all dataset ACL capabilities without injecting dataset ACL permission keys', () => {
      const permissionKeys: string[] = []
      const capabilities = getDatasetACLCapabilities(
        { permission_keys: permissionKeys, maintainer: 'user-1' },
        createPermissionContext({
          currentUserId: 'user-1',
          workspacePermissionKeys: ['dataset.create_and_management'],
          resourceAccessConfigAvailable: true,
        }),
      )

      expect(capabilities.canReadonly).toBe(true)
      expect(capabilities.canEdit).toBe(true)
      expect(capabilities.canImportExportDSL).toBe(true)
      expect(capabilities.canPipelineTest).toBe(true)
      expect(capabilities.canDocumentDownload).toBe(true)
      expect(capabilities.canRetrievalRecall).toBe(true)
      expect(capabilities.canUse).toBe(true)
      expect(capabilities.canDeleteFile).toBe(true)
      expect(capabilities.canPipelineRelease).toBe(true)
      expect(capabilities.canDelete).toBe(true)
      expect(capabilities.canAccessConfig).toBe(true)
      expect(permissionKeys).toEqual([])
    })

    it('keeps dataset ACL capabilities unchanged when the current user is not the maintainer', () => {
      const capabilities = getDatasetACLCapabilities(
        { permission_keys: [DatasetACLPermission.Readonly], maintainer: 'user-2' },
        createPermissionContext({
          currentUserId: 'user-1',
          workspacePermissionKeys: ['dataset.create_and_management'],
        }),
      )

      expect(capabilities.canReadonly).toBe(true)
      expect(capabilities.canEdit).toBe(false)
      expect(capabilities.canDelete).toBe(false)
    })

    it('does not grant dataset access config when resource access config is unavailable', () => {
      const capabilities = getDatasetACLCapabilities(
        { permission_keys: [DatasetACLPermission.AccessConfig] },
        createPermissionContext({
          resourceAccessConfigAvailable: false,
        }),
      )

      expect(capabilities.canAccessConfig).toBe(false)
    })
  })
})
