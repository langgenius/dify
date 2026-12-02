import type { ReactElement } from 'react'
import type { ChunkStructureEnum } from '../../types'
import type { Option } from './type'
import { Button } from '@langgenius/dify-ui/button'
import {
  Popover,
  PopoverClose,
  PopoverContent,
  PopoverTitle,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'
import { useTranslation } from 'react-i18next'
import OptionCard from '../option-card'

type SelectorProps = {
  options: Option[]
  value?: ChunkStructureEnum
  onChange: (key: ChunkStructureEnum) => void
  readonly?: boolean
  trigger?: ReactElement
}
const Selector = ({ options, value, onChange, readonly, trigger }: SelectorProps) => {
  const { t } = useTranslation(['workflow'])

  return (
    <Popover>
      {/* Keep Space activation outside React Flow's document-level pan shortcut. */}
      {trigger ? (
        <PopoverTrigger className="nokey" disabled={readonly} render={trigger} />
      ) : (
        <PopoverTrigger
          className="nokey"
          disabled={readonly}
          render={<Button size="small" variant="ghost-accent" />}
        >
          {t(($) => $['panel.change'], { ns: 'workflow' })}
        </PopoverTrigger>
      )}
      <PopoverContent
        align="end"
        sideOffset={0}
        alignOffset={-8}
        className="border-none bg-transparent shadow-none"
      >
        <div className="w-101 rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur shadow-xl backdrop-blur-[5px]">
          <PopoverTitle className="px-3 pt-3.5 system-sm-semibold text-text-primary">
            {t(($) => $['nodes.knowledgeBase.changeChunkStructure'], { ns: 'workflow' })}
          </PopoverTitle>
          <div className="space-y-1 p-3 pt-2">
            {options.map((option) => (
              <OptionCard
                key={option.id}
                id={option.id}
                selectedId={value}
                icon={option.icon}
                title={option.title}
                description={option.description}
                readonly={readonly}
                onClick={onChange}
                effectColor={option.effectColor}
                headerRender={<PopoverClose />}
              />
            ))}
          </div>
        </div>
      </PopoverContent>
    </Popover>
  )
}

export default Selector
