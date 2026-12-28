import type { ModelItem } from '../declarations'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { useTranslation } from 'react-i18next'
import { ModelStatusEnum } from '../declarations'
import { ModelLoadBalancingSession } from '../provider-added-card/lazy-model-load-balancing-session'

/** Opens the settings of `model` in the dialog around it. */
export default function ConfigModel({ model }: { model: ModelItem }) {
  const { t } = useTranslation(['common', 'modelProvider'])
  const isCredentialRemoved = model.status === ModelStatusEnum.credentialRemoved

  if (model.has_invalid_load_balancing_configs) {
    return (
      <DialogTrigger
        payload={model}
        onPointerEnter={ModelLoadBalancingSession.preload}
        onFocus={ModelLoadBalancingSession.preload}
        render={
          <Button
            variant="ghost"
            size="sm"
            className="relative h-4.5 rounded-[5px] border border-text-warning bg-components-badge-bg-dimm px-1.5 system-2xs-medium-uppercase text-text-warning shadow-none hover:bg-components-badge-bg-dimm"
          />
        }
      >
        <span aria-hidden className="i-ri-scales-3-line size-3" />
        {t(($) => $['modelProvider.auth.authorizationError'], { ns: 'modelProvider' })}
        <StatusDot status="warning" size="sm" className="absolute -inset-e-px -top-px" />
      </DialogTrigger>
    )
  }

  return (
    <DialogTrigger
      payload={model}
      onPointerEnter={ModelLoadBalancingSession.preload}
      onFocus={ModelLoadBalancingSession.preload}
      render={
        <Button
          variant="secondary"
          size="sm"
          className={cn(
            'shrink-0',
            // Out of the row's layout until the row is hovered, but still reachable by keyboard.
            !isCredentialRemoved &&
              'pointer-events-none absolute inset-e-0 opacity-0 group-hover:pointer-events-auto group-hover:static group-hover:opacity-100 group-has-focus-visible:pointer-events-auto group-has-focus-visible:static group-has-focus-visible:opacity-100',
          )}
        />
      }
    >
      {isCredentialRemoved ? (
        <>
          {t(($) => $['modelProvider.auth.credentialRemoved'], { ns: 'modelProvider' })}
          <StatusDot status="error" />
        </>
      ) : model.load_balancing_enabled ? (
        <>
          <span aria-hidden className="i-ri-scales-3-line size-4" />
          {t(($) => $['modelProvider.auth.configLoadBalancing'], { ns: 'modelProvider' })}
        </>
      ) : (
        <>
          <span aria-hidden className="i-ri-equalizer-2-line size-4" />
          {t(($) => $['operation.config'], { ns: 'common' })}
        </>
      )}
    </DialogTrigger>
  )
}
