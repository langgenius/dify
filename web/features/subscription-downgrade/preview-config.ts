// TODO(subscription-downgrade-preview): Remove this preview code after the downgrade and upgrade-permission APIs are integrated.
export const subscriptionDowngradePreview: Readonly<{
  enabled: boolean
  canUpgrade?: boolean
  showAppRetentionNotice?: boolean
  showMemberLimitNotice?: boolean
  showExhaustedPaidCredits?: boolean
  hideAnnotationCreation?: boolean
  disableFirstApp?: boolean
  disabledAppId?: string
}> = {
  enabled: true,
  canUpgrade: true,
  showAppRetentionNotice: true,
  showMemberLimitNotice: true,
  showExhaustedPaidCredits: true,
  hideAnnotationCreation: true,
  disableFirstApp: true,
  disabledAppId: 'c3029e0d-af4d-4b37-af7d-b712a179a95b',
}

export function isAppDisabledForDowngradePreview(appId: string) {
  return (
    subscriptionDowngradePreview.enabled && subscriptionDowngradePreview.disabledAppId === appId
  )
}
