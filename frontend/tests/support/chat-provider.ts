import { createElement as h, type ReactNode } from 'react'
import { AssistantRuntimeProvider, useLocalRuntime } from '@assistant-ui/react'

export function ChatProvider({ children }: { children?: ReactNode }) {
  const runtime = useLocalRuntime({
    async run() {
      throw Error('Unexpected model call')
    },
  })
  return h(AssistantRuntimeProvider, { runtime }, children)
}
