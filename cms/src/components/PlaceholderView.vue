<script setup lang="ts">
import { FolderOpen } from '@lucide/vue'

import EmptyState from '@/components/EmptyState.vue'

defineProps<{ title: string; text: string }>()
</script>

<template>
  <div class="flex flex-col gap-5">
    <div>
      <h2 class="text-[30px] leading-[34px]">{{ title }}</h2>
      <p class="mt-1 text-sm text-slate">{{ text }}</p>
    </div>
    <div class="rounded-[10px] border border-line bg-paper">
      <EmptyState title="Kommt in einer späteren Phase" text="Dieser Bereich wird in einer der nächsten Phasen umgesetzt." />
      <div class="sr-only">
        <FolderOpen class="size-5 text-slate" aria-hidden="true" />
      </div>
    </div>
  </div>
</template>
