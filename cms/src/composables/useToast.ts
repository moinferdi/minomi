import { toast } from 'vue-sonner'

import { ApiError } from '@/api/http'

/** Global toast helpers (vue-sonner). */
export function useToast() {
  function showSuccess(message: string): void {
    toast.success(message)
  }

  function showInfo(message: string): void {
    toast.info(message)
  }

  function showWarning(message: string): void {
    toast.warning(message)
  }

  /** Show the message of an API error or a plain Error (e.g. client validation). */
  function showError(error: unknown): void {
    if (error instanceof ApiError) {
      toast.error(error.message)
    } else if (error instanceof Error && error.message) {
      toast.error(error.message)
    } else {
      toast.error('Ein unerwarteter Fehler ist aufgetreten.')
    }
  }

  return { showSuccess, showInfo, showWarning, showError }
}
