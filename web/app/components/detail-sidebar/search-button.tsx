import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useFormatForDisplay } from '@tanstack/react-hotkeys'
import { useTranslation } from 'react-i18next'
import { gotoAnythingDialogHandle } from '@/app/components/goto-anything/handles'
import { GOTO_ANYTHING_HOTKEY } from '@/app/components/goto-anything/hotkeys'

export function DetailSidebarSearchButton() {
  const formatForDisplay = useFormatForDisplay()
  const { t } = useTranslation(['app'])

  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <DialogTrigger
            handle={gotoAnythingDialogHandle}
            render={
              <IconButton
                size="lg"
                aria-label={t(($) => $['gotoAnything.searchTitle'], { ns: 'app' })}
                className="shrink-0 rounded-[10px] transition-colors"
              >
                <span aria-hidden className="i-custom-vender-main-nav-quick-search size-4" />
              </IconButton>
            }
          />
        }
      />
      <TooltipContent side="bottom" className="flex items-center gap-1">
        <span className="px-0.5">{t(($) => $['gotoAnything.quickAction'], { ns: 'app' })}</span>
        <KbdGroup>
          {formatForDisplay(GOTO_ANYTHING_HOTKEY, { parts: true }).map((key) => (
            <Kbd key={key}>{key}</Kbd>
          ))}
        </KbdGroup>
      </TooltipContent>
    </Tooltip>
  )
}
