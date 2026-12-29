<script setup lang="ts">
import type { ContentStatus } from '@/api/types'
import { cn } from '@/lib/utils'

const props = defineProps<{ status: ContentStatus }>()
</script>

<template>
  <span
    :class="
      cn(
        'inline-flex items-center rounded-full px-2 py-0.5 text-[12.5px] leading-[17px] font-medium',
        props.status === 'published'
          ? 'bg-status-published-bg text-status-published'
          : 'bg-status-draft-bg text-status-draft',
      )
    "
    data-testid="status-badge"
  >
    {{ props.status === 'published' ? 'Veröffentlicht' : 'Entwurf' }}
  </span>
</template>
