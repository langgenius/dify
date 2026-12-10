'use client'
import type { RadioGroupProps } from '@langgenius/dify-ui/radio-group'
import { RadioGroup, RadioItem } from '@langgenius/dify-ui/radio-group'
import { Separator } from '@langgenius/dify-ui/separator'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { AppCategories } from './constants'

type SidebarProps = Pick<RadioGroupProps<string>, 'value' | 'onValueChange'> & {
  categories: string[]
  onCreateFromBlank?: () => void
}

export default function Sidebar({
  value,
  onValueChange,
  categories,
  onCreateFromBlank,
}: SidebarProps) {
  const { t } = useTranslation(['app'])
  const labelId = useId()
  return (
    <div className="flex size-full flex-col">
      <RadioGroup
        aria-labelledby={labelId}
        className="flex grow flex-col items-stretch gap-0.5"
        value={value}
        onValueChange={onValueChange}
      >
        <CategoryItem category={AppCategories.RECOMMENDED} />
        <div
          id={labelId}
          className="mt-2.5 mb-0.5 px-3 pt-2 pb-1 system-xs-medium-uppercase text-text-tertiary"
        >
          {t(($) => $['newAppFromTemplate.byCategories'], { ns: 'app' })}
        </div>
        {categories.map((category) => (
          <CategoryItem key={category} category={category} />
        ))}
      </RadioGroup>
      {onCreateFromBlank && (
        <>
          <Separator className="my-2 h-[0.5px]" variant="gradient" />
          <button
            type="button"
            className="flex w-full items-center gap-1 rounded-lg border-none bg-transparent px-3 py-1 text-start text-text-tertiary outline-offset-0 outline-state-accent-solid hover:text-text-secondary focus-visible:outline-2 focus-visible:outline-solid"
            onClick={onCreateFromBlank}
          >
            <span aria-hidden className="i-ri-sticky-note-add-line size-3.5" />
            <span className="system-xs-regular">
              {t(($) => $['newApp.startFromBlank'], { ns: 'app' })}
            </span>
          </button>
        </>
      )}
    </div>
  )
}

function CategoryItem({ category }: { category: string }) {
  return (
    <RadioItem
      value={category}
      nativeButton
      render={<button type="button" />}
      className="flex h-8 w-full shrink-0 items-center rounded-lg border-0 p-1 ps-3 text-start system-sm-medium text-components-menu-item-text outline-offset-0 outline-state-accent-solid hover:bg-state-base-hover hover:text-components-menu-item-text-hover focus-visible:outline-2 focus-visible:outline-solid data-checked:bg-state-base-active data-checked:system-sm-semibold data-checked:text-components-menu-item-text-active"
    >
      <AppCategoryLabel category={category} />
    </RadioItem>
  )
}

type AppCategoryLabelProps = {
  category: string
  className?: string
}
export function AppCategoryLabel({ category, className }: AppCategoryLabelProps) {
  const { t } = useTranslation(['app'])
  return (
    <span className={className}>
      {category === AppCategories.RECOMMENDED
        ? t(($) => $['newAppFromTemplate.sidebar.Recommended'], { ns: 'app' })
        : category}
    </span>
  )
}
