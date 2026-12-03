import type { FC } from 'react'
import type { Field } from '../../../types'
import { cn } from '@langgenius/dify-ui/cn'
import { Separator } from '@langgenius/dify-ui/separator'
import { useDebounceFn } from 'ahooks'
import * as React from 'react'
import { useMemo, useState } from 'react'
import { JSON_SCHEMA_MAX_DEPTH } from '@/config'
import { Type } from '../../../types'
import { getFieldType, getHasChildren } from '../../../utils'
import AddField from './add-field'
import Card from './card'
import EditCard from './edit-card'
import { useVisualEditorStore } from './store'

type SchemaNodeProps = {
  name: string
  required: boolean
  schema: Field
  path: string[]
  parentPath?: string[]
  depth: number
  readOnly?: boolean
}

// Support 10 levels of indentation
const indentPadding: Record<number, string> = {
  0: 'pl-0',
  1: 'pl-[20px]',
  2: 'pl-[40px]',
  3: 'pl-[60px]',
  4: 'pl-[80px]',
  5: 'pl-[100px]',
  6: 'pl-[120px]',
  7: 'pl-[140px]',
  8: 'pl-[160px]',
  9: 'pl-[180px]',
  10: 'pl-[200px]',
}

const indentLeft: Record<number, string> = {
  0: 'left-0',
  1: 'left-[20px]',
  2: 'left-[40px]',
  3: 'left-[60px]',
  4: 'left-[80px]',
  5: 'left-[100px]',
  6: 'left-[120px]',
  7: 'left-[140px]',
  8: 'left-[160px]',
  9: 'left-[180px]',
  10: 'left-[200px]',
}

const SchemaNode: FC<SchemaNodeProps> = ({
  name,
  required,
  schema,
  path,
  parentPath,
  depth,
  readOnly,
}) => {
  const [isExpanded, setIsExpanded] = useState(true)
  const hoveringProperty = useVisualEditorStore((state) => state.hoveringProperty)
  const setHoveringProperty = useVisualEditorStore((state) => state.setHoveringProperty)
  const isAddingNewField = useVisualEditorStore((state) => state.isAddingNewField)
  const advancedEditing = useVisualEditorStore((state) => state.advancedEditing)

  const { run: setHoveringPropertyDebounced } = useDebounceFn(
    (path: string | null) => {
      setHoveringProperty(path)
    },
    { wait: 50 },
  )

  const hasChildren = useMemo(() => getHasChildren(schema), [schema])
  const type = useMemo(() => getFieldType(schema), [schema])
  const isHovering = !readOnly && hoveringProperty === path.join('.')

  const handleExpand = () => {
    setIsExpanded(!isExpanded)
  }

  const handleMouseEnter = () => {
    if (readOnly) return
    if (advancedEditing || isAddingNewField) return
    setHoveringPropertyDebounced(path.join('.'))
  }

  const handleMouseLeave = () => {
    if (readOnly) return
    if (advancedEditing || isAddingNewField) return
    setHoveringPropertyDebounced(null)
  }

  return (
    <div className="relative">
      <div className={cn('relative z-10', indentPadding[depth])}>
        {depth > 0 && hasChildren && (
          <div
            className={cn(
              'absolute top-0 z-10 flex h-7 w-5 items-center bg-background-section-burn px-0.5',
              indentLeft[depth - 1],
            )}
          >
            <button
              type="button"
              onClick={handleExpand}
              aria-label={name}
              aria-expanded={isExpanded}
              className="rounded-sm py-0.5 text-text-tertiary hover:text-text-accent focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid"
            >
              {isExpanded ? (
                <span aria-hidden className="i-ri-arrow-drop-down-line size-4" />
              ) : (
                <span aria-hidden className="i-ri-arrow-drop-right-line size-4" />
              )}
            </button>
          </div>
        )}

        <div onMouseEnter={handleMouseEnter} onMouseLeave={handleMouseLeave}>
          {isHovering && depth > 0 ? (
            <EditCard
              fields={{
                name,
                type,
                required,
                description: schema.description,
                enum: schema.enum,
              }}
              path={path}
              parentPath={parentPath!}
              depth={depth}
            />
          ) : (
            <Card
              name={name}
              type={type}
              required={required}
              description={schema.description}
              readOnly={readOnly}
            />
          )}
        </div>
      </div>

      <div className="relative">
        <div className={cn('absolute inset-y-0 z-0 flex w-5 justify-center', indentLeft[depth])}>
          <Separator
            decorative
            orientation="vertical"
            className={cn('mx-0', isHovering ? 'bg-divider-deep' : 'bg-divider-subtle')}
          />
        </div>

        {isExpanded && hasChildren && depth < JSON_SCHEMA_MAX_DEPTH && (
          <>
            {schema.type === Type.object &&
              schema.properties &&
              Object.entries(schema.properties).map(([key, childSchema]) => (
                <SchemaNode
                  key={key}
                  name={key}
                  required={!!schema.required?.includes(key)}
                  schema={childSchema}
                  path={[...path, 'properties', key]}
                  parentPath={path}
                  depth={depth + 1}
                  readOnly={readOnly}
                />
              ))}

            {schema.type === Type.array &&
              schema.items &&
              schema.items.type === Type.object &&
              schema.items.properties &&
              Object.entries(schema.items.properties).map(([key, childSchema]) => (
                <SchemaNode
                  key={key}
                  name={key}
                  required={!!schema.items?.required?.includes(key)}
                  schema={childSchema}
                  path={[...path, 'items', 'properties', key]}
                  parentPath={path}
                  depth={depth + 1}
                  readOnly={readOnly}
                />
              ))}
          </>
        )}

        {!readOnly && depth === 0 && !isAddingNewField && <AddField />}
      </div>
    </div>
  )
}

export default React.memo(SchemaNode)
