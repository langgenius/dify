import type { PermissionCatalogGroup } from '@dify/contracts/api/console/workspaces/types.gen'
import {
  buildWorkspacePermissionVisibility,
  filterVisibleCatalogGroups,
  isWorkspacePermissionVisible,
} from './workspace-permission-visibility'

const baseVisibility = buildWorkspacePermissionVisibility(
  {
    deployment_edition: 'CLOUD',
    enable_app_deploy: false,
    rbac_enabled: true,
  },
  {
    enable_skill: true,
    im_centrally_managed: false,
  },
  true,
)

describe('isWorkspacePermissionVisible', () => {
  it('hides IP policy permissions only on Enterprise', () => {
    expect(
      isWorkspacePermissionVisible('ip_policy.view', {
        ...baseVisibility,
        deploymentEdition: 'ENTERPRISE',
      }),
    ).toBe(false)
    expect(
      isWorkspacePermissionVisible('ip_policy.manage', {
        ...baseVisibility,
        deploymentEdition: 'ENTERPRISE',
      }),
    ).toBe(false)
    expect(isWorkspacePermissionVisible('ip_policy.view', baseVisibility)).toBe(true)
  })

  it('gates app.acl.deploy on enableAppDeploy', () => {
    expect(isWorkspacePermissionVisible('app.acl.deploy', baseVisibility)).toBe(false)
    expect(
      isWorkspacePermissionVisible('app.acl.deploy', { ...baseVisibility, enableAppDeploy: true }),
    ).toBe(true)
  })

  it('gates skill permissions on enableSkill', () => {
    const disabled = { ...baseVisibility, enableSkill: false }
    expect(isWorkspacePermissionVisible('skill.view', disabled)).toBe(false)
    expect(isWorkspacePermissionVisible('skill.edit', disabled)).toBe(false)
    expect(isWorkspacePermissionVisible('skill.publish', disabled)).toBe(false)
    expect(isWorkspacePermissionVisible('skill.delete', disabled)).toBe(false)
    expect(isWorkspacePermissionVisible('skill.view', baseVisibility)).toBe(true)
  })

  it('gates contact permissions on HITL IM and channel.manage on HITL IM plus central IM management', () => {
    const hitlDisabled = { ...baseVisibility, enableHitlIm: false }
    expect(isWorkspacePermissionVisible('contact.view', hitlDisabled)).toBe(false)
    expect(isWorkspacePermissionVisible('contact.manage', hitlDisabled)).toBe(false)
    expect(isWorkspacePermissionVisible('channel.manage', hitlDisabled)).toBe(false)

    const centrallyManaged = { ...baseVisibility, imCentrallyManaged: true }
    expect(isWorkspacePermissionVisible('contact.view', centrallyManaged)).toBe(true)
    expect(isWorkspacePermissionVisible('contact.manage', centrallyManaged)).toBe(true)
    expect(isWorkspacePermissionVisible('channel.manage', centrallyManaged)).toBe(false)

    expect(isWorkspacePermissionVisible('channel.manage', baseVisibility)).toBe(true)
  })

  it('gates resource access-config permissions on resourceAccessConfigAvailable', () => {
    const keys = [
      'app.access_config',
      'app.acl.access_config',
      'dataset.access_config',
      'dataset.acl.access_config',
      'agent.acl.access_config',
    ]
    for (const key of keys) {
      expect(isWorkspacePermissionVisible(key, baseVisibility)).toBe(false)
      expect(
        isWorkspacePermissionVisible(key, {
          ...baseVisibility,
          resourceAccessConfigAvailable: true,
        }),
      ).toBe(true)
    }
  })

  it('keeps app_library.access visible on Cloud', () => {
    expect(isWorkspacePermissionVisible('app_library.access', baseVisibility)).toBe(true)
  })
})

describe('filterVisibleCatalogGroups', () => {
  it('removes hidden permissions from each catalog group without mutating input', () => {
    const groups: PermissionCatalogGroup[] = [
      {
        group_key: 'app',
        group_name: 'Apps',
        permissions: [
          { key: 'app.acl.preview', name: 'Preview', description: '' },
          { key: 'app.acl.deploy', name: 'Deploy', description: '' },
          { key: 'app.acl.access_config', name: 'Access', description: '' },
          { key: 'app_library.access', name: 'Library', description: '' },
        ],
      },
      {
        group_key: 'skill',
        group_name: 'Skill',
        permissions: [{ key: 'skill.view', name: 'View Skill', description: '' }],
      },
    ]

    const filtered = filterVisibleCatalogGroups(groups, { ...baseVisibility, enableSkill: false })
    expect(filtered).toEqual([
      {
        group_key: 'app',
        group_name: 'Apps',
        permissions: [
          { key: 'app.acl.preview', name: 'Preview', description: '' },
          { key: 'app_library.access', name: 'Library', description: '' },
        ],
      },
      {
        group_key: 'skill',
        group_name: 'Skill',
        permissions: [],
      },
    ])
    expect(groups[0]?.permissions).toHaveLength(4)
  })
})
