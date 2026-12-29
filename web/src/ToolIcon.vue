<script setup lang="ts">
import type { Kind } from './api'
defineProps<{kind: Kind}>()
</script>
<template>
  <svg width="52" height="52" viewBox="0 0 52 52" fill="none" aria-hidden="true">
    <path d="M11 10a6 6 0 0 1 6-6h14l11 11v27a6 6 0 0 1-6 6H17a6 6 0 0 1-6-6Z" fill="currentColor" opacity=".19"/>
    <path d="M31 4v7a4 4 0 0 0 4 4h7Z" fill="currentColor" opacity=".54"/>
    <g stroke="currentColor" stroke-linecap="round" stroke-width="2.6" opacity=".54"><path d="M18 20h16M18 26h16M18 32h16M18 38h11"/></g>
    <g v-if="kind==='pdf-to-word'">
      <rect x="3" y="18" rx="5" width="27" height="26" fill="#215fe7"/>
      <path d="m8 24 3.5 14H15l2-9 2 9h3.5L26 24h-3.5l-2 9-2-9h-3l-2 9-2-9Z" fill="white"/>
    </g>
    <g v-else-if="kind==='compress'">
      <rect x="3" y="18" rx="5" width="27" height="26" fill="#7655e8"/>
      <path d="m9 24 6 6m-6 0h6v-6m9 14-6-6m6 0h-6v6" stroke="white" stroke-linecap="round" stroke-linejoin="round" stroke-width="2.3"/>
    </g>
    <g v-else>
      <rect x="3" y="18" rx="5" width="27" height="26" fill="#06a18e"/>
      <path d="M9 28v-4h4m7 0h4v4m0 6v4h-4m-7 0H9v-4m0-3h15" stroke="white" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"/>
    </g>
  </svg>
</template>
