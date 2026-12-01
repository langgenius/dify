import { subscriptionDowngradePreview } from './preview-config'

export function canManageDowngradeBilling(isWorkspaceManager: boolean) {
  // TODO(subscription-downgrade-preview): Remove the display-only permission override after API integration.
  return subscriptionDowngradePreview.enabled
    ? (subscriptionDowngradePreview.canUpgrade ?? isWorkspaceManager)
    : isWorkspaceManager
}
