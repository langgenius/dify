import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import { useDocLink } from '@/context/i18n'

export function PermissionReferenceLink() {
  const { t } = useTranslation(['permission'])
  const docLink = useDocLink()

  return (
    <TextLink href={docLink('/use-dify/workspace/permission-reference')} target="_blank">
      {t(($) => $['permissionSet.learnMore'])}
    </TextLink>
  )
}
