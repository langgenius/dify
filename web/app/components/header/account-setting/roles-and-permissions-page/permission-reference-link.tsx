import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { TextLink } from '@/app/components/base/text-link'
import { getEnterpriseDocUrl } from '@/context/i18n'
import { getDocLanguage } from '@/i18n/language'

export function PermissionReferenceLink() {
  const { t } = useTranslation(['permission'])
  const locale = useLocale()

  return (
    <TextLink
      href={getEnterpriseDocUrl('/use/workspace/permission-reference', getDocLanguage(locale))}
      target="_blank"
    >
      {t(($) => $['permissionSet.learnMore'])}
    </TextLink>
  )
}
