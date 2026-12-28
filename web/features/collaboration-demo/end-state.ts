export type DemoEndState =
  | { kind: 'loading' }
  | { kind: 'enabled' }
  | { kind: 'upgrade' }
  | { kind: 'upgradeContactAdmin' }
  | { kind: 'unavailable' }

type BillingPermissionState =
  | { status: 'pending' }
  | { status: 'error' }
  | { status: 'ready'; canManageBilling: boolean }

type DemoEndInput = {
  features:
    | { status: 'pending' }
    | { status: 'error' }
    | { status: 'success'; collaborationEnabled: boolean; upgradeAvailable: boolean }
  billingPermission: BillingPermissionState
}

export function getDemoEndState({ features, billingPermission }: DemoEndInput): DemoEndState {
  if (features.status === 'pending') return { kind: 'loading' }
  if (features.status === 'error') return { kind: 'unavailable' }

  if (features.collaborationEnabled) return { kind: 'enabled' }
  if (features.upgradeAvailable) {
    if (billingPermission.status === 'pending') return { kind: 'loading' }
    if (billingPermission.status === 'error') return { kind: 'unavailable' }
    return billingPermission.canManageBilling
      ? { kind: 'upgrade' }
      : { kind: 'upgradeContactAdmin' }
  }

  return { kind: 'unavailable' }
}
