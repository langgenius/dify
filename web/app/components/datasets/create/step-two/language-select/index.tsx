import { cn } from '@langgenius/dify-ui/cn'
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
import { contentLanguages } from '@/i18n/content-languages'

type ILanguageSelectProps = {
  currentLanguage: string
  onSelect: (language: string) => void
  disabled?: boolean
}

const LanguageSelect = ({ currentLanguage, onSelect, disabled }: ILanguageSelectProps) => {
  return (
    <Select
      value={currentLanguage}
      onValueChange={(value) => {
        if (value == null) return
        onSelect(value)
      }}
      disabled={disabled}
    >
      <SelectTrigger
        size="sm"
        aria-label="language"
        className={cn(
          'mx-1 w-auto shrink-0 bg-components-button-tertiary-bg text-components-button-tertiary-text hover:bg-components-button-tertiary-bg',
          'data-disabled:cursor-not-allowed data-disabled:bg-components-button-tertiary-bg-disabled data-disabled:text-components-button-tertiary-text-disabled data-disabled:hover:bg-components-button-tertiary-bg-disabled',
        )}
      >
        <SelectValue placeholder={<span>&nbsp;</span>} />
        <SelectIcon />
      </SelectTrigger>
      <SelectContent className="w-max">
        {contentLanguages.map(({ prompt_name }) => (
          <SelectItem key={prompt_name} value={prompt_name}>
            <SelectItemText>{prompt_name}</SelectItemText>
            <SelectItemIndicator />
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
export default memo(LanguageSelect)
