import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { useNavigation } from 'react-router'
import styles from './navigation-progress.module.css'

/** Shows that a navigation is still loading the next route's code and loaders. */
export function NavigationProgress() {
  const { t } = useTranslation(['common'])
  const { state } = useNavigation()
  if (state === 'idle') return null

  return (
    <div
      role="progressbar"
      aria-label={t(($) => $.loading, { ns: 'common' })}
      className={cn(
        styles.bar,
        'pointer-events-none fixed inset-x-0 top-0 z-50 h-0.5 origin-left bg-components-progress-bar-progress-solid rtl:origin-right',
      )}
    />
  )
}
