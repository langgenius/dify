// @vitest-environment node

/**
 * Test suite for app redirection utility functions
 * Tests navigation path generation based on user permissions and app modes
 */

import type { PermissionContext } from './permission'
import { getRedirectionPath } from './app-redirection'
import { AppACLPermission } from './permission'

const createPermissionContext = (
  overrides: Partial<PermissionContext> = {},
): PermissionContext => ({
  currentUserId: null,
  workspacePermissionKeys: [],
  appDeployEnabled: false,
  resourceAccessConfigAvailable: false,
  ...overrides,
})

describe('app-redirection', () => {
  /**
   * Tests getRedirectionPath which determines the correct path based on:
   * - App ACL layout access permissions
   * - App ACL monitor, deploy, and access config permissions
   * - App mode (workflow, advanced-chat, chat, completion, agent-chat)
   */
  describe('getRedirectionPath', () => {
    it('returns access point path when it is the only accessible app page', () => {
      const app = {
        id: 'app-123',
        mode: 'chat' as const,
        permission_keys: [AppACLPermission.AccessPointView],
      }
      const result = getRedirectionPath(app, createPermissionContext())
      expect(result).toBe('/app/app-123/access-point')
    })

    it('returns the app list when no app page is accessible', () => {
      const app = { id: 'app-123', mode: 'chat' as const, permission_keys: [] }

      expect(getRedirectionPath(app, createPermissionContext())).toBe('/apps')
    })

    it('does not redirect Access Point managers to a page they cannot view', () => {
      const app = {
        id: 'app-123',
        mode: 'chat' as const,
        permission_keys: [AppACLPermission.AccessPointManage],
      }

      expect(getRedirectionPath(app, createPermissionContext())).toBe('/apps')
    })

    it('returns workflow path for workflow mode when app ACL can access layout', () => {
      const app = {
        id: 'app-123',
        mode: 'workflow' as const,
        permission_keys: [AppACLPermission.ViewLayout],
      }
      const result = getRedirectionPath(app, createPermissionContext())
      expect(result).toBe('/app/app-123/workflow')
    })

    it('returns workflow path for advanced-chat mode when app ACL can access layout', () => {
      const app = {
        id: 'app-123',
        mode: 'advanced-chat' as const,
        permission_keys: [AppACLPermission.TestAndRun],
      }
      const result = getRedirectionPath(app, createPermissionContext())
      expect(result).toBe('/app/app-123/workflow')
    })

    it('returns configuration path for chat mode when app ACL can access layout', () => {
      const app = {
        id: 'app-123',
        mode: 'chat' as const,
        permission_keys: [AppACLPermission.Edit],
      }
      const result = getRedirectionPath(app, createPermissionContext())
      expect(result).toBe('/app/app-123/configuration')
    })

    it('returns configuration path for completion mode when app ACL can access layout', () => {
      const app = {
        id: 'app-123',
        mode: 'completion' as const,
        permission_keys: [AppACLPermission.ViewLayout],
      }
      const result = getRedirectionPath(app, createPermissionContext())
      expect(result).toBe('/app/app-123/configuration')
    })

    it('returns configuration path for agent-chat mode when app ACL can access layout', () => {
      const app = {
        id: 'app-456',
        mode: 'agent-chat' as const,
        permission_keys: [AppACLPermission.ViewLayout],
      }
      const result = getRedirectionPath(app, createPermissionContext())
      expect(result).toBe('/app/app-456/configuration')
    })

    it('returns the Agent configure path when the backing Agent ID is available', () => {
      const app = {
        id: 'app-1',
        mode: 'agent' as const,
        permission_keys: [AppACLPermission.ViewLayout],
        bound_agent_id: 'agent-1',
      }

      expect(getRedirectionPath(app, createPermissionContext())).toBe('/agents/agent-1/configure')
    })

    it('falls back to the Agent roster when the backing Agent ID is unavailable', () => {
      const app = {
        id: 'app-1',
        mode: 'agent' as const,
        permission_keys: [AppACLPermission.ViewLayout],
      }

      expect(getRedirectionPath(app, createPermissionContext())).toBe('/agents')
    })

    it('returns layout path when the app maintainer has app.create_and_management permission without app ACL keys', () => {
      const app = {
        id: 'app-123',
        mode: 'chat' as const,
        permission_keys: [],
        maintainer: 'user-1',
      }

      expect(
        getRedirectionPath(
          app,
          createPermissionContext({
            currentUserId: 'user-1',
            workspacePermissionKeys: ['app.create_and_management'],
          }),
        ),
      ).toBe('/app/app-123/configuration')
    })

    it('returns access config path when app ACL can only configure access', () => {
      const app = {
        id: 'app-123',
        mode: 'chat' as const,
        permission_keys: [AppACLPermission.AccessConfig],
      }

      expect(
        getRedirectionPath(app, createPermissionContext({ resourceAccessConfigAvailable: true })),
      ).toBe('/app/app-123/access-config')
    })

    it('returns access point path when resource access config is unavailable and Access Point remains accessible', () => {
      const app = {
        id: 'app-123',
        mode: 'chat' as const,
        permission_keys: [AppACLPermission.AccessConfig, AppACLPermission.AccessPointView],
      }

      expect(
        getRedirectionPath(app, createPermissionContext({ resourceAccessConfigAvailable: false })),
      ).toBe('/app/app-123/access-point')
    })

    it('returns overview path when app ACL can only monitor the app', () => {
      const app = {
        id: 'app-123',
        mode: 'chat' as const,
        permission_keys: [AppACLPermission.Monitor],
      }

      expect(getRedirectionPath(app, createPermissionContext())).toBe('/app/app-123/overview')
    })

    it('returns logs path when app ACL can only access logs and annotations', () => {
      const app = {
        id: 'app-123',
        mode: 'chat' as const,
        permission_keys: [AppACLPermission.LogAndAnnotation],
      }

      expect(getRedirectionPath(app, createPermissionContext())).toBe('/app/app-123/logs')
    })

    it.each(['workflow', 'advanced-chat'] as const)(
      'requires deployment support for a deploy-only %s app',
      (mode) => {
        const app = {
          id: 'app-123',
          mode,
          permission_keys: [AppACLPermission.Deploy],
        }

        expect(getRedirectionPath(app, createPermissionContext())).toBe('/apps')
        expect(getRedirectionPath(app, createPermissionContext({ appDeployEnabled: true }))).toBe(
          '/app/app-123/deploy',
        )
      },
    )
  })
})
