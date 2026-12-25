import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { produce } from 'immer'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import RemoveButton from '@/app/components/workflow/nodes/_base/components/remove-button'
import BoolValue from './bool-value'

type Props = {
  className?: string
  list: boolean[]
  onChange: (list: boolean[]) => void
}

const ArrayValueList = ({ className, list, onChange }: Props) => {
  const { t } = useTranslation(['workflow'])

  const handleChange = (index: number) => {
    return (value: boolean) => {
      const newList = produce(list, (draft) => {
        draft[index] = value
      })
      onChange(newList)
    }
  }

  const handleItemRemove = (index: number) => {
    return () => {
      const newList = produce(list, (draft) => {
        draft.splice(index, 1)
      })
      onChange(newList)
    }
  }

  const handleItemAdd = () => {
    const newList = produce(list, (draft) => {
      draft.push(false)
    })
    onChange(newList)
  }

  return (
    <div className={cn('w-full space-y-2', className)}>
      {list.map((item, index) => (
        <div className="flex items-center space-x-1" key={index}>
          <BoolValue value={item} onChange={handleChange(index)} />

          <RemoveButton onClick={handleItemRemove(index)} />
        </div>
      ))}
      <Button variant="tertiary" className="w-full" onClick={handleItemAdd}>
        <span aria-hidden="true" className="i-ri-add-line size-4" />
        <span>{t(($) => $['chatVariable.modal.addArrayValue'], { ns: 'workflow' })}</span>
      </Button>
    </div>
  )
}
export default memo(ArrayValueList)
