'use client'
import type { Tool } from '@/app/components/tools/types'
import { cn } from '@langgenius/dify-ui/cn'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { getPluginLanguage } from '@/i18n/metadata'

export function MCPToolItemSkeleton() {
  return (
    <div className="w-full rounded-xl border-[0.5px] border-components-panel-border-subtle px-4 py-3 shadow-xs">
      <SkeletonText className="mb-0.5 w-2/5 system-md-semibold" />
      <SkeletonText className="w-full system-xs-regular" />
      <SkeletonText className="w-4/5 system-xs-regular" />
    </div>
  )
}

type Props = {
  tool: Tool
}

const MCPToolItem = ({ tool }: Props) => {
  const locale = useLocale()
  const language = getPluginLanguage(locale)
  const { t } = useTranslation(['tools'])

  const renderParameters = () => {
    const parameters = tool.parameters

    if (parameters.length === 0) return null

    return (
      <div className="mt-2">
        <div className="mb-1 title-xs-semi-bold text-text-primary">
          {t(($) => $['mcp.toolItem.parameters'], { ns: 'tools' })}:
        </div>
        <ul className="space-y-1">
          {parameters.map((parameter) => {
            const descriptionContent =
              parameter.human_description[language] ||
              t(($) => $['mcp.toolItem.noDescription'], { ns: 'tools' })
            return (
              <li key={parameter.name} className="ps-2">
                <span className="system-xs-regular font-bold text-text-secondary">
                  {parameter.name}
                </span>
                <span className="me-1 system-xs-regular text-text-tertiary">
                  ({parameter.type}
                  ):
                </span>
                <span className="system-xs-regular text-text-tertiary">{descriptionContent}</span>
              </li>
            )
          })}
        </ul>
      </div>
    )
  }

  return (
    <Popover key={tool.name}>
      <PopoverTrigger
        openOnHover
        aria-label={tool.label[language]}
        render={
          <button
            type="button"
            className={cn(
              'bg-components-panel-item-bg w-full rounded-xl border-[0.5px] border-components-panel-border-subtle px-4 py-3 text-start shadow-xs hover:bg-components-panel-on-panel-item-bg-hover',
            )}
          >
            <div className="pb-0.5 system-md-semibold text-text-secondary">
              {tool.label[language]}
            </div>
            <div className="line-clamp-2 system-xs-regular text-text-tertiary">
              {tool.description[language]}
            </div>
          </button>
        }
      />
      <PopoverContent
        side="left"
        className="w-90! rounded-xl! border-[0.5px]! border-components-panel-border! px-4! py-3.5! shadow-lg!"
      >
        <div>
          <div className="mb-1 title-xs-semi-bold text-text-primary">{tool.label[language]}</div>
          <div className="body-xs-regular text-text-secondary">{tool.description[language]}</div>
          {renderParameters()}
        </div>
      </PopoverContent>
    </Popover>
  )
}
export default MCPToolItem
