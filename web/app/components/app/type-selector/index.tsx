import type { CSSProperties } from 'react'
import type { AppType } from '@/app/components/apps/app-type'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { APP_TYPES } from '@/app/components/apps/app-type'

type AppSelectorProps = {
  value: readonly AppType[]
  onChange: (value: AppSelectorProps['value']) => void
}

const allTypes = APP_TYPES

type AppTypeIconProps = {
  type: string
  style?: CSSProperties
  className?: string
  wrapperClassName?: string
}

export const AppTypeIcon = memo(
  ({ type, className, wrapperClassName, style }: AppTypeIconProps) => {
    const wrapperClassNames = cn(
      'inline-flex size-5 items-center justify-center rounded-md border border-divider-regular',
      wrapperClassName,
    )
    const iconClassNames = cn('size-3.5 text-components-avatar-shape-fill-stop-100', className)
    if (type === 'chat') {
      return (
        <span style={style} className={cn(wrapperClassNames, 'bg-components-icon-bg-blue-solid')}>
          <span
            aria-hidden
            className={cn(
              'i-custom-vender-solid-communication-chat-bot h-3 w-3.25',
              iconClassNames,
            )}
          />
        </span>
      )
    }
    if (type === 'agent-chat' || type === 'agent') {
      return (
        <span style={style} className={cn(wrapperClassNames, 'bg-components-icon-bg-violet-solid')}>
          <span
            aria-hidden
            className={cn('i-custom-vender-solid-communication-logic h-6 w-6', iconClassNames)}
          />
        </span>
      )
    }
    if (type === 'advanced-chat') {
      return (
        <span
          style={style}
          className={cn(wrapperClassNames, 'bg-components-icon-bg-blue-light-solid')}
        >
          <span
            aria-hidden
            className={cn(
              'i-custom-vender-solid-communication-bubble-text-mod h-6 w-6',
              iconClassNames,
            )}
          />
        </span>
      )
    }
    if (type === 'workflow') {
      return (
        <span style={style} className={cn(wrapperClassNames, 'bg-components-icon-bg-indigo-solid')}>
          <span aria-hidden="true" className={cn('i-ri-exchange-2-fill', iconClassNames)} />
        </span>
      )
    }
    if (type === 'completion') {
      return (
        <span style={style} className={cn(wrapperClassNames, 'bg-components-icon-bg-teal-solid')}>
          <span
            aria-hidden
            className={cn(
              'i-custom-vender-solid-communication-list-sparkle h-6 w-6',
              iconClassNames,
            )}
          />
        </span>
      )
    }
    return null
  },
)

function AppTypeSelectTrigger({ values }: { readonly values: AppSelectorProps['value'] }) {
  const { t } = useTranslation(['app'])
  if (!values || values.length === 0) {
    return (
      <span className="flex items-center gap-1">
        <span aria-hidden="true" className="i-ri-filter-3-line size-4 text-text-tertiary" />
        <span className="min-w-16.25 grow text-center system-sm-medium text-text-tertiary">
          {t(($) => $['typeSelector.all'], { ns: 'app' })}
        </span>
      </span>
    )
  }
  if (values.length === 1) {
    return (
      <span className="flex flex-nowrap items-center gap-1">
        <AppTypeIcon type={values[0]!} />
        <AppTypeLabel
          type={values[0]!}
          className="line-clamp-1 system-sm-medium text-components-menu-item-text"
        />
      </span>
    )
  }
  return (
    <span className="relative flex items-center -space-x-2">
      {values.map((mode, index) => (
        <AppTypeIcon
          key={mode}
          type={mode}
          wrapperClassName="border border-components-panel-on-panel-item-bg"
          style={{ zIndex: 5 - index }}
        />
      ))}
    </span>
  )
}

function getAppTypeLabel(type: string, t: ReturnType<typeof useTranslation>['t']) {
  if (type === 'chat') return t(($) => $['typeSelector.chatbot'], { ns: 'app' })
  if (type === 'agent-chat' || type === 'agent')
    return t(($) => $['typeSelector.agent'], { ns: 'app' })
  if (type === 'completion') return t(($) => $['typeSelector.completion'], { ns: 'app' })
  if (type === 'advanced-chat') return t(($) => $['typeSelector.advanced'], { ns: 'app' })
  if (type === 'workflow') return t(($) => $['typeSelector.workflow'], { ns: 'app' })

  return ''
}

type AppTypeLabelProps = {
  type: string
  className?: string
}
export function AppTypeLabel({ type, className }: AppTypeLabelProps) {
  const { t } = useTranslation(['app'])

  return <span className={className}>{getAppTypeLabel(type, t)}</span>
}

const AppTypeSelector = ({ value, onChange }: AppSelectorProps) => {
  const { t } = useTranslation(['app', 'common'])

  return (
    <div className="flex items-center gap-0.5">
      <Select<AppType, true> multiple value={value} onValueChange={(next) => onChange(next ?? [])}>
        <SelectTrigger
          aria-label={t(($) => $['studio.filters.types'], { ns: 'app' })}
          className="w-auto"
        >
          <SelectValue<AppType, true>>
            {(selected) => <AppTypeSelectTrigger values={selected ?? []} />}
          </SelectValue>
          <SelectIcon />
        </SelectTrigger>
        <SelectContent>
          {allTypes.map((type) => (
            <SelectItem<AppType> key={type} value={type} className="gap-2">
              <AppTypeIcon type={type} />
              <SelectItemText>
                <AppTypeLabel type={type} />
              </SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {value.length > 0 && (
        <IconButton
          size="sm"
          aria-label={t(($) => $['operation.clear'], { ns: 'common' })}
          onClick={() => onChange([])}
        >
          <span aria-hidden="true" className="i-ri-close-circle-fill size-3.5" />
        </IconButton>
      )}
    </div>
  )
}

export default AppTypeSelector
