import type { PermissionCatalogGroup } from '@dify/contracts/api/console/workspaces/types.gen'
import {
  filterVisibleCatalogGroups,
  isWorkspacePermissionVisible,
} from './workspace-permission-visibility'

const mockConfig = vi.hoisted(() => ({ ENABLE_HITL_IM: true }))

// boundary: toggle build-time ENABLE_HITL_IM flag to exercise contacts and IM channel gates.
vi.mock('@/config', () => ({
  get ENABLE_HITL_IM() {
    return mockConfig.ENABLE_HITL_IM
  },
}))

const cloudSystemFeatures = {
  deployment_edition: 'CLOUD' as const,
  enable_app_deploy: false,
  rbac_enabled: true,
}

const baseFeatures = {
  enable_knowledge_fs: false,
  enable_skill: true,
  im_centrally_managed: false,
}

beforeEach(() => {
  mockConfig.ENABLE_HITL_IM = true
})

describe('isWorkspacePermissionVisible', () => {
  it('hides IP policy permissions only on Enterprise', () => {
    const enterpriseSystemFeatures = {
      ...cloudSystemFeatures,
      deployment_edition: 'ENTERPRISE' as const,
    }
    expect(
      isWorkspacePermissionVisible('ip_policy.view', enterpriseSystemFeatures, baseFeatures),
    ).toBe(false)
    expect(
      isWorkspacePermissionVisible('ip_policy.manage', enterpriseSystemFeatures, baseFeatures),
    ).toBe(false)
    expect(isWorkspacePermissionVisible('ip_policy.view', cloudSystemFeatures, baseFeatures)).toBe(
      true,
    )
  })

  it('gates app.acl.deploy on enable_app_deploy', () => {
    expect(isWorkspacePermissionVisible('app.acl.deploy', cloudSystemFeatures, baseFeatures)).toBe(
      false,
    )
    expect(
      isWorkspacePermissionVisible(
        'app.acl.deploy',
        { ...cloudSystemFeatures, enable_app_deploy: true },
        baseFeatures,
      ),
    ).toBe(true)
  })

  it('gates skill permissions on enable_skill', () => {
    const disabled = { ...baseFeatures, enable_skill: false }
    expect(isWorkspacePermissionVisible('skill.view', cloudSystemFeatures, disabled)).toBe(false)
    expect(isWorkspacePermissionVisible('skill.edit', cloudSystemFeatures, disabled)).toBe(false)
    expect(isWorkspacePermissionVisible('skill.publish', cloudSystemFeatures, disabled)).toBe(false)
    expect(isWorkspacePermissionVisible('skill.delete', cloudSystemFeatures, disabled)).toBe(false)
    expect(isWorkspacePermissionVisible('skill.view', cloudSystemFeatures, baseFeatures)).toBe(true)
  })

  it('gates contact permissions on HITL IM and channel.manage on HITL IM plus central IM management', () => {
    mockConfig.ENABLE_HITL_IM = false
    expect(isWorkspacePermissionVisible('contact.view', cloudSystemFeatures, baseFeatures)).toBe(
      false,
    )
    expect(isWorkspacePermissionVisible('contact.manage', cloudSystemFeatures, baseFeatures)).toBe(
      false,
    )
    expect(isWorkspacePermissionVisible('channel.manage', cloudSystemFeatures, baseFeatures)).toBe(
      false,
    )

    mockConfig.ENABLE_HITL_IM = true
    const centrallyManaged = { ...baseFeatures, im_centrally_managed: true }
    expect(
      isWorkspacePermissionVisible('contact.view', cloudSystemFeatures, centrallyManaged),
    ).toBe(true)
    expect(
      isWorkspacePermissionVisible('contact.manage', cloudSystemFeatures, centrallyManaged),
    ).toBe(true)
    expect(
      isWorkspacePermissionVisible('channel.manage', cloudSystemFeatures, centrallyManaged),
    ).toBe(false)

    expect(isWorkspacePermissionVisible('channel.manage', cloudSystemFeatures, baseFeatures)).toBe(
      true,
    )
  })

  it('gates resource access-config permissions on resourceAccessConfigAvailable and keeps dataset.acl.access_config when KnowledgeFS is enabled', () => {
    const enterpriseSystemFeatures = {
      ...cloudSystemFeatures,
      deployment_edition: 'ENTERPRISE' as const,
    }
    const nonDatasetAclKeys = [
      'app.access_config',
      'app.acl.access_config',
      'dataset.access_config',
      'agent.acl.access_config',
    ]
    const knowledgeFsEnabled = { ...baseFeatures, enable_knowledge_fs: true }

    for (const key of nonDatasetAclKeys) {
      expect(isWorkspacePermissionVisible(key, cloudSystemFeatures, baseFeatures)).toBe(false)
      expect(isWorkspacePermissionVisible(key, cloudSystemFeatures, knowledgeFsEnabled)).toBe(false)
      expect(isWorkspacePermissionVisible(key, enterpriseSystemFeatures, baseFeatures)).toBe(true)
    }

    expect(
      isWorkspacePermissionVisible('dataset.acl.access_config', cloudSystemFeatures, baseFeatures),
    ).toBe(false)
    expect(
      isWorkspacePermissionVisible(
        'dataset.acl.access_config',
        cloudSystemFeatures,
        knowledgeFsEnabled,
      ),
    ).toBe(true)
    expect(
      isWorkspacePermissionVisible(
        'dataset.acl.access_config',
        enterpriseSystemFeatures,
        baseFeatures,
      ),
    ).toBe(true)
  })

  it('keeps app_library.access visible on Cloud', () => {
    expect(
      isWorkspacePermissionVisible('app_library.access', cloudSystemFeatures, baseFeatures),
    ).toBe(true)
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

    const features = { ...baseFeatures, enable_skill: false }
    const filtered = filterVisibleCatalogGroups(groups, (key) =>
      isWorkspacePermissionVisible(key, cloudSystemFeatures, features),
    )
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
