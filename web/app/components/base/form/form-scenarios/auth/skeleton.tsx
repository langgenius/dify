import type { FormSchema } from '../../types'
import { cn } from '@langgenius/dify-ui/cn'
import { isValidElement } from 'react'
import { useTranslation } from 'react-i18next'
import { SkeletonRectangle } from '@/app/components/base/skeleton'
import { TextLink } from '@/app/components/base/text-link'
import { useRenderI18nObject } from '@/hooks/use-i18n'
import { FormTypeEnum } from '../../types'
import { matchesShowOn } from '../../utils/show-on'
import { getTranslatedContent } from '../../utils/translated-content'

/** Three or more radio options stack, like in the real field; everything else is one row. */
function getRowCount({ type, options = [] }: FormSchema, values: Record<string, unknown>) {
  if (type !== FormTypeEnum.radio) return 1
  const visible = options.filter(({ show_on }) => matchesShowOn(show_on, values)).length
  return visible >= 3 ? visible : 1
}

type AuthFormSkeletonProps = {
  formSchemas: FormSchema[]
  defaultValues: Record<string, unknown>
}

/** Stands in for `AuthForm` while its code or saved values load: real labels, masked controls. */
export function AuthFormSkeleton({ formSchemas, defaultValues }: AuthFormSkeletonProps) {
  const { t } = useTranslation(['common'])
  const renderI18nObject = useRenderI18nObject()

  return (
    <div
      role="status"
      aria-label={t(($) => $.loading, { ns: 'common' })}
      className="flex flex-col gap-4"
    >
      {formSchemas
        .filter(({ show_on }) => matchesShowOn(show_on, defaultValues))
        .map((schema) => {
          const { name, label, required, type, description, url, help } = schema

          return (
            <div key={name}>
              <div className="mb-1 flex h-6 items-center system-sm-medium text-text-secondary">
                {getTranslatedContent({ content: label, render: renderI18nObject }) || name}
                {required && !isValidElement(label) && (
                  <span aria-hidden="true" className="ms-1 text-text-destructive-secondary">
                    *
                  </span>
                )}
              </div>
              <div className="flex flex-col gap-2">
                {Array.from({ length: getRowCount(schema, defaultValues) }, (_, row) => (
                  <SkeletonRectangle
                    key={row}
                    className={cn('my-0 rounded-lg', type === FormTypeEnum.boolean ? 'h-6' : 'h-8')}
                  />
                ))}
              </div>
              {description && (
                <div className="mt-4 system-xs-regular text-text-tertiary">
                  {getTranslatedContent({ content: description, render: renderI18nObject })}
                </div>
              )}
              {url && (
                <TextLink
                  className="mt-4 block body-xs-regular break-all"
                  href={url}
                  target="_blank"
                >
                  {getTranslatedContent({ content: help, render: renderI18nObject })}
                </TextLink>
              )}
            </div>
          )
        })}
    </div>
  )
}
