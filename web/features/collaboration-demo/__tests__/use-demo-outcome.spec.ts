import type { MyPermissionsResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { act, waitFor } from '@testing-library/react'
import { renderHookWithConsoleQuery } from '@/test/console/query-data'
import { createWorkspacePermissionsFixture } from '@/test/console/workspace-permissions'
import { createDeferred } from '@/test/deferred'
import { apiError, installFakeApi } from '@/test/fake-api'
import { useDemoOutcome } from '../use-demo-outcome'

const upgradableFeatures = {
  workflow_collaboration_enabled: false,
  workflow_collaboration_upgrade_available: true,
} as const

describe('useDemoOutcome', () => {
  it('uses the legacy workspace manager role when RBAC is disabled', () => {
    const manager = renderHookWithConsoleQuery(() => useDemoOutcome(), {
      currentWorkspace: { role: 'admin' },
      features: upgradableFeatures,
      systemFeatures: { deployment_edition: 'CLOUD', rbac_enabled: false },
      workspacePermissionKeys: null,
    })
    expect(manager.result.current).toEqual({ kind: 'upgrade' })

    const editor = renderHookWithConsoleQuery(() => useDemoOutcome(), {
      currentWorkspace: { role: 'editor' },
      features: upgradableFeatures,
      systemFeatures: { deployment_edition: 'CLOUD', rbac_enabled: false },
      workspacePermissionKeys: null,
    })
    expect(editor.result.current).toEqual({ kind: 'upgradeContactAdmin' })
  })

  it('offers upgrade to members with billing.manage under RBAC regardless of legacy role', () => {
    const { result } = renderHookWithConsoleQuery(() => useDemoOutcome(), {
      currentWorkspace: { role: 'editor' },
      features: upgradableFeatures,
      systemFeatures: { deployment_edition: 'CLOUD', rbac_enabled: true },
      workspacePermissionKeys: ['billing.manage'],
    })

    expect(result.current).toEqual({ kind: 'upgrade' })
  })

  it('shows contact-admin to legacy admins without billing.manage under RBAC', () => {
    const { result } = renderHookWithConsoleQuery(() => useDemoOutcome(), {
      currentWorkspace: { role: 'admin' },
      features: upgradableFeatures,
      systemFeatures: { deployment_edition: 'CLOUD', rbac_enabled: true },
      workspacePermissionKeys: ['billing.view'],
    })

    expect(result.current).toEqual({ kind: 'upgradeContactAdmin' })
  })

  it('stays loading while RBAC permissions are pending instead of showing contact-admin', async () => {
    const pendingPermissions = createDeferred<MyPermissionsResponse>()
    onTestFinished(
      installFakeApi({
        console: {
          workspaces: {
            current: {
              rbac: {
                myPermissions: {
                  get: () => pendingPermissions.promise,
                },
              },
            },
          },
        },
      }),
    )

    const { result } = renderHookWithConsoleQuery(() => useDemoOutcome(), {
      currentWorkspace: { role: 'admin' },
      features: upgradableFeatures,
      systemFeatures: { deployment_edition: 'CLOUD', rbac_enabled: true },
      workspacePermissionKeys: null,
    })

    expect(result.current).toEqual({ kind: 'loading' })

    await act(async () => {
      pendingPermissions.resolve(createWorkspacePermissionsFixture(['billing.manage']))
    })

    await waitFor(() => {
      expect(result.current).toEqual({ kind: 'upgrade' })
    })
  })

  it('falls back to unavailable instead of contact-admin when RBAC permissions fail to load', async () => {
    onTestFinished(
      installFakeApi({
        console: {
          workspaces: {
            current: {
              rbac: {
                myPermissions: {
                  get: () => {
                    throw apiError({ status: 500, message: 'Permission service unavailable' })
                  },
                },
              },
            },
          },
        },
      }),
    )

    const { result } = renderHookWithConsoleQuery(() => useDemoOutcome(), {
      currentWorkspace: { role: 'owner' },
      features: upgradableFeatures,
      systemFeatures: { deployment_edition: 'CLOUD', rbac_enabled: true },
      workspacePermissionKeys: null,
    })

    await waitFor(() => {
      expect(result.current).toEqual({ kind: 'unavailable' })
    })
  })

  it('returns enabled immediately without waiting for RBAC billing permissions when collaboration is enabled', () => {
    const pendingPermissions = createDeferred<MyPermissionsResponse>()
    onTestFinished(
      installFakeApi({
        console: {
          workspaces: {
            current: {
              rbac: {
                myPermissions: {
                  get: () => pendingPermissions.promise,
                },
              },
            },
          },
        },
      }),
    )

    const { result } = renderHookWithConsoleQuery(() => useDemoOutcome(), {
      currentWorkspace: { role: 'normal' },
      features: {
        workflow_collaboration_enabled: true,
        workflow_collaboration_upgrade_available: false,
      },
      systemFeatures: { deployment_edition: 'CLOUD', rbac_enabled: true },
      workspacePermissionKeys: null,
    })

    expect(result.current).toEqual({ kind: 'enabled' })
  })
})
