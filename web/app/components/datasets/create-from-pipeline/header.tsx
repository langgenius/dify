import type { RefObject } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { iconButtonVariants } from '@langgenius/dify-ui/icon-button'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

const Header = ({ backLinkRef }: { backLinkRef: RefObject<HTMLAnchorElement | null> }) => {
  const { t } = useTranslation(['datasetPipeline'])

  return (
    <div className="relative flex px-16 pt-5 pb-2 system-md-semibold text-text-primary">
      <span>{t(($) => $['creation.backToKnowledge'], { ns: 'datasetPipeline' })}</span>
      <Link
        ref={backLinkRef}
        aria-label={t(($) => $['creation.backToKnowledge'], { ns: 'datasetPipeline' })}
        className={cn(
          iconButtonVariants({ variant: 'secondary-accent', size: 'xl' }),
          'absolute inset-s-5 bottom-0 rounded-full',
        )}
        to="/datasets"
        replace
      >
        <span aria-hidden="true" className="i-ri-arrow-left-line size-5" />
      </Link>
    </div>
  )
}

export default memo(Header)
