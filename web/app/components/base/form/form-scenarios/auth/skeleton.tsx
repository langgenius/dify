import type { FormSchema } from '../../types'
import { isValidElement } from 'react'
import { useTranslation } from 'react-i18next'
import { SkeletonRectangle } from '@/app/components/base/skeleton'
import { useRenderI18nObject } from '@/hooks/use-i18n'
import { matchesShowOn } from '../../utils/show-on'
import { getTranslatedContent } from '../../utils/translated-content'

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
        .map(({ name, label, required }) => (
          <div key={name}>
            <div className="mb-1 flex h-6 items-center system-sm-medium text-text-secondary">
              {getTranslatedContent({ content: label, render: renderI18nObject }) || name}
              {required && !isValidElement(label) && (
                <span aria-hidden="true" className="ms-1 text-text-destructive-secondary">
                  *
                </span>
              )}
            </div>
            <SkeletonRectangle className="my-0 h-8 rounded-lg" />
          </div>
        ))}
    </div>
  )
}
