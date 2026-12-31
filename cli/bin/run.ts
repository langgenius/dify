#!/usr/bin/env node
import { main } from '../src/main.js'
import { cancel } from '../src/plugins/commands/cancel.js'

// SIGINT unwinds the run through the shared controller; the exit code is whatever
// the command settles on, since 130 is outside the frozen taxonomy.
process.once('SIGINT', cancel)

void (async () => {
  process.exitCode = await main(process.argv.slice(2))
})()
