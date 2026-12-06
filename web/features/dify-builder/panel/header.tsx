import type { RefObject } from 'react'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { PopoverDescription, PopoverTitle } from '@langgenius/dify-ui/popover'
import { useTranslation } from 'react-i18next'
import { useDifyBuilderLocale } from '../i18n/use-builder-locale'
import DebugLogExport from './debug-log-export'

type DifyBuilderPanelHeaderProps = {
  resetDisabled: boolean
  abandonDisabled: boolean
  titleRef: RefObject<HTMLHeadingElement | null>
  onReset: () => void
  onAbandon: () => void
  onClose: () => void
}

export const DifyBuilderPanelHeader = ({
  resetDisabled,
  abandonDisabled,
  titleRef,
  onReset,
  onAbandon,
  onClose,
}: DifyBuilderPanelHeaderProps) => {
  const locale = useDifyBuilderLocale()
  const { t } = useTranslation(['common', 'difyBuilder'], { lng: locale })

  return (
    <header className="relative z-10 flex h-11 shrink-0 items-center gap-2 bg-linear-to-b from-background-neutral-subtle to-transparent ps-4.5 pe-3">
      <h2
        ref={titleRef}
        tabIndex={-1}
        className="relative min-w-0 grow rounded-sm py-2 system-sm-semibold-uppercase text-text-primary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
      >
        {t(($) => $.panelTitle, { ns: 'difyBuilder' })}
      </h2>
      <div className="relative flex shrink-0 items-center gap-2">
        <DebugLogExport />
        <Infotip>
          <div className="grid size-7 place-items-center rounded-md hover:bg-state-base-hover has-data-popup-open:bg-state-accent-active">
            <InfotipTrigger
              aria-label={t(($) => $.helpTitle, { ns: 'difyBuilder' })}
              size="lg"
              className="text-text-tertiary hover:text-text-secondary data-popup-open:text-text-accent"
            />
          </div>
          <InfotipContent side="bottom" align="end" sideOffset={8} className="w-58">
            <PopoverTitle className="system-xs-semibold text-text-primary">
              {t(($) => $.helpTitle, { ns: 'difyBuilder' })}
            </PopoverTitle>
            <PopoverDescription className="system-xs-regular text-text-secondary">
              {t(($) => $.helpDescription, { ns: 'difyBuilder' })}
            </PopoverDescription>
          </InfotipContent>
        </Infotip>
        <IconButton
          size="md"
          disabled={abandonDisabled}
          aria-label={t(($) => $['taskControl.abandon'], { ns: 'difyBuilder' })}
          className="size-7"
          onClick={onAbandon}
        >
          <span aria-hidden className="i-ri-logout-box-r-line size-4" />
        </IconButton>
        <IconButton
          size="md"
          disabled={resetDisabled}
          aria-label={t(($) => $.reset, { ns: 'difyBuilder' })}
          className="size-7"
          onClick={onReset}
        >
          <span aria-hidden className="i-ri-delete-bin-line size-4" />
        </IconButton>
        <span aria-hidden className="h-3.5 w-px bg-divider-regular" />
        <IconButton
          size="md"
          aria-label={t(($) => $['operation.close'], { ns: 'common' })}
          className="size-7"
          onClick={onClose}
        >
          <span aria-hidden className="i-ri-close-line size-4" />
        </IconButton>
      </div>
    </header>
  )
}
