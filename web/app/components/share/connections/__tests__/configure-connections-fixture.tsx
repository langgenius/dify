import type { ComponentProps } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import ConfigureConnectionsButton from '../configure-connections-button'
import { ConfigureConnectionsDialogContent } from '../configure-connections-dialog-content'

type Props = ComponentProps<typeof ConfigureConnectionsDialogContent>

export default function ConfigureConnectionsFixture({ services, ...props }: Props) {
  return (
    <Dialog>
      <DialogTrigger render={<ConfigureConnectionsButton services={services} />} />
      <DialogTrigger render={<Button variant="secondary-accent" />}>
        Manage connection
      </DialogTrigger>
      <ConfigureConnectionsDialogContent services={services} {...props} />
    </Dialog>
  )
}
