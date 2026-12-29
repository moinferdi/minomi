<script setup lang="ts">
import { useRouter } from 'vue-router'
import { ArrowLeft, LogOut, Menu } from '@lucide/vue'

import { Button } from '@/components/ui/button'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { useAuthStore } from '@/stores/auth'
import { useToast } from '@/composables/useToast'
import { initials } from '@/utils/format'

withDefaults(
  defineProps<{
    title: string
    showBack?: boolean
  }>(),
  { showBack: false },
)

const emit = defineEmits<{
  'open-mobile-nav': []
}>()

const router = useRouter()
const auth = useAuthStore()
const { showSuccess } = useToast()

function logout(): void {
  auth.logout()
  showSuccess('Erfolgreich abgemeldet.')
  router.push({ name: 'login' })
}

/** Back to the previous page; on direct entry go to the dashboard instead. */
function goBack(): void {
  const state = window.history.state as { back?: string } | null
  if (state?.back) {
    router.back()
  } else {
    router.push('/')
  }
}
</script>

<template>
  <header
    class="sticky top-0 z-20 flex items-center gap-2 border-b border-line bg-porcelain/95 px-4 backdrop-blur md:px-6"
    style="height: var(--topbar-height)"
  >
    <Button
      variant="ghost"
      size="icon-sm"
      class="md:hidden"
      aria-label="Navigation öffnen"
      data-testid="mobile-nav-button"
      @click="emit('open-mobile-nav')"
    >
      <Menu class="size-4" aria-hidden="true" />
    </Button>

    <Button
      v-if="showBack"
      variant="ghost"
      size="icon-sm"
      aria-label="Zurück"
      data-testid="back-button"
      @click="goBack"
    >
      <ArrowLeft class="size-4" aria-hidden="true" />
    </Button>

    <h1 class="truncate font-serif text-[22px] leading-none tracking-tight" data-testid="page-title">
      {{ title }}
    </h1>

    <div class="ml-auto flex items-center gap-2">
      <slot name="actions" />

      <DropdownMenu>
        <DropdownMenuTrigger as-child>
          <Button
            variant="ghost"
            size="sm"
            class="gap-2"
            :aria-label="`Benutzermenü von ${auth.user?.name ?? 'Unbekannt'}`"
            data-testid="user-menu"
          >
            <Avatar class="size-7">
              <AvatarFallback class="bg-muted text-[12.5px] text-ink">
                {{ initials(auth.user?.name) }}
              </AvatarFallback>
            </Avatar>
            <span class="hidden text-sm sm:inline">{{ auth.user?.name }}</span>
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" class="w-56">
          <DropdownMenuLabel class="font-normal">
            <div class="text-sm font-medium">{{ auth.user?.name }}</div>
            <div class="text-[12.5px] text-slate">{{ auth.user?.email }}</div>
          </DropdownMenuLabel>
          <DropdownMenuSeparator />
          <DropdownMenuItem data-testid="logout" @select="logout">
            <LogOut class="size-4" aria-hidden="true" />
            Abmelden
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  </header>
</template>
