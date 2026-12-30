// next-themes always renders its pre-paint script, even in a client-only React mount.
export function allowNextThemesScriptWarning() {
  const original = console.error
  const spy = vi.spyOn(console, 'error').mockImplementation((...args: unknown[]) => {
    if (
      typeof args[0] === 'string' &&
      args[0].includes('Encountered a script tag while rendering React component')
    )
      return
    original(...args)
  })
  onTestFinished(() => spy.mockRestore())
}
