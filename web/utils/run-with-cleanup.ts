/**
 * Runs `cleanup` once `run` settles, whether it succeeds or throws, and waits for it.
 *
 * React Compiler skips any component or hook that contains `try`/`finally`, including inside its
 * event handlers. Keeping the statement here lets those callers compile.
 */
export async function runWithCleanup<T>(
  run: () => Promise<T>,
  cleanup: () => void | Promise<void>,
): Promise<T> {
  try {
    return await run()
  } finally {
    await cleanup()
  }
}
