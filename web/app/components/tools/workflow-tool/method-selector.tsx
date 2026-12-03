import type { FC } from 'react'
import {
  Menu,
  MenuContent,
  MenuRadioGroup,
  MenuRadioItem,
  MenuRadioItemIndicator,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import { useTranslation } from 'react-i18next'

type MethodSelectorProps = {
  value?: string
  onChange: (v: string) => void
}
const MethodSelector: FC<MethodSelectorProps> = ({ value, onChange }) => {
  const { t } = useTranslation(['tools'])

  return (
    <Menu>
      <MenuTrigger className="flex h-9 min-h-14 w-full cursor-pointer items-center gap-1 border-none bg-transparent px-3 py-2 text-start hover:bg-background-section-burn data-popup-open:bg-background-section-burn">
        <span className="grow truncate text-[13px] leading-4.5 text-text-secondary">
          {value === 'llm'
            ? t(($) => $['createTool.toolInput.methodParameter'], { ns: 'tools' })
            : t(($) => $['createTool.toolInput.methodSetting'], { ns: 'tools' })}
        </span>
        <span
          aria-hidden
          className="ms-1 i-ri-arrow-down-s-line size-4 shrink-0 text-text-secondary opacity-60"
        />
      </MenuTrigger>
      <MenuContent align="start" sideOffset={4} className="w-80">
        <MenuRadioGroup<string> value={value} onValueChange={(nextValue) => onChange(nextValue)}>
          <MenuRadioItem
            value="llm"
            closeOnClick
            className="h-auto flex-col items-start gap-0 py-2.5 ps-3 pe-2"
          >
            <div className="flex w-full items-center gap-1">
              <span className="flex size-4 shrink-0 items-center justify-center">
                <MenuRadioItemIndicator className="ms-0" />
              </span>
              <span className="text-[13px] leading-4.5 font-medium text-text-secondary">
                {t(($) => $['createTool.toolInput.methodParameter'], { ns: 'tools' })}
              </span>
            </div>
            <div className="ps-5 text-[13px] leading-4.5 text-text-tertiary">
              {t(($) => $['createTool.toolInput.methodParameterTip'], { ns: 'tools' })}
            </div>
          </MenuRadioItem>
          <MenuRadioItem
            value="form"
            closeOnClick
            className="h-auto flex-col items-start gap-0 py-2.5 ps-3 pe-2"
          >
            <div className="flex w-full items-center gap-1">
              <span className="flex size-4 shrink-0 items-center justify-center">
                <MenuRadioItemIndicator className="ms-0" />
              </span>
              <span className="text-[13px] leading-4.5 font-medium text-text-secondary">
                {t(($) => $['createTool.toolInput.methodSetting'], { ns: 'tools' })}
              </span>
            </div>
            <div className="ps-5 text-[13px] leading-4.5 text-text-tertiary">
              {t(($) => $['createTool.toolInput.methodSettingTip'], { ns: 'tools' })}
            </div>
          </MenuRadioItem>
        </MenuRadioGroup>
      </MenuContent>
    </Menu>
  )
}

export default MethodSelector
