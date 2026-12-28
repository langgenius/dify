import type { MetadataShape } from '@/app/components/workflow/nodes/knowledge-retrieval/types'
import { PopoverClose, PopoverTitle } from '@langgenius/dify-ui/popover'
import { useTranslation } from 'react-i18next'
import AddCondition from './add-condition'
import ConditionList from './condition-list'

const MetadataPanel = ({
  metadataFilteringConditions,
  metadataList,
  handleAddCondition,
  ...restProps
}: MetadataShape) => {
  const { t } = useTranslation(['workflowModels', 'common'])

  return (
    <div className="w-105 rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-2xl">
      <div className="relative px-3 pt-3.5">
        <PopoverTitle className="system-xl-semibold text-text-primary">
          {t(($) => $['nodes.knowledgeRetrieval.metadata.panel.title'], { ns: 'workflowModels' })}
        </PopoverTitle>
        <PopoverClose
          aria-label={t(($) => $['operation.close'], { ns: 'common' })}
          className="absolute inset-e-2.5 bottom-0 flex size-8 items-center justify-center focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
        >
          <span aria-hidden className="i-ri-close-line size-4 text-text-tertiary" />
        </PopoverClose>
      </div>
      <div className="px-1 py-2">
        <div className="px-3 py-1">
          <div className="pb-2">
            <ConditionList
              metadataList={metadataList}
              metadataFilteringConditions={metadataFilteringConditions}
              {...restProps}
            />
          </div>
          <AddCondition metadataList={metadataList} handleAddCondition={handleAddCondition} />
        </div>
      </div>
    </div>
  )
}

export default MetadataPanel
