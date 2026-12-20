'use client'
import type { Collection, Tool } from '../types'
import { cn } from '@langgenius/dify-ui/cn'
import { Sheet, SheetContent, SheetTrigger } from '@langgenius/dify-ui/sheet'
import { useLocale } from '#i18n'
import { SettingBuiltInToolContent } from '@/app/components/app/configuration/config/agent/agent-tools/setting-built-in-tool'
import { getPluginLanguage } from '@/i18n/metadata'

type Props = {
  disabled?: boolean
  collection: Collection
  tool: Tool
  isBuiltIn: boolean
}

const ToolItem = ({ disabled, collection, tool, isBuiltIn }: Props) => {
  const locale = useLocale()
  const language = getPluginLanguage(locale)

  return (
    <Sheet>
      <SheetTrigger
        aria-label={tool.label[language]}
        disabled={disabled}
        className={cn(
          'bg-components-panel-item-bg w-full appearance-none rounded-xl border-[0.5px] border-components-panel-border-subtle px-4 py-3 text-start shadow-xs hover:bg-components-panel-on-panel-item-bg-hover',
          disabled && 'cursor-not-allowed! opacity-50',
        )}
      >
        <span className="block pb-0.5 system-md-semibold text-text-secondary">
          {tool.label[language]}
        </span>
        <span
          className="line-clamp-2 block system-xs-regular text-text-tertiary"
          title={tool.description[language]}
        >
          {tool.description[language]}
        </span>
      </SheetTrigger>
      <SheetContent className="w-105">
        <SettingBuiltInToolContent
          showBackButton
          collection={collection}
          toolName={tool.name}
          readonly
          showReadOnlySettingDetails
          isBuiltIn={isBuiltIn}
        />
      </SheetContent>
    </Sheet>
  )
}
export default ToolItem
