<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { toast } from 'vue-sonner'

import { Toaster } from '@/components/ui/sonner'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const route = useRoute()
const auth = useAuthStore()

// Parallel requests can all fail with 401 – only react once per expiry.
const handlingExpiry = ref(false)

// Expired session (HTTP 401): log out and redirect to login (keeping the target)
function onAuthExpired(): void {
  if (handlingExpiry.value) return
  handlingExpiry.value = true
  auth.logout()
  toast.warning('Deine Sitzung ist abgelaufen. Bitte melde dich erneut an.')
  const target = route.fullPath
  const navigation = router.push({
    name: 'login',
    query: target && target !== '/' ? { redirect: target } : {},
  })
  Promise.resolve(navigation).finally(() => {
    handlingExpiry.value = false
  })
}

onMounted(() => window.addEventListener('auth:expired', onAuthExpired))
onUnmounted(() => window.removeEventListener('auth:expired', onAuthExpired))
</script>

<template>
  <router-view />
  <Toaster position="bottom-right" rich-colors />
</template>
