<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import {
  Boxes,
  FileText,
  FolderOpen,
  LayoutTemplate,
  LayoutGrid,
  PanelLeftClose,
  PanelLeftOpen,
  Users,
  Images,
} from '@lucide/vue'

import { Button } from '@/components/ui/button'
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import { useAuthStore } from '@/stores/auth'
import { cn } from '@/lib/utils'

const props = withDefaults(
  defineProps<{
    collapsed?: boolean
    mobile?: boolean
  }>(),
  { collapsed: false, mobile: false },
)

const emit = defineEmits<{
  'update:collapsed': [value: boolean]
  close: []
}>()

const auth = useAuthStore()
const route = useRoute()

interface NavItem {
  title: string
  icon: typeof FileText
  to: string
  adminOnly?: boolean
}

const allItems: NavItem[] = [
  { title: 'Übersicht', icon: LayoutGrid, to: '/' },
  { title: 'Seiten', icon: FileText, to: '/pages' },
  { title: 'Sammlungen', icon: FolderOpen, to: '/collections' },
  { title: 'Blöcke', icon: Boxes, to: '/components' },
  { title: 'Layouts', icon: LayoutTemplate, to: '/layouts' },
  { title: 'Medien', icon: Images, to: '/media' },
  { title: 'Benutzer', icon: Users, to: '/users', adminOnly: true },
]

const items = computed(() => allItems.filter((item) => !item.adminOnly || auth.isAdmin))

const isCollapsed = computed(() => props.collapsed && !props.mobile)

function isActive(to: string): boolean {
  return to === '/' ? route.path === '/' : route.path.startsWith(to)
}

function toggleCollapsed(): void {
  emit('update:collapsed', !props.collapsed)
}
</script>

<template>
  <div
    :class="
      cn(
        'flex h-full flex-col border-r border-line bg-paper',
        mobile ? 'w-full' : 'app-sidebar shrink-0',
      )
    "
    :data-collapsed="isCollapsed ? 'true' : 'false'"
    data-testid="app-sidebar"
  >
    <!-- Brand -->
    <div
      :class="cn('flex items-center gap-2.5 px-4', isCollapsed && 'justify-center px-0')"
      style="height: var(--topbar-height)"
    >
      <div class="flex size-8 shrink-0 items-center justify-center rounded-[6px] bg-viridian">
        <LayoutGrid class="size-4 text-signal" aria-hidden="true" />
      </div>
      <span v-if="!isCollapsed" class="font-serif text-[20px] leading-none tracking-tight">
        minomi
      </span>
    </div>

    <!-- Navigation -->
    <nav class="flex-1 overflow-y-auto px-2 py-3" aria-label="Hauptnavigation">
      <ul class="flex flex-col gap-0.5">
        <li v-for="item in items" :key="item.to">
          <TooltipProvider v-if="isCollapsed" :delay-duration="150">
            <Tooltip>
              <TooltipTrigger as-child>
                <RouterLink
                  :to="item.to"
                  :aria-current="isActive(item.to) ? 'page' : undefined"
                  :aria-label="item.title"
                  :class="
                    cn(
                      'group relative flex h-9 items-center gap-2.5 rounded-[6px] px-2.5 text-sm font-medium text-slate transition-colors hover:bg-muted hover:text-ink',
                      isActive(item.to) && 'bg-signal text-ink hover:bg-signal hover:text-ink',
                      isCollapsed && 'justify-center px-0',
                    )
                  "
                  @click="emit('close')"
                >
                  <component :is="item.icon" class="size-4 shrink-0" aria-hidden="true" />
                  <span v-if="!isCollapsed">{{ item.title }}</span>
                  <span
                    v-if="isActive(item.to) && !isCollapsed"
                    class="absolute left-0 top-1/2 h-4 w-[2px] -translate-y-1/2 rounded-full bg-viridian"
                    aria-hidden="true"
                  />
                </RouterLink>
              </TooltipTrigger>
              <TooltipContent side="right">{{ item.title }}</TooltipContent>
            </Tooltip>
          </TooltipProvider>
          <RouterLink
            v-else
            :to="item.to"
            :aria-current="isActive(item.to) ? 'page' : undefined"
            :class="
              cn(
                'group relative flex h-9 items-center gap-2.5 rounded-[6px] px-2.5 text-sm font-medium text-slate transition-colors hover:bg-muted hover:text-ink',
                isActive(item.to) && 'bg-signal text-ink hover:bg-signal hover:text-ink',
              )
            "
            @click="emit('close')"
          >
            <component :is="item.icon" class="size-4 shrink-0" aria-hidden="true" />
            <span>{{ item.title }}</span>
            <span
              v-if="isActive(item.to)"
              class="absolute left-0 top-1/2 h-4 w-[2px] -translate-y-1/2 rounded-full bg-viridian"
              aria-hidden="true"
            />
          </RouterLink>
        </li>
      </ul>
    </nav>

    <!-- Footer -->
    <div :class="cn('border-t border-line p-2', isCollapsed && 'flex justify-center')">
      <Button
        v-if="!mobile"
        variant="ghost"
        size="sm"
        :class="cn('w-full justify-start gap-2 text-slate', isCollapsed && 'w-9 justify-center px-0')"
        :aria-label="isCollapsed ? 'Seitenleiste ausklappen' : 'Seitenleiste einklappen'"
        @click="toggleCollapsed"
      >
        <PanelLeftOpen v-if="isCollapsed" class="size-4" aria-hidden="true" />
        <PanelLeftClose v-else class="size-4" aria-hidden="true" />
        <span v-if="!isCollapsed">Einklappen</span>
      </Button>
    </div>
  </div>
</template>
