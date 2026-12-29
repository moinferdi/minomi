<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { LayoutGrid } from '@lucide/vue'

import { ApiError } from '@/api/http'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const router = useRouter()
const route = useRoute()

const email = ref('')
const password = ref('')
const loading = ref(false)
const error = ref('')

function validate(): string | null {
  if (!email.value.trim()) return 'Bitte gib deine E-Mail-Adresse ein.'
  if (!/.+@.+\..+/.test(email.value.trim())) return 'Das ist keine gültige E-Mail-Adresse.'
  if (!password.value) return 'Bitte gib dein Passwort ein.'
  return null
}

async function submit(): Promise<void> {
  const problem = validate()
  if (problem) {
    error.value = problem
    return
  }
  loading.value = true
  error.value = ''
  try {
    await auth.login(email.value.trim().toLowerCase(), password.value)
    const redirect = route.query.redirect
    const safe =
      typeof redirect === 'string' &&
      redirect.startsWith('/') &&
      !redirect.startsWith('//') &&
      !redirect.startsWith('/\\')
    router.push(safe ? redirect : { name: 'dashboard' })
  } catch (e) {
    error.value =
      e instanceof ApiError
        ? e.message
        : 'Anmeldung fehlgeschlagen. Bitte versuche es später erneut.'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <main class="flex min-h-screen items-center justify-center bg-porcelain px-4 py-10">
    <div class="w-full max-w-[400px]">
      <div class="mb-8 flex items-center gap-3">
        <div class="flex size-10 items-center justify-center rounded-[8px] bg-viridian">
          <LayoutGrid class="size-5 text-signal" aria-hidden="true" />
        </div>
        <div>
          <div class="font-serif text-[28px] leading-none tracking-tight">minomi</div>
          <div class="mt-1 text-[12.5px] leading-[17px] text-slate">Inhalte verwalten</div>
        </div>
      </div>

      <div class="rounded-[10px] border border-line bg-paper p-6">
        <h1 class="text-[24px] leading-tight">Anmelden</h1>
        <p class="mt-1 text-sm text-slate">Melde dich mit deinem Konto an.</p>

        <div
          v-if="error"
          role="alert"
          class="mt-4 rounded-[8px] border border-status-error/25 bg-status-error-bg px-3 py-2 text-sm text-status-error"
        >
          {{ error }}
        </div>

        <form class="mt-5 flex flex-col gap-4" novalidate @submit.prevent="submit">
          <div class="flex flex-col gap-1.5">
            <Label for="login-email">E-Mail-Adresse</Label>
            <Input
              id="login-email"
              v-model="email"
              type="email"
              autocomplete="username"
              placeholder="name@beispiel.de"
              :aria-invalid="error.includes('E-Mail')"
            />
          </div>

          <div class="flex flex-col gap-1.5">
            <Label for="login-password">Passwort</Label>
            <Input
              id="login-password"
              v-model="password"
              type="password"
              autocomplete="current-password"
              :aria-invalid="error.includes('Passwort')"
            />
          </div>

          <Button type="submit" class="mt-1 w-full" :disabled="loading">
            {{ loading ? 'Anmelden …' : 'Anmelden' }}
          </Button>
        </form>
      </div>
    </div>
  </main>
</template>
