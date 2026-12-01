// TODO(subscription-downgrade-preview): Remove this preview code after the downgrade and upgrade-permission APIs are integrated.
export const subscriptionDowngradePreview: Readonly<{
  enabled: boolean
  canUpgrade?: boolean
  disableFirstApp?: boolean
}> = {
  enabled: true,
  canUpgrade: false,
  disableFirstApp: true,
}
