'use client'

import type { DocPathWithoutLang } from '@/types/doc-paths'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import { useDocLink } from '@/context/i18n'

type DocLearnMoreLinkProps = {
  path: DocPathWithoutLang
}

const DocLearnMoreLink = ({ path }: DocLearnMoreLinkProps) => {
  const { t } = useTranslation(['common'])
  const docLink = useDocLink()

  return (
    <TextLink href={docLink(path)} target="_blank">
      {t(($) => $['operation.learnMore'])}
    </TextLink>
  )
}

export default DocLearnMoreLink
