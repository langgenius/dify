import { Button } from '@langgenius/dify-ui/button'
import { RiAddCircleFill } from '@remixicon/react'
import * as React from 'react'
import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { useMittContext } from './mitt-context'
import { useVisualEditorStore } from './store'

const AddField = () => {
  const { t } = useTranslation(['workflowModels'])
  const setIsAddingNewField = useVisualEditorStore((state) => state.setIsAddingNewField)
  const { emit } = useMittContext()

  const handleAddField = useCallback(() => {
    setIsAddingNewField(true)
    // fix: when user change the last property type, the 'hoveringProperty' value will be reset by 'setHoveringPropertyDebounced(null)', that cause the EditCard not showing
    setTimeout(() => {
      emit('addField', { path: [] })
    }, 100)
  }, [setIsAddingNewField, emit])

  return (
    <div className="py-2 ps-5">
      <Button
        size="small"
        variant="secondary-accent"
        className="flex items-center"
        onClick={handleAddField}
      >
        <RiAddCircleFill className="size-3.5" />
        <span>{t(($) => $['nodes.llm.jsonSchema.addField'], { ns: 'workflowModels' })}</span>
      </Button>
    </div>
  )
}

export default React.memo(AddField)
