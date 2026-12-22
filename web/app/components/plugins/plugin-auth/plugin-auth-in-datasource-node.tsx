import type { ReactNode } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'

type PluginAuthInDataSourceNodeProps = {
  children?: ReactNode
  isAuthorized?: boolean
  onJumpToDataSourcePage: () => void
}
const PluginAuthInDataSourceNode = ({
  children,
  isAuthorized,
  onJumpToDataSourcePage,
}: PluginAuthInDataSourceNodeProps) => {
  const { t } = useTranslation(['common'])
  return (
    <>
      {!isAuthorized && (
        <div className="px-4 pb-2">
          <Button className="w-full" variant="primary" onClick={onJumpToDataSourcePage}>
            <span aria-hidden="true" className="i-ri-add-line size-4" />
            {t(($) => $['integrations.connect'], { ns: 'common' })}
          </Button>
        </div>
      )}
      {isAuthorized && children}
    </>
  )
}

export default memo(PluginAuthInDataSourceNode)
