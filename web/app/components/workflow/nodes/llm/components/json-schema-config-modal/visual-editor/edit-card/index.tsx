import type { ChangeEvent } from 'react'
import type { SchemaEnumType } from '../../../../types'
import type { AdvancedOptionsType } from './advanced-options'
import type { TypeItem } from './type-selector'
import { cn } from '@langgenius/dify-ui/cn'
import { Separator } from '@langgenius/dify-ui/separator'
import { useCallback, useEffect, useEffectEvent, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { JSON_SCHEMA_MAX_DEPTH } from '@/config'
import { useMittSubscription } from '@/hooks/use-mitt'
import { ArrayType, Type } from '../../../../types'
import { useMittContext } from '../mitt-context'
import { useVisualEditorStore } from '../store'
import Actions from './actions'
import { AdvancedActions } from './advanced-actions'
import AdvancedOptions from './advanced-options'
import AutoWidthInput from './auto-width-input'
import RequiredSwitch from './required-switch'
import TypeSelector from './type-selector'

export type EditData = {
  name: string
  type: Type | ArrayType
  required: boolean
  description?: string
  enum?: SchemaEnumType
}

type Options = {
  description?: string
  enum?: SchemaEnumType
}

type EditCardProps = {
  fields: EditData
  depth: number
  path: string[]
  parentPath: string[]
}

const TYPE_OPTIONS = [
  { value: Type.string, text: 'string' },
  { value: Type.number, text: 'number' },
  { value: Type.boolean, text: 'boolean' },
  { value: Type.object, text: 'object' },
  { value: ArrayType.string, text: 'array[string]' },
  { value: ArrayType.number, text: 'array[number]' },
  { value: ArrayType.object, text: 'array[object]' },
]

const MAXIMUM_DEPTH_TYPE_OPTIONS = [
  { value: Type.string, text: 'string' },
  { value: Type.number, text: 'number' },
  { value: Type.boolean, text: 'boolean' },
  { value: ArrayType.string, text: 'array[string]' },
  { value: ArrayType.number, text: 'array[number]' },
]

const EditCard = ({ fields, depth, path, parentPath }: EditCardProps) => {
  const { t } = useTranslation(['workflowModels'])
  const [currentFields, setCurrentFields] = useState(fields)
  const [backupFields, setBackupFields] = useState<EditData | null>(null)
  const isAddingNewField = useVisualEditorStore((state) => state.isAddingNewField)
  const setIsAddingNewField = useVisualEditorStore((state) => state.setIsAddingNewField)
  const advancedEditing = useVisualEditorStore((state) => state.advancedEditing)
  const setAdvancedEditing = useVisualEditorStore((state) => state.setAdvancedEditing)
  const mitt = useMittContext()
  const { emit } = mitt
  const blurWithActions = useRef(false)
  const editorRef = useRef<HTMLDivElement>(null)

  const maximumDepthReached = depth === JSON_SCHEMA_MAX_DEPTH
  const disableAddBtn =
    maximumDepthReached ||
    (currentFields.type !== Type.object && currentFields.type !== ArrayType.object)
  const hasAdvancedOptions =
    currentFields.type === Type.string || currentFields.type === Type.number
  const isAdvancedEditing = advancedEditing || isAddingNewField

  const advancedOptions = useMemo(() => {
    let enumValue = ''
    if (currentFields.type === Type.string || currentFields.type === Type.number)
      enumValue = (currentFields.enum || []).join(', ')
    return { enum: enumValue }
  }, [currentFields.type, currentFields.enum])

  useMittSubscription(mitt, 'restorePropertyName', () => {
    setCurrentFields((prev) => ({ ...prev, name: fields.name }))
  })

  useMittSubscription(mitt, 'fieldChangeSuccess', () => {
    if (isAddingNewField) setIsAddingNewField(false)
    if (advancedEditing) setAdvancedEditing(false)
  })

  const emitPropertyNameChange = useCallback(() => {
    emit('propertyNameChange', { path, parentPath, oldFields: fields, fields: currentFields })
  }, [fields, currentFields, path, parentPath, emit])

  const emitPropertyTypeChange = useCallback(
    (type: Type | ArrayType) => {
      emit('propertyTypeChange', {
        path,
        parentPath,
        oldFields: fields,
        fields: { ...currentFields, type },
      })
    },
    [fields, currentFields, path, parentPath, emit],
  )

  const emitPropertyRequiredToggle = useCallback(() => {
    emit('propertyRequiredToggle', { path, parentPath, oldFields: fields, fields: currentFields })
  }, [emit, path, parentPath, fields, currentFields])

  const emitPropertyOptionsChange = useCallback(
    (options: Options) => {
      emit('propertyOptionsChange', {
        path,
        parentPath,
        oldFields: fields,
        fields: { ...currentFields, ...options },
      })
    },
    [emit, path, parentPath, fields, currentFields],
  )

  const emitPropertyDelete = useCallback(() => {
    emit('propertyDelete', { path, parentPath, oldFields: fields, fields: currentFields })
  }, [emit, path, parentPath, fields, currentFields])

  const emitPropertyAdd = useCallback(() => {
    emit('addField', { path })
  }, [emit, path])

  const emitFieldChange = useCallback(() => {
    emit('fieldChange', { path, parentPath, oldFields: fields, fields: currentFields })
  }, [emit, path, parentPath, fields, currentFields])

  const handlePropertyNameChange = useCallback((e: ChangeEvent<HTMLInputElement>) => {
    // fix: when user add name contains space, the variable reference will not work
    setCurrentFields((prev) => ({ ...prev, name: e.target.value?.trim() }))
  }, [])

  const handlePropertyNameBlur = useCallback(() => {
    if (isAdvancedEditing) return
    emitPropertyNameChange()
  }, [isAdvancedEditing, emitPropertyNameChange])

  const handleTypeChange = useCallback(
    (item: TypeItem) => {
      setCurrentFields((prev) => ({ ...prev, type: item.value }))
      if (isAdvancedEditing) return
      emitPropertyTypeChange(item.value)
    },
    [isAdvancedEditing, emitPropertyTypeChange],
  )

  const toggleRequired = useCallback(() => {
    setCurrentFields((prev) => ({ ...prev, required: !prev.required }))
    if (isAdvancedEditing) return
    emitPropertyRequiredToggle()
  }, [isAdvancedEditing, emitPropertyRequiredToggle])

  const handleDescriptionChange = useCallback((e: ChangeEvent<HTMLInputElement>) => {
    setCurrentFields((prev) => ({ ...prev, description: e.target.value }))
  }, [])

  const handleDescriptionBlur = useCallback(() => {
    if (isAdvancedEditing) return
    emitPropertyOptionsChange({ description: currentFields.description, enum: currentFields.enum })
  }, [isAdvancedEditing, emitPropertyOptionsChange, currentFields])

  const handleAdvancedOptionsChange = useCallback(
    (options: AdvancedOptionsType) => {
      let enumValue: SchemaEnumType | undefined
      if (options.enum === '') {
        enumValue = undefined
      } else {
        const stringArray = options.enum.replace(/\s/g, '').split(',')
        if (currentFields.type === Type.number)
          enumValue = stringArray.map((value) => Number(value)).filter((num) => !Number.isNaN(num))
        else enumValue = stringArray
      }
      setCurrentFields((prev) => ({ ...prev, enum: enumValue }))
      if (isAdvancedEditing) return
      emitPropertyOptionsChange({ description: currentFields.description, enum: enumValue })
    },
    [isAdvancedEditing, emitPropertyOptionsChange, currentFields],
  )

  const handleDelete = useCallback(() => {
    blurWithActions.current = true
    emitPropertyDelete()
  }, [emitPropertyDelete])

  const handleAdvancedEdit = useCallback(() => {
    setBackupFields({ ...currentFields })
    setAdvancedEditing(true)
  }, [currentFields, setAdvancedEditing])

  const handleAddChildField = useCallback(() => {
    blurWithActions.current = true
    emitPropertyAdd()
  }, [emitPropertyAdd])

  const handleConfirm = useCallback(() => {
    emitFieldChange()
  }, [emitFieldChange])

  const handleCancel = useCallback(() => {
    if (isAddingNewField) {
      blurWithActions.current = true
      emit('restoreSchema')
      setIsAddingNewField(false)
      return
    }
    if (backupFields) {
      setCurrentFields(backupFields)
      setBackupFields(null)
    }
    setAdvancedEditing(false)
  }, [isAddingNewField, emit, setIsAddingNewField, setAdvancedEditing, backupFields])

  const onUnmount = useEffectEvent(() => {
    if (isAdvancedEditing || blurWithActions.current) return
    emitFieldChange()
  })

  useEffect(() => {
    return () => {
      onUnmount()
    }
  }, [])

  return (
    <div
      ref={editorRef}
      className="flex flex-col rounded-lg bg-components-panel-bg py-0.5 shadow-sm shadow-shadow-shadow-4"
    >
      <div className="flex h-6 items-center ps-1 pe-0.5">
        <div className="flex grow items-center gap-x-1">
          <AutoWidthInput
            value={currentFields.name}
            placeholder={t(($) => $['nodes.llm.jsonSchema.fieldNamePlaceholder'], {
              ns: 'workflowModels',
            })}
            minWidth={80}
            maxWidth={300}
            onChange={handlePropertyNameChange}
            onBlur={handlePropertyNameBlur}
          />
          <TypeSelector
            currentValue={currentFields.type}
            items={maximumDepthReached ? MAXIMUM_DEPTH_TYPE_OPTIONS : TYPE_OPTIONS}
            onSelect={handleTypeChange}
          />
          {currentFields.required && (
            <div className="px-1 py-0.5 system-2xs-medium-uppercase text-text-warning">
              {t(($) => $['nodes.llm.jsonSchema.required'], { ns: 'workflowModels' })}
            </div>
          )}
        </div>
        <RequiredSwitch defaultValue={currentFields.required} toggleRequired={toggleRequired} />
        <Separator decorative orientation="vertical" className="mx-2 h-3" />
        {isAdvancedEditing ? (
          <AdvancedActions
            target={editorRef}
            isConfirmDisabled={currentFields.name === ''}
            onCancel={handleCancel}
            onConfirm={handleConfirm}
          />
        ) : (
          <Actions
            disableAddBtn={disableAddBtn}
            onAddChildField={handleAddChildField}
            onDelete={handleDelete}
            onEdit={handleAdvancedEdit}
          />
        )}
      </div>

      {(fields.description || isAdvancedEditing) && (
        <div className={cn('flex', isAdvancedEditing ? 'p-2 pt-1' : 'px-2 pb-1')}>
          <input
            value={currentFields.description}
            className="h-4 w-full p-0 system-xs-regular text-text-tertiary caret-[#295EFF] outline-hidden placeholder:system-xs-regular placeholder:text-text-placeholder"
            placeholder={t(($) => $['nodes.llm.jsonSchema.descriptionPlaceholder'], {
              ns: 'workflowModels',
            })}
            onChange={handleDescriptionChange}
            onBlur={handleDescriptionBlur}
            onKeyUp={(e) => e.key === 'Enter' && e.currentTarget.blur()}
          />
        </div>
      )}

      {isAdvancedEditing && hasAdvancedOptions && (
        <AdvancedOptions options={advancedOptions} onChange={handleAdvancedOptionsChange} />
      )}
    </div>
  )
}

export default EditCard
