// @vitest-environment node

import { getDemoEndState } from '../end-state'

const enabled = { status: 'success', collaborationEnabled: true, upgradeAvailable: false } as const
const upgradable = {
  status: 'success',
  collaborationEnabled: false,
  upgradeAvailable: true,
} as const
const canManageBilling = { status: 'ready', canManageBilling: true } as const
const cannotManageBilling = { status: 'ready', canManageBilling: false } as const

describe('getDemoEndState', () => {
  it('holds the primary action while entitlements load', () => {
    expect(
      getDemoEndState({ features: { status: 'pending' }, billingPermission: canManageBilling }),
    ).toEqual({
      kind: 'loading',
    })
  })

  it('offers Studio to members of a workspace with collaboration without waiting on billing permissions', () => {
    expect(getDemoEndState({ features: enabled, billingPermission: cannotManageBilling })).toEqual({
      kind: 'enabled',
    })
    expect(
      getDemoEndState({ features: enabled, billingPermission: { status: 'pending' } }),
    ).toEqual({
      kind: 'enabled',
    })
    expect(getDemoEndState({ features: enabled, billingPermission: { status: 'error' } })).toEqual({
      kind: 'enabled',
    })
  })

  it('offers upgrade only to billing managers and handles pending or failed billing permissions', () => {
    expect(getDemoEndState({ features: upgradable, billingPermission: canManageBilling })).toEqual({
      kind: 'upgrade',
    })
    expect(
      getDemoEndState({ features: upgradable, billingPermission: cannotManageBilling }),
    ).toEqual({
      kind: 'upgradeContactAdmin',
    })
    expect(
      getDemoEndState({ features: upgradable, billingPermission: { status: 'pending' } }),
    ).toEqual({
      kind: 'loading',
    })
    expect(
      getDemoEndState({ features: upgradable, billingPermission: { status: 'error' } }),
    ).toEqual({
      kind: 'unavailable',
    })
  })

  it('falls back to the workspace when collaboration is unavailable', () => {
    expect(
      getDemoEndState({ features: { status: 'error' }, billingPermission: canManageBilling }),
    ).toEqual({
      kind: 'unavailable',
    })
    expect(
      getDemoEndState({
        features: { status: 'success', collaborationEnabled: false, upgradeAvailable: false },
        billingPermission: { status: 'pending' },
      }),
    ).toEqual({ kind: 'unavailable' })
  })
})
