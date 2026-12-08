import type { CSSProperties } from 'react'
import type { AppType } from '@/app/components/apps/app-type'
import { cn } from '@langgenius/dify-ui/cn'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { APP_TYPES } from '@/app/components/apps/app-type'

type AppSelectorProps = {
  value: Array<AppType>
  onChange: (value: AppSelectorProps['value']) => void
}

const allTypes = APP_TYPES

const AppTypeSelector = ({ value, onChange }: AppSelectorProps) => {
  const { t } = useTranslation(['app', 'common'])
  const triggerLabel =
    value.length === 0
      ? t(($) => $['typeSelector.all'], { ns: 'app' })
      : value.map((type) => getAppTypeLabel(type, t)).join(', ')

  return (
    <Popover>
      <div className="relative">
        <PopoverTrigger
          aria-label={triggerLabel}
          className={cn(
            'flex items-center justify-between rounded-md px-2 hover:bg-state-base-hover',
            value.length > 0 && 'pe-7',
          )}
        >
          <AppTypeSelectTrigger values={value} />
        </PopoverTrigger>
        {value.length > 0 && (
          <button
            type="button"
            aria-label={t(($) => $['operation.clear'], { ns: 'common' })}
            className="group absolute inset-e-2 top-1/2 size-4 -translate-y-1/2"
            onClick={() => onChange([])}
          >
            <span
              aria-hidden="true"
              className="i-ri-close-circle-fill size-3.5 text-text-quaternary group-hover:text-text-tertiary"
            />
          </button>
        )}
        <PopoverContent
          align="start"
          sideOffset={4}
          className="w-60 rounded-xl border border-components-panel-border bg-components-panel-bg-blur shadow-lg backdrop-blur-[5px]"
        >
          <ul className="relative w-full p-1">
            {allTypes.map((mode) => (
              <AppTypeSelectorItem
                key={mode}
                type={mode}
                checked={value.includes(mode)}
                onClick={() => {
                  if (value.includes(mode)) onChange(value.filter((v) => v !== mode))
                  else onChange([...value, mode])
                }}
              />
            ))}
          </ul>
        </PopoverContent>
      </div>
    </Popover>
  )
}

export default AppTypeSelector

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
        <div style={style} className={cn(wrapperClassNames, 'bg-components-icon-bg-blue-solid')}>
          <span
            aria-hidden
            className={cn(
              'i-custom-vender-solid-communication-chat-bot h-3 w-3.25',
              iconClassNames,
            )}
          />
        </div>
      )
    }
    if (type === 'agent-chat' || type === 'agent') {
      return (
        <div style={style} className={cn(wrapperClassNames, 'bg-components-icon-bg-violet-solid')}>
          <span
            aria-hidden
            className={cn('i-custom-vender-solid-communication-logic h-6 w-6', iconClassNames)}
          />
        </div>
      )
    }
    if (type === 'advanced-chat') {
      return (
        <div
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
        </div>
      )
    }
    if (type === 'workflow') {
      return (
        <div style={style} className={cn(wrapperClassNames, 'bg-components-icon-bg-indigo-solid')}>
          <span aria-hidden="true" className={cn('i-ri-exchange-2-fill', iconClassNames)} />
        </div>
      )
    }
    if (type === 'completion') {
      return (
        <div style={style} className={cn(wrapperClassNames, 'bg-components-icon-bg-teal-solid')}>
          <span
            aria-hidden
            className={cn(
              'i-custom-vender-solid-communication-list-sparkle h-6 w-6',
              iconClassNames,
            )}
          />
        </div>
      )
    }
    return null
  },
)

function AppTypeSelectTrigger({ values }: { readonly values: AppSelectorProps['value'] }) {
  const { t } = useTranslation(['app'])
  if (!values || values.length === 0) {
    return (
      <div className={cn('flex h-8 items-center justify-between gap-1')}>
        <span aria-hidden="true" className="i-ri-filter-3-line size-4 text-text-tertiary" />
        <div className="min-w-16.25 grow text-center system-sm-medium text-text-tertiary">
          {t(($) => $['typeSelector.all'], { ns: 'app' })}
        </div>
        <span aria-hidden="true" className="i-ri-arrow-down-s-line size-4 text-text-tertiary" />
      </div>
    )
  }
  if (values.length === 1) {
    return (
      <div className={cn('flex h-8 flex-nowrap items-center justify-between gap-1')}>
        <AppTypeIcon type={values[0]!} />
        <div className="line-clamp-1 flex flex-1 items-center text-center">
          <AppTypeLabel
            type={values[0]!}
            className="system-sm-medium text-components-menu-item-text"
          />
        </div>
      </div>
    )
  }
  return (
    <div className={cn('relative flex h-8 items-center justify-between -space-x-2')}>
      {values.map((mode, index) => (
        <AppTypeIcon
          key={mode}
          type={mode}
          wrapperClassName="border border-components-panel-on-panel-item-bg"
          style={{ zIndex: 5 - index }}
        />
      ))}
    </div>
  )
}

type AppTypeSelectorItemProps = {
  checked: boolean
  type: AppType
  onClick: () => void
}
function AppTypeSelectorItem({ checked, type, onClick }: AppTypeSelectorItemProps) {
  return (
    <li>
      <button
        type="button"
        className="flex w-full items-center space-x-2 rounded-lg py-1 ps-2 pe-1 text-start hover:bg-state-base-hover"
        aria-pressed={checked}
        onClick={onClick}
      >
        <span
          aria-hidden="true"
          className={cn(
            'flex size-4 shrink-0 items-center justify-center rounded-sm shadow-xs shadow-shadow-shadow-3',
            checked
              ? 'bg-components-checkbox-bg text-components-checkbox-icon'
              : 'border border-components-checkbox-border bg-components-checkbox-bg-unchecked',
          )}
        >
          {checked && <span className="i-ri-check-line size-3" />}
        </span>
        <AppTypeIcon type={type} />
        <div className="grow p-1 ps-0">
          <AppTypeLabel type={type} className="system-sm-medium text-components-menu-item-text" />
        </div>
      </button>
    </li>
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
