import { cn } from '@langgenius/dify-ui/cn'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { RiFontSize } from '@remixicon/react'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { useFontSize } from './hooks'

const FontSizeSelector = () => {
  const { t } = useTranslation(['workflow'])
  const FONT_SIZE_LIST = [
    {
      key: '12px',
      value: t(($) => $['nodes.note.editor.small'], { ns: 'workflow' }),
    },
    {
      key: '14px',
      value: t(($) => $['nodes.note.editor.medium'], { ns: 'workflow' }),
    },
    {
      key: '16px',
      value: t(($) => $['nodes.note.editor.large'], { ns: 'workflow' }),
    },
  ]
  const { fontSizeSelectorShow, handleOpenFontSizeSelector, fontSize, handleFontSize } =
    useFontSize()

  return (
    <Popover open={fontSizeSelectorShow} onOpenChange={handleOpenFontSizeSelector}>
      <PopoverTrigger
        nativeButton
        render={
          <button
            type="button"
            className={cn(
              'flex h-8 items-center rounded-md ps-2 pe-1.5 text-[13px] font-medium text-text-tertiary hover:bg-state-base-hover hover:text-text-secondary',
              fontSizeSelectorShow && 'bg-state-base-hover text-text-secondary',
            )}
          >
            <RiFontSize className="me-1 size-4" />
            {FONT_SIZE_LIST.find((font) => font.key === fontSize)?.value ||
              t(($) => $['nodes.note.editor.small'], { ns: 'workflow' })}
          </button>
        }
      />
      <PopoverContent
        align="start"
        sideOffset={2}
        className="border-none bg-transparent shadow-none"
      >
        <div className="w-30 rounded-md border-[0.5px] border-components-panel-border bg-components-panel-bg-blur p-1 text-text-secondary shadow-xl">
          {FONT_SIZE_LIST.map((font) => (
            <button
              type="button"
              key={font.key}
              className="flex h-8 w-full items-center justify-between rounded-md ps-3 pe-2 text-start hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
              onClick={(e) => {
                e.stopPropagation()
                handleFontSize(font.key)
                handleOpenFontSizeSelector(false)
              }}
            >
              <div style={{ fontSize: font.key }}>{font.value}</div>
              {fontSize === font.key && (
                <span
                  aria-hidden
                  className="i-custom-vender-line-general-check size-4 text-text-accent"
                />
              )}
            </button>
          ))}
        </div>
      </PopoverContent>
    </Popover>
  )
}

export default memo(FontSizeSelector)
