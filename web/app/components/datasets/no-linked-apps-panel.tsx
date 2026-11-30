import { RiApps2AddLine, RiBookOpenLine } from '@remixicon/react'
import * as React from 'react'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import { useDocLink } from '@/context/i18n'

const NoLinkedAppsPanel = () => {
  const { t } = useTranslation(['common'])
  const docLink = useDocLink()

  return (
    <div className="w-60 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur p-4">
      <div className="inline-flex rounded-lg border-[0.5px] border-components-panel-border-subtle bg-background-default-subtle p-2">
        <RiApps2AddLine className="size-4 text-text-tertiary" />
      </div>
      <div className="my-2 text-xs text-text-tertiary">
        {t(($) => $['datasetMenus.emptyTip'], { ns: 'common' })}
      </div>
      <TextLink
        className="mt-2 inline-flex items-center text-xs"
        href={docLink('/use-dify/knowledge/integrate-knowledge-within-application')}
        target="_blank"
      >
        <RiBookOpenLine className="me-1 size-4 text-text-accent" />
        {t(($) => $['datasetMenus.viewDoc'], { ns: 'common' })}
      </TextLink>
    </div>
  )
}

export default React.memo(NoLinkedAppsPanel)
