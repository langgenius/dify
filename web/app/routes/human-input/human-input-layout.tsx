import { Outlet } from 'react-router'

export function Component() {
  return (
    <>
      {/* Overrides index.html: these pages reach under the notch and pad with safe-area insets. */}
      <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />
      <Outlet />
    </>
  )
}
