import { useTranslation } from 'react-i18next'

export function useSourceLabels() {
  const { t } = useTranslation(['appLog', 'plugin'])
  return {
    webhook: t(($) => $['triggerBy.webhook'], { ns: 'appLog' }),
    schedule: t(($) => $['triggerBy.schedule'], { ns: 'appLog' }),
    plugin: t(($) => $['marketplace.creatorProfile.type.plugin'], { ns: 'plugin' }),
  }
}
