import { createLocalStorageState } from 'foxact/create-local-storage-state'

/** `index.html` reads this before the app starts, to know whether it may show the Dify mark. */
const [, , useSetStartupMark] = createLocalStorageState<string>('startup-mark', 'none', {
  raw: true,
})

export { useSetStartupMark }
