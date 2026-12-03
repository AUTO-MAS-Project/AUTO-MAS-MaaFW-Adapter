import { computed, inject, provide, ref } from 'vue'
import type { ComputedRef, InjectionKey, Ref } from 'vue'

type OperationFeedback = {
  error: Ref<string>
  working: ComputedRef<boolean>
  disabled: ComputedRef<boolean>
  run: (operation: () => Promise<void>) => Promise<void>
  report: (cause: unknown) => void
}

const operationKey: InjectionKey<OperationFeedback> = Symbol('operationFeedback')

export function provideOperationFeedback(busy: () => boolean, notify: (message: string) => void) {
  const pending = ref(0)
  const error = ref('')
  const working = computed(() => pending.value > 0)
  const disabled = computed(() => busy() || working.value)

  function report(cause: unknown) {
    const message = cause instanceof Error ? cause.message : String(cause)
    error.value = message
    notify(message)
  }

  async function run(operation: () => Promise<void>) {
    pending.value++
    error.value = ''
    try {
      await operation()
    } catch (cause) {
      report(cause)
    } finally {
      pending.value--
    }
  }

  const feedback = { error, working, disabled, run, report }
  provide(operationKey, feedback)
  return feedback
}

export function useOperationFeedback() {
  const feedback = inject(operationKey)
  if (!feedback) throw new Error('Missing operation feedback provider')
  return feedback
}
