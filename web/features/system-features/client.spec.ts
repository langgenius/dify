// @vitest-environment node

import { datasetPermissionFieldVisible, resourceAccessConfigAvailable } from './client'

describe('system-features resource access selectors', () => {
  describe('resourceAccessConfigAvailable', () => {
    it.each([
      {
        features: { rbac_enabled: false, deployment_edition: 'ENTERPRISE' as const },
        expected: false,
      },
      {
        features: { rbac_enabled: true, deployment_edition: 'ENTERPRISE' as const },
        expected: true,
      },
      {
        features: { rbac_enabled: true, deployment_edition: 'COMMUNITY' as const },
        expected: true,
      },
      { features: { rbac_enabled: false, deployment_edition: 'CLOUD' as const }, expected: false },
      { features: { rbac_enabled: true, deployment_edition: 'CLOUD' as const }, expected: false },
    ])('returns $expected for $features', ({ features, expected }) => {
      expect(resourceAccessConfigAvailable(features)).toBe(expected)
    })
  })

  describe('datasetPermissionFieldVisible', () => {
    it.each([
      { features: { rbac_enabled: false, deployment_edition: 'CLOUD' as const }, expected: true },
      { features: { rbac_enabled: true, deployment_edition: 'CLOUD' as const }, expected: false },
      {
        features: { rbac_enabled: false, deployment_edition: 'ENTERPRISE' as const },
        expected: true,
      },
      {
        features: { rbac_enabled: true, deployment_edition: 'ENTERPRISE' as const },
        expected: true,
      },
    ])('returns $expected for $features', ({ features, expected }) => {
      expect(datasetPermissionFieldVisible(features)).toBe(expected)
    })
  })
})
