import { after, type TestContext } from 'node:test'
import { resolve } from 'node:path'
import { createElement, type ReactElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

// Use the same JSX runtime and aliases as the production build, without opening a port.
const server = createServer({
  configFile: false,
  appType: 'custom',
  logLevel: 'silent',
  server: { middlewareMode: true, hmr: false, watch: null },
  resolve: { alias: { '@': resolve('src') } },
  optimizeDeps: { noDiscovery: true, include: [] },
  esbuild: { jsx: 'automatic' },
})
after(async () => {
  await (await server).close()
})

export async function load(module: string) {
  return (await server).ssrLoadModule('/src/' + module)
}

export const h = createElement
export function render(element: ReactElement) {
  return renderToStaticMarkup(element)
}

export function probe<T>(useValue: () => T): T {
  let result!: T
  function Probe() {
    result = useValue()
    return null
  }
  render(h(Probe))
  return result
}

export function stub(t: TestContext, name: string, value: unknown) {
  const previous = Object.getOwnPropertyDescriptor(globalThis, name)
  Object.defineProperty(globalThis, name, { configurable: true, writable: true, value })
  t.after(() => {
    if (previous) Object.defineProperty(globalThis, name, previous)
    else Reflect.deleteProperty(globalThis, name)
  })
}
